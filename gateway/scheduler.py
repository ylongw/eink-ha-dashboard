"""
Per-device State Store & Refresh Policy Engine.

Closed-loop workflow:
  1. Caller (Home Assistant) calls `update_display(device_id, DisplayRequest)`:
       - Renders deterministic BWR frame (merging caller slots + latest device telemetry)
       - Computes target_hash & compressed wire packet
       - Marks device dirty if target_hash != device.current_frame_hash
  2. Device wakes every 60s and sends `ingest_uplink(device_id, UplinkPacket)`:
       - Stores latest Temp/RH/CO2/Battery & forwards to MQTT hook (if configured)
       - Re-renders if sensor readings changed significantly since last render
       - Evaluates policy (`urgent` bypass vs `min_refresh_sec` throttling)
       - Returns `UplinkDecision(need_refresh, target_hash, reason, ...)`
  3. When device finishes refreshing and reports matching `current_frame_hash`
     (or transport confirms GATT push), `last_refresh_ts` is recorded cleanly.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from .models import DisplayRequest, TelemetryData, UplinkPacket
from .renderer import EInkRenderer, RenderResult


@dataclass
class DevicePolicyConfig:
    default_room: str = ""
    mac_address: str = ""
    min_refresh_sec: int = 300          # Default 5 min minimum interval for normal refreshes
    temp_delta_c: float = 0.3           # Re-render threshold on 60s uplink
    humidity_delta_pct: float = 2.0
    co2_delta_ppm: int = 50
    battery_delta_pct: int = 5


@dataclass
class UplinkDecision:
    need_refresh: bool
    reason: str
    target_hash: str
    current_frame_hash: str
    payload_bytes: int
    retry_after_sec: int = 0

    def to_dict(self) -> dict:
        return {
            "need_refresh": self.need_refresh,
            "reason": self.reason,
            "target_hash": self.target_hash,
            "current_frame_hash": self.current_frame_hash,
            "payload_bytes": self.payload_bytes,
            "retry_after_sec": self.retry_after_sec,
        }


@dataclass
class DeviceState:
    device_id: str
    config: DevicePolicyConfig = field(default_factory=DevicePolicyConfig)
    last_request: DisplayRequest = field(default_factory=DisplayRequest)
    last_uplink_telemetry: TelemetryData | None = None
    last_rendered_telemetry: TelemetryData | None = None
    last_render: RenderResult | None = None
    current_frame_hash: str = ""
    last_uplink_ts: float = 0.0
    last_display_update_ts: float = 0.0
    last_refresh_dispatch_ts: float = 0.0
    uplink_count: int = 0
    refresh_dispatch_count: int = 0

    def summary(self) -> dict:
        r = self.last_render
        return {
            "device_id": self.device_id,
            "room": self.last_request.room or self.config.default_room,
            "mac_address": self.config.mac_address,
            "mode": self.last_request.mode,
            "time_text": self.last_request.time_text,
            "current_frame_hash": self.current_frame_hash,
            "target_frame_hash": r.encoded.frame_hash_hex if r else "",
            "in_sync": bool(r and self.current_frame_hash == r.encoded.frame_hash_hex),
            "payload_bytes": r.encoded.payload_bytes if r else 0,
            "compression_ratio": round(r.encoded.compression_ratio, 4) if r else 0.0,
            "rendered_items": r.rendered_items if r else 0,
            "total_items": r.total_items if r else 0,
            "truncated": r.truncated if r else False,
            "telemetry": self.last_uplink_telemetry.to_dict() if self.last_uplink_telemetry else None,
            "uplink_count": self.uplink_count,
            "refresh_dispatch_count": self.refresh_dispatch_count,
            "last_uplink_ts": self.last_uplink_ts,
            "last_display_update_ts": self.last_display_update_ts,
            "last_refresh_dispatch_ts": self.last_refresh_dispatch_ts,
        }


def _telemetry_changed_enough(
    prev: TelemetryData | None,
    curr: TelemetryData,
    cfg: DevicePolicyConfig,
) -> bool:
    if prev is None:
        return True
    if curr.temperature_c is not None:
        if prev.temperature_c is None or abs(curr.temperature_c - prev.temperature_c) >= cfg.temp_delta_c:
            return True
    if curr.humidity_pct is not None:
        if prev.humidity_pct is None or abs(curr.humidity_pct - prev.humidity_pct) >= cfg.humidity_delta_pct:
            return True
    if curr.co2_ppm is not None:
        if prev.co2_ppm is None or abs(curr.co2_ppm - prev.co2_ppm) >= cfg.co2_delta_ppm:
            return True
    if curr.battery_pct is not None:
        if prev.battery_pct is None or abs(curr.battery_pct - prev.battery_pct) >= cfg.battery_delta_pct:
            return True
    return False


class GatewayEngine:
    """Thread-safe coordinator linking HA REST/MQTT calls, BWR renderer, and BLE uplinks."""

    def __init__(
        self,
        renderer: EInkRenderer | None = None,
        *,
        clock: Callable[[], float] = time.time,
        on_telemetry_uplink: Callable[[str, TelemetryData], None] | None = None,
    ) -> None:
        self._renderer = renderer or EInkRenderer()
        self._clock = clock
        self._on_telemetry_uplink = on_telemetry_uplink
        self._lock = threading.RLock()
        self._devices: dict[str, DeviceState] = {}

    def register_device(self, device_id: str, config: DevicePolicyConfig) -> DeviceState:
        with self._lock:
            st = self._devices.get(device_id)
            if st is None:
                st = DeviceState(device_id=device_id, config=config)
                self._devices[device_id] = st
            else:
                st.config = config
            return st

    def _get_or_create(self, device_id: str) -> DeviceState:
        st = self._devices.get(device_id)
        if st is None:
            st = DeviceState(device_id=device_id, config=DevicePolicyConfig(default_room=device_id))
            self._devices[device_id] = st
        return st

    def update_display(self, device_id: str, req: DisplayRequest) -> tuple[DeviceState, RenderResult]:
        with self._lock:
            st = self._get_or_create(device_id)
            st.last_request = req
            st.last_display_update_ts = self._clock()
            result = self._renderer.render(
                req,
                device_telemetry=st.last_uplink_telemetry,
                default_room=st.config.default_room,
            )
            st.last_render = result
            st.last_rendered_telemetry = st.last_uplink_telemetry
            return st, result

    def ingest_uplink(self, device_id: str, pkt: UplinkPacket) -> UplinkDecision:
        now = self._clock()
        with self._lock:
            st = self._get_or_create(device_id)
            st.last_uplink_telemetry = pkt.telemetry
            st.last_uplink_ts = now
            st.uplink_count += 1
            if pkt.current_frame_hash:
                st.current_frame_hash = pkt.current_frame_hash

            if self._on_telemetry_uplink:
                self._on_telemetry_uplink(device_id, pkt.telemetry)

            # Re-render if no frame exists yet or sensor values moved past threshold
            if st.last_render is None or _telemetry_changed_enough(
                st.last_rendered_telemetry, pkt.telemetry, st.config
            ):
                st.last_render = self._renderer.render(
                    st.last_request,
                    device_telemetry=st.last_uplink_telemetry,
                    default_room=st.config.default_room,
                )
                st.last_rendered_telemetry = pkt.telemetry

            assert st.last_render is not None
            target_hash = st.last_render.encoded.frame_hash_hex
            payload_bytes = st.last_render.encoded.payload_bytes

            if st.current_frame_hash == target_hash:
                return UplinkDecision(
                    need_refresh=False,
                    reason="up_to_date",
                    target_hash=target_hash,
                    current_frame_hash=st.current_frame_hash,
                    payload_bytes=payload_bytes,
                )

            urgent = st.last_request.policy.priority == "urgent"
            elapsed = now - st.last_refresh_dispatch_ts
            if (not urgent) and st.last_refresh_dispatch_ts > 0 and elapsed < st.config.min_refresh_sec:
                retry_after = int(max(1, round(st.config.min_refresh_sec - elapsed)))
                return UplinkDecision(
                    need_refresh=False,
                    reason="throttled",
                    target_hash=target_hash,
                    current_frame_hash=st.current_frame_hash,
                    payload_bytes=payload_bytes,
                    retry_after_sec=retry_after,
                )

            st.last_refresh_dispatch_ts = now
            st.refresh_dispatch_count += 1
            return UplinkDecision(
                need_refresh=True,
                reason="urgent_update" if urgent else "hash_changed",
                target_hash=target_hash,
                current_frame_hash=st.current_frame_hash,
                payload_bytes=payload_bytes,
            )

    def confirm_frame_pushed(self, device_id: str, frame_hash_hex: str) -> None:
        """Record successful BLE GATT delivery so status reflects in_sync immediately."""
        now = self._clock()
        with self._lock:
            st = self._get_or_create(device_id)
            st.current_frame_hash = frame_hash_hex
            st.last_refresh_dispatch_ts = now
            st.refresh_dispatch_count += 1

    def get_device(self, device_id: str) -> DeviceState | None:
        with self._lock:
            return self._devices.get(device_id)

    def list_devices(self) -> list[dict]:
        with self._lock:
            return [st.summary() for st in self._devices.values()]
