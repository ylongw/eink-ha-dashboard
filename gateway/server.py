"""
FnOS E-Ink Home Assistant Display & BLE Gateway Server.

Endpoints:
  GET  /health
  GET  /api/v1/ble/status
  GET  /api/v1/devices
  GET  /api/v1/devices/{id}/status
  PUT  /api/v1/devices/{id}/display     (also accepts POST for HA rest_command convenience)
  POST /api/v1/devices/{id}/push        (trigger immediate BLE GATT frame push)
  POST /api/v1/devices/{id}/uplink      (manual/HTTP 60s sensor uplink + refresh decision)
  GET  /api/v1/devices/{id}/preview.png (?scale=1|2)
  GET  /api/v1/devices/{id}/frame.bin   (compressed EINK v1 wire packet)

Run:
  python3 -m gateway.server --host 0.0.0.0 --port 8780 --enable-ble
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import __version__
from .ble_transport import BleTransportManager
from .ha_bridge import HomeAssistantBridge
from .models import DisplayRequest, UplinkPacket, ValidationError
from .scheduler import DevicePolicyConfig, GatewayEngine

log = logging.getLogger("eink_gateway")

_DEVICE_ROUTE_RE = re.compile(
    r"^/api/v1/devices/([A-Za-z0-9_.-]+)/(display|uplink|push|preview\.png|frame\.bin|status)$"
)


def make_handler(
    engine: GatewayEngine,
    ble_mgr: BleTransportManager | None = None,
    ha_bridge: HomeAssistantBridge | None = None,
) -> type[BaseHTTPRequestHandler]:
    class GatewayHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:
            log.info("%s - %s", self.address_string(), fmt % args)

        def _send_bytes(self, status: int, content_type: str, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, status: int, payload: Any) -> None:
            body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
            self._send_bytes(status, "application/json; charset=utf-8", body)

        def _read_json(self, *, allow_empty: bool = False) -> Any:
            raw_len = self.headers.get("Content-Length")
            if not raw_len or int(raw_len) == 0:
                if allow_empty:
                    return {}
                raise ValidationError("Missing Content-Length / JSON body")
            n = int(raw_len)
            if n > 2 * 1024 * 1024:
                raise ValidationError("Request payload exceeds 2 MB limit")
            raw = self.rfile.read(n)
            try:
                return json.loads(raw.decode("utf-8"))
            except Exception as exc:
                raise ValidationError(f"Invalid JSON: {exc}") from exc

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path == "/health":
                payload: dict[str, Any] = {"status": "ok", "version": __version__}
                if ble_mgr is not None:
                    payload["ble"] = ble_mgr.status_summary()
                if ha_bridge is not None:
                    payload["ha"] = ha_bridge.status_summary()
                self._send_json(HTTPStatus.OK, payload)
                return

            if path == "/api/v1/ble/status":
                self._send_json(
                    HTTPStatus.OK,
                    ble_mgr.status_summary() if ble_mgr is not None else {"running": False, "enabled": False},
                )
                return

            if path == "/api/v1/devices":
                self._send_json(HTTPStatus.OK, {"devices": engine.list_devices()})
                return

            m = _DEVICE_ROUTE_RE.match(path)
            if not m:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {path}"})
                return

            device_id, action = m.group(1), m.group(2)
            st = engine.get_device(device_id)
            if st is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Device '{device_id}' not found"})
                return

            if action == "status":
                self._send_json(HTTPStatus.OK, st.summary())
                return

            if action == "preview.png":
                if st.last_render is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "No rendered frame yet"})
                    return
                try:
                    scale = max(1, min(4, int(qs.get("scale", ["1"])[0])))
                except ValueError:
                    scale = 1
                self._send_bytes(HTTPStatus.OK, "image/png", st.last_render.to_png_bytes(scale=scale))
                return

            if action == "frame.bin":
                if st.last_render is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "No rendered frame yet"})
                    return
                self._send_bytes(HTTPStatus.OK, "application/octet-stream", st.last_render.encoded.packet)
                return

            self._send_json(HTTPStatus.METHOD_NOT_ALLOWED, {"error": f"GET not allowed on /{action}"})

        def _handle_display_write(self, device_id: str) -> None:
            try:
                data = self._read_json()
                req = DisplayRequest.from_dict(data)
                st, res = engine.update_display(device_id, req)
            except ValidationError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            ble_queued = False
            if ble_mgr is not None:
                force_push = req.policy.priority == "urgent" or st.current_frame_hash != res.encoded.frame_hash_hex
                ble_queued = ble_mgr.notify_display_updated(device_id, force=force_push)

            self._send_json(
                HTTPStatus.OK,
                {
                    "device_id": device_id,
                    "frame_hash": res.encoded.frame_hash_hex,
                    "raw_bytes": res.encoded.raw_bytes,
                    "payload_bytes": res.encoded.payload_bytes,
                    "compression_ratio": round(res.encoded.compression_ratio, 4),
                    "rendered_items": res.rendered_items,
                    "total_items": res.total_items,
                    "truncated": res.truncated,
                    "black_pct": round(res.black_ratio * 100, 1),
                    "red_pct": round(res.red_ratio * 100, 1),
                    "in_sync": st.current_frame_hash == res.encoded.frame_hash_hex,
                    "ble_push_queued": ble_queued,
                    "preview_url": f"/api/v1/devices/{device_id}/preview.png?scale=2",
                    "frame_url": f"/api/v1/devices/{device_id}/frame.bin",
                },
            )

        def do_PUT(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            m = _DEVICE_ROUTE_RE.match(path)
            if not m or m.group(2) != "display":
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown PUT route: {path}"})
                return
            self._handle_display_write(m.group(1))

        def do_POST(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            m = _DEVICE_ROUTE_RE.match(path)
            if not m:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown POST route: {path}"})
                return

            device_id, action = m.group(1), m.group(2)
            if action == "display":
                self._handle_display_write(device_id)
                return

            if action == "push":
                if ble_mgr is None:
                    self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "BLE transport is disabled"})
                    return
                queued = ble_mgr.notify_display_updated(device_id, force=True)
                self._send_json(
                    HTTPStatus.OK if queued else HTTPStatus.NOT_FOUND,
                    {"device_id": device_id, "ble_push_queued": queued},
                )
                return

            if action == "uplink":
                try:
                    data = self._read_json()
                    pkt = UplinkPacket.from_dict(data)
                    decision = engine.ingest_uplink(device_id, pkt)
                except ValidationError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return

                payload = decision.to_dict()
                payload["device_id"] = device_id
                if decision.need_refresh:
                    payload["frame_url"] = f"/api/v1/devices/{device_id}/frame.bin"
                self._send_json(HTTPStatus.OK, payload)
                return

            self._send_json(HTTPStatus.METHOD_NOT_ALLOWED, {"error": f"POST not allowed on /{action}"})

    return GatewayHandler


def _load_config(config_path: str) -> dict[str, Any]:
    if not config_path:
        return {}
    p = Path(config_path)
    if not p.exists():
        log.warning("Config file not found: %s (using defaults/env)", config_path)
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def create_server(
    host: str,
    port: int,
    engine: GatewayEngine | None = None,
    ble_mgr: BleTransportManager | None = None,
    ha_bridge: HomeAssistantBridge | None = None,
) -> tuple[ThreadingHTTPServer, GatewayEngine]:
    eng = engine or GatewayEngine()
    httpd = ThreadingHTTPServer((host, port), make_handler(eng, ble_mgr=ble_mgr, ha_bridge=ha_bridge))
    return httpd, eng


def main() -> None:
    parser = argparse.ArgumentParser(description="FnOS E-Ink Home Assistant Display & BLE Gateway")
    parser.add_argument("--host", default=os.environ.get("GATEWAY_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("GATEWAY_PORT", "8780")))
    parser.add_argument("--config", default=os.environ.get("GATEWAY_CONFIG", ""))
    parser.add_argument(
        "--enable-ble",
        action="store_true",
        default=os.environ.get("ENABLE_BLE", "0").lower() in ("1", "true", "yes"),
        help="Start background Bleak BLE scanner & GATT frame pusher",
    )
    parser.add_argument("--ble-adapter", default=os.environ.get("BLE_ADAPTER", "") or None)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    cfg = _load_config(args.config)
    device_map: dict[str, str] = {}
    room_names: dict[str, str] = {}
    mac_map: dict[str, str] = {}
    devices_cfg: dict[str, Any] = cfg.get("devices", {})

    # Optional env override: EINK_DEVICE_MAP="AC:A2:6A:65:93:8E=living_room,EINK-938E=living_room"
    env_map = os.environ.get("EINK_DEVICE_MAP", "").strip()
    if env_map:
        for pair in env_map.split(","):
            if "=" in pair:
                k, v = pair.split("=", 1)
                device_map[k.strip().upper()] = v.strip()

    for dev_id, dcfg in devices_cfg.items():
        room = dcfg.get("room", dev_id)
        room_names[dev_id] = room
        mac = str(dcfg.get("ble_mac", "")).strip()
        if mac:
            mac_map[dev_id] = mac
        for key in ("ble_mac", "ble_name"):
            val = str(dcfg.get(key, "")).strip()
            if val:
                device_map[val.upper()] = dev_id

    ha_bridge = HomeAssistantBridge.from_env(room_names=room_names, mac_map=mac_map)
    engine = GatewayEngine(on_telemetry_uplink=ha_bridge.publish_telemetry)

    for dev_id, dcfg in devices_cfg.items():
        engine.register_device(
            dev_id,
            DevicePolicyConfig(
                default_room=dcfg.get("room", dev_id),
                mac_address=dcfg.get("ble_mac", ""),
                min_refresh_sec=int(dcfg.get("min_refresh_sec", 300)),
                temp_delta_c=float(dcfg.get("temp_delta_c", 0.3)),
                humidity_delta_pct=float(dcfg.get("humidity_delta_pct", 2.0)),
                co2_delta_ppm=int(dcfg.get("co2_delta_ppm", 50)),
            ),
        )
        # Render an initial standby frame so first BLE wakeup can sync immediately if configured
        init_display = dcfg.get("initial_display")
        if init_display:
            engine.update_display(dev_id, DisplayRequest.from_dict(init_display))

    ble_mgr: BleTransportManager | None = None
    if args.enable_ble:
        ble_mgr = BleTransportManager(engine, device_map=device_map, adapter=args.ble_adapter)
        ble_mgr.start()

    def handle_mqtt_display(dev_id: str, payload: dict[str, Any]) -> None:
        try:
            req = DisplayRequest.from_dict(payload)
            st, res = engine.update_display(dev_id, req)
            log.info("[MQTT display/set] %s -> hash=%s (%dB)", dev_id, res.encoded.frame_hash_hex, res.encoded.payload_bytes)
            if ble_mgr is not None:
                force_push = req.policy.priority == "urgent" or st.current_frame_hash != res.encoded.frame_hash_hex
                ble_mgr.notify_display_updated(dev_id, force=force_push)
        except Exception as exc:
            log.warning("[MQTT display/set] rejected for %s: %s", dev_id, exc)

    def handle_mqtt_command(dev_id: str, cmd: str) -> None:
        if cmd.lower() == "refresh" and ble_mgr is not None:
            log.info("[MQTT command] force refresh requested for %s", dev_id)
            ble_mgr.notify_display_updated(dev_id, force=True)

    ha_bridge.set_command_callbacks(on_mqtt_display=handle_mqtt_display, on_mqtt_command=handle_mqtt_command)

    httpd, _ = create_server(args.host, args.port, engine=engine, ble_mgr=ble_mgr, ha_bridge=ha_bridge)
    log.info(
        "E-Ink HA Gateway v%s listening on http://%s:%d (BLE=%s, devices=%s)",
        __version__,
        args.host,
        args.port,
        "ON" if args.enable_ble else "OFF",
        list(devices_cfg.keys()) or ["auto"],
    )
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        log.info("Shutting down gateway server...")
    finally:
        if ble_mgr is not None:
            ble_mgr.stop()
        ha_bridge.close()
        httpd.server_close()


if __name__ == "__main__":
    main()
