"""
Lightweight Zero-Bloat HTTP REST Gateway Server (stdlib + Pillow only).

Endpoints:
  GET  /health
  GET  /api/v1/devices
  GET  /api/v1/devices/{id}/status
  PUT  /api/v1/devices/{id}/display     (also accepts POST for HA rest_command convenience)
  POST /api/v1/devices/{id}/uplink      (60s sensor uplink + refresh decision)
  GET  /api/v1/devices/{id}/preview.png (?scale=1|2)
  GET  /api/v1/devices/{id}/frame.bin   (compressed EINK v1 wire packet)

Run:
  python3 -m gateway.server --host 0.0.0.0 --port 8780
"""

from __future__ import annotations

import argparse
import json
import logging
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import __version__
from .models import DisplayRequest, UplinkPacket, ValidationError
from .scheduler import GatewayEngine

log = logging.getLogger("eink_gateway")

_DEVICE_ROUTE_RE = re.compile(r"^/api/v1/devices/([A-Za-z0-9_.-]+)/(display|uplink|preview\.png|frame\.bin|status)$")


def make_handler(engine: GatewayEngine) -> type[BaseHTTPRequestHandler]:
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

        def _read_json(self) -> Any:
            raw_len = self.headers.get("Content-Length")
            if not raw_len:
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
                self._send_json(HTTPStatus.OK, {"status": "ok", "version": __version__})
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


def create_server(host: str, port: int, engine: GatewayEngine | None = None) -> tuple[ThreadingHTTPServer, GatewayEngine]:
    eng = engine or GatewayEngine()
    httpd = ThreadingHTTPServer((host, port), make_handler(eng))
    return httpd, eng


def main() -> None:
    parser = argparse.ArgumentParser(description="FnOS E-Ink Home Assistant Display Gateway")
    parser.add_argument("--host", default="0.0.0.0", help="Bind address (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8780, help="HTTP port (default: 8780)")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    httpd, _ = create_server(args.host, args.port)
    log.info("E-Ink HA Gateway v%s listening on http://%s:%d", __version__, args.host, args.port)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        log.info("Shutting down gateway server...")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
