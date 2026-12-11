"""
Async BLE Scanner + GATT EINK v1 Frame Delivery Transport (powered by Bleak).

Runs on a dedicated background asyncio thread alongside the HTTP REST gateway:
  1. Continuously scans for ESP32-C3 E-Ink nodes advertising Company ID 0xE14B.
  2. On every new telemetry sequence (`seq` changed, every 60s):
       - Decodes Temp / RH / CO2 / Battery / current_frame_hash
       - Calls `engine.ingest_uplink(device_id, ...)` -> forwards immediately to HA
       - If `decision.need_refresh == True`, connects over GATT and pushes the
         compressed `EINK v1` binary frame (~2.8 KB in <0.5 s).
  3. On `notify_display_updated(device_id)` (triggered when HA calls PUT /display):
       - If the node was recently seen (e.g. USB-dev mode or within its adv window),
         immediately schedules a GATT push without waiting for the next 60s tick!
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from .ble_protocol import (
    CTRL_RSP_ERR,
    CTRL_RSP_OK,
    CTRL_RSP_READY,
    EINK_BLE_COMPANY_ID,
    EINK_GATT_CHR_CTRL_UUID,
    EINK_GATT_CHR_DATA_UUID,
    BleAdvTelemetry,
    decode_adv_telemetry,
    decode_ctrl_response,
    encode_ctrl_begin,
    encode_ctrl_commit,
)
from .models import TelemetryData, UplinkPacket
from .scheduler import GatewayEngine

log = logging.getLogger("eink_gateway.ble")


@dataclass
class DiscoveredNode:
    device_id: str
    ble_address: str
    ble_name: str
    last_seq: int = -1
    last_seen_ts: float = 0.0
    last_rssi: int = -100
    last_adv: BleAdvTelemetry | None = None
    ble_device: Any = None
    pushing: bool = False
    last_push_attempt_ts: float = 0.0
    last_pushed_hash: str = ""
    last_push_success_ts: float = 0.0
    push_success_count: int = 0
    push_error_count: int = 0
    last_push_error: str = ""


class BleTransportManager:
    """Background Bleak BLE scanner + GATT frame pusher."""

    def __init__(
        self,
        engine: GatewayEngine,
        *,
        device_map: dict[str, str] | None = None,
        adapter: str | None = None,
    ) -> None:
        self._engine = engine
        # Map BLE MAC (uppercase) or BLE name ("EINK-938C") -> logical device_id ("living_room")
        self._device_map: dict[str, str] = {
            k.strip().upper(): v.strip() for k, v in (device_map or {}).items()
        }
        self._adapter = adapter
        self._nodes: dict[str, DiscoveredNode] = {}  # keyed by device_id
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._stop_evt = threading.Event()
        self._scanner_running = False
        self._last_scanner_error = ""

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_evt.clear()
        self._thread = threading.Thread(target=self._run_loop, name="ble-transport", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_evt.set()
        if self._loop and self._loop.is_running():
            self._loop.call_soon_threadsafe(lambda: None)
        if self._thread:
            self._thread.join(timeout=5.0)

    def status_summary(self) -> dict[str, Any]:
        return {
            "running": self._scanner_running,
            "adapter": self._adapter or "default",
            "last_error": self._last_scanner_error,
            "nodes": {
                did: {
                    "ble_address": n.ble_address,
                    "ble_name": n.ble_name,
                    "last_seq": n.last_seq,
                    "last_rssi": n.last_rssi,
                    "last_seen_ago_sec": round(max(0.0, time.time() - n.last_seen_ts), 1)
                    if n.last_seen_ts
                    else None,
                    "usb_powered": n.last_adv.usb_powered if n.last_adv else None,
                    "co2_fresh": n.last_adv.co2_fresh if n.last_adv else None,
                    "pushing": n.pushing,
                    "push_success_count": n.push_success_count,
                    "push_error_count": n.push_error_count,
                    "last_push_error": n.last_push_error,
                }
                for did, n in self._nodes.items()
            },
        }

    def notify_display_updated(self, device_id: str, *, force: bool = False) -> bool:
        """Request immediate GATT push if the node was recently seen advertising."""
        node = self._nodes.get(device_id)
        if node is None or self._loop is None or not self._loop.is_running():
            return False
        if (time.time() - node.last_seen_ts) > 120.0 and not force:
            return False
        asyncio.run_coroutine_threadsafe(self._push_frame_if_needed(node, force=force), self._loop)
        return True

    def _resolve_device_id(self, ble_addr: str, ble_name: str) -> str:
        addr_u = ble_addr.upper()
        name_u = (ble_name or "").upper()
        if addr_u in self._device_map:
            return self._device_map[addr_u]
        if name_u in self._device_map:
            return self._device_map[name_u]
        # Auto-assign clean logical ID from BLE local name (e.g. EINK-938C -> eink_938c)
        if name_u.startswith("EINK-"):
            return name_u.lower().replace("-", "_")
        return "eink_" + addr_u.replace(":", "").lower()[-4:]

    def _run_loop(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._scanner_main())
        finally:
            self._loop.close()

    async def _scanner_main(self) -> None:
        try:
            from bleak import BleakScanner  # type: ignore
        except ImportError as exc:
            self._last_scanner_error = f"bleak not installed: {exc}"
            log.warning("BLE transport unavailable: %s", self._last_scanner_error)
            return

        while not self._stop_evt.is_set():
            scanner_kwargs: dict[str, Any] = {
                "detection_callback": self._on_ble_advertisement,
            }
            if self._adapter:
                scanner_kwargs["adapter"] = self._adapter
            try:
                scanner = BleakScanner(**scanner_kwargs)
                await scanner.start()
                self._scanner_running = True
                self._last_scanner_error = ""
                log.info("BLE scanner started (adapter=%s, company_id=0x%04X)",
                         self._adapter or "default", EINK_BLE_COMPANY_ID)
                while not self._stop_evt.is_set():
                    await asyncio.sleep(1.0)
                await scanner.stop()
                self._scanner_running = False
            except Exception as exc:
                self._scanner_running = False
                self._last_scanner_error = str(exc)
                log.error("BLE scanner error (retrying in 5s): %s", exc)
                await asyncio.sleep(5.0)

    def _on_ble_advertisement(self, device: Any, adv_data: Any) -> None:
        mfg_map = getattr(adv_data, "manufacturer_data", None) or {}
        raw_mfg = mfg_map.get(EINK_BLE_COMPANY_ID)
        if not raw_mfg:
            return

        try:
            adv = decode_adv_telemetry(bytes(raw_mfg))
        except Exception as exc:
            log.debug("Ignoring malformed 0x%04X adv from %s: %s",
                      EINK_BLE_COMPANY_ID, getattr(device, "address", "?"), exc)
            return

        addr = str(getattr(device, "address", "")).upper()
        name = str(getattr(adv_data, "local_name", None) or getattr(device, "name", None) or "")
        rssi = int(getattr(adv_data, "rssi", -100) or -100)
        device_id = self._resolve_device_id(addr, name)
        now = time.time()

        node = self._nodes.get(device_id)
        if node is None:
            node = DiscoveredNode(device_id=device_id, ble_address=addr, ble_name=name or device_id)
            self._nodes[device_id] = node
            log.info("Discovered E-Ink BLE node '%s' (%s -> device_id='%s', RSSI=%d dBm)",
                     node.ble_name, addr, device_id, rssi)

        node.ble_address = addr
        if name:
            node.ble_name = name
        node.ble_device = device
        node.last_seen_ts = now
        node.last_rssi = rssi
        node.last_adv = adv

        seq_changed = (adv.seq != node.last_seq)
        if seq_changed:
            node.last_seq = adv.seq
            pkt = UplinkPacket(
                telemetry=TelemetryData(
                    temperature_c=adv.temperature_c,
                    humidity_pct=adv.humidity_pct,
                    co2_ppm=adv.co2_ppm,
                    battery_pct=adv.battery_pct,
                    rssi_dbm=rssi,
                ),
                current_frame_hash=adv.current_frame_hash_hex,
            )
            decision = self._engine.ingest_uplink(device_id, pkt)
            log.info(
                "[BLE Uplink] %s (%s) seq=%d | T=%s C RH=%s%% CO2=%s ppm(%s) | dev_hash=%s target=%s -> refresh=%s (%s)",
                device_id,
                node.ble_name,
                adv.seq,
                adv.temperature_c,
                adv.humidity_pct,
                adv.co2_ppm,
                "fresh" if adv.co2_fresh else "cached",
                adv.current_frame_hash_hex or "none",
                decision.target_hash,
                decision.need_refresh,
                decision.reason,
            )
            if decision.need_refresh and self._loop:
                self._loop.create_task(self._push_frame_if_needed(node, force=False))
        else:
            # Same seq (e.g. continuous USB-dev advertising): still check if a fresh PUT /display is pending!
            st = self._engine.get_device(device_id)
            if (
                st is not None
                and st.last_render is not None
                and not node.pushing
                and adv.current_frame_hash_hex != st.last_render.encoded.frame_hash_hex
                and (now - node.last_push_attempt_ts) > 10.0
                and self._loop is not None
            ):
                target_h = st.last_render.encoded.frame_hash_hex
                # Skip duplicate push while the panel is mid-way through its ~20s 3-color refresh!
                if node.last_pushed_hash == target_h and (now - node.last_push_success_ts) < 45.0:
                    return
                urgent = st.last_request.policy.priority == "urgent"
                elapsed = now - st.last_refresh_dispatch_ts
                if urgent or st.last_refresh_dispatch_ts == 0 or elapsed >= st.config.min_refresh_sec:
                    self._loop.create_task(self._push_frame_if_needed(node, force=False))

    async def _push_frame_if_needed(self, node: DiscoveredNode, *, force: bool = False) -> None:
        if node.pushing:
            return
        st = self._engine.get_device(node.device_id)
        if st is None or st.last_render is None:
            return
        encoded = st.last_render.encoded
        if (not force) and node.last_adv and node.last_adv.current_frame_hash_hex == encoded.frame_hash_hex:
            return

        if (
            (not force)
            and node.last_pushed_hash == encoded.frame_hash_hex
            and (time.time() - node.last_push_success_ts) < 45.0
        ):
            return

        node.pushing = True
        node.last_push_attempt_ts = time.time()
        try:
            await self._gatt_transfer(node, encoded.packet, encoded.frame_hash_u32, encoded.frame_hash_hex)
            node.push_success_count += 1
            node.last_pushed_hash = encoded.frame_hash_hex
            node.last_push_success_ts = time.time()
            node.last_push_error = ""
            self._engine.confirm_frame_pushed(node.device_id, encoded.frame_hash_hex)
            log.info("[BLE GATT] Delivered frame %s (%d B) to %s successfully!",
                     encoded.frame_hash_hex, len(encoded.packet), node.device_id)
        except Exception as exc:
            node.push_error_count += 1
            node.last_push_error = str(exc)
            log.error("[BLE GATT] Frame push to %s (%s) failed: %s",
                      node.device_id, node.ble_address, exc)
        finally:
            node.pushing = False

    async def _gatt_transfer(
        self,
        node: DiscoveredNode,
        packet: bytes,
        frame_hash_u32: int,
        frame_hash_hex: str,
    ) -> None:
        from bleak import BleakClient  # type: ignore

        t0 = time.monotonic()
        target = node.ble_device if node.ble_device is not None else node.ble_address
        rsp_queue: asyncio.Queue[tuple[int, int]] = asyncio.Queue()

        def on_ctrl_notify(_sender: Any, data: bytearray) -> None:
            rsp_queue.put_nowait(decode_ctrl_response(bytes(data)))

        async with BleakClient(target, timeout=12.0) as client:
            # Negotiate 247-byte ATT MTU on Linux BlueZ so 2.3 KB transfers in <0.5s instead of 5s
            backend = getattr(client, "_backend", None)
            acquire_mtu = getattr(backend, "_acquire_mtu", None)
            if callable(acquire_mtu):
                try:
                    await acquire_mtu()
                except Exception:
                    pass

            await client.start_notify(EINK_GATT_CHR_CTRL_UUID, on_ctrl_notify)

            # 1. BEGIN
            await client.write_gatt_char(
                EINK_GATT_CHR_CTRL_UUID,
                encode_ctrl_begin(len(packet), frame_hash_u32),
                response=True,
            )
            op, val = await asyncio.wait_for(rsp_queue.get(), timeout=4.0)
            if op != CTRL_RSP_READY:
                raise RuntimeError(f"Unexpected BEGIN response: op=0x{op:02x} val=0x{val:x}")

            # 2. Stream compressed EINK v1 payload in MTU-safe chunks
            mtu = getattr(client, "mtu_size", 23) or 23
            chunk_size = max(20, min(240, mtu - 3))
            for off in range(0, len(packet), chunk_size):
                chunk = packet[off : off + chunk_size]
                await client.write_gatt_char(EINK_GATT_CHR_DATA_UUID, chunk, response=False)
                # Tiny pacing yield keeps BlueZ/NimBLE mbuf pool 100% lossless
                await asyncio.sleep(0.008)

            # 3. COMMIT & verify device CRC32 + ROM zlib decompress ACK
            await client.write_gatt_char(
                EINK_GATT_CHR_CTRL_UUID,
                encode_ctrl_commit(),
                response=True,
            )
            op, val = await asyncio.wait_for(rsp_queue.get(), timeout=6.0)
            if op == CTRL_RSP_ERR:
                raise RuntimeError(f"Device rejected frame with err_code=0x{val:02x}")
            if op != CTRL_RSP_OK or val != frame_hash_u32:
                raise RuntimeError(
                    f"COMMIT mismatch: op=0x{op:02x} val={val:08x} (exp {frame_hash_hex})"
                )

            try:
                await client.stop_notify(EINK_GATT_CHR_CTRL_UUID)
            except Exception:
                pass

        dt = time.monotonic() - t0
        log.info("[BLE GATT] Transfer complete in %.2fs (MTU=%d, chunk=%dB, %dB total)",
                 dt, mtu, chunk_size, len(packet))
