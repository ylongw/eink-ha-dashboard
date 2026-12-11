"""End-to-end closed-loop tests for the FnOS E-Ink HA Display Gateway."""

from __future__ import annotations

import base64
import io
import json
import threading
import unittest
import urllib.error
import urllib.request
from PIL import Image, ImageDraw

from gateway.ble_protocol import (
    ADV_FLAG_CO2_FRESH,
    ADV_FLAG_SCD41_OK,
    ADV_FLAG_USB_POWERED,
    CTRL_RSP_OK,
    decode_adv_telemetry,
    decode_ctrl_response,
    encode_ctrl_begin,
)
from gateway.models import DisplayRequest, TelemetryData, UplinkPacket, ValidationError
from gateway.protocol import (
    CODEC_ZLIB,
    PLANE_BYTES,
    decode_frame_packet,
    encode_frame_packet,
)
from gateway.renderer import BLACK, RED, WHITE, EInkRenderer
from gateway.scheduler import DevicePolicyConfig, GatewayEngine
from gateway.server import create_server


class FakeClock:
    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, sec: float) -> None:
        self.t += sec


def _http_json(url: str, method: str = "GET", payload: dict | None = None) -> tuple[int, dict]:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        try:
            return err.code, json.loads(err.read().decode("utf-8"))
        finally:
            err.close()


def _http_bytes(url: str) -> tuple[int, bytes, str]:
    with urllib.request.urlopen(url, timeout=5) as resp:
        return resp.status, resp.read(), resp.headers.get("Content-Type", "")


class TestGatewayE2E(unittest.TestCase):
    def test_schema_validation_rejects_bad_inputs(self) -> None:
        with self.assertRaises(ValidationError):
            DisplayRequest.from_dict({"mode": "invalid"})
        with self.assertRaises(ValidationError):
            DisplayRequest.from_dict({"panel": {"items": [{"type": "bogus", "text": "x"}]}})
        with self.assertRaises(ValidationError):
            DisplayRequest.from_dict({"panel": {"items": [{"type": "todo", "text": ""}]}})
        with self.assertRaises(ValidationError):
            DisplayRequest.from_dict({"mode": "raw"})  # missing raw_png_base64
        with self.assertRaises(ValidationError):
            DisplayRequest.from_dict(
                {"panel": {"items": [{"type": "info", "text": f"item {i}"} for i in range(11)]}}
            )

    def test_deterministic_render_and_wire_codec_roundtrip(self) -> None:
        renderer = EInkRenderer()
        req = DisplayRequest.from_dict(
            {
                "mode": "split",
                "room": "客厅",
                "time_text": "12/10 周四 23:15",
                "panel": {
                    "title": "客厅动态",
                    "badge": {"text": "1告警", "color": "red"},
                    "items": [
                        {"type": "alert", "text": "洗衣机已完成未取", "tag": "25m", "color": "red"},
                        {"type": "todo", "text": "丢垃圾（厨余/回收）"},
                        {"type": "info", "text": "丰巢东门快递", "tag": "4821"},
                        {"type": "done", "text": "给客厅绿植浇水"},
                    ],
                },
            }
        )
        telem = TelemetryData(temperature_c=24.6, humidity_pct=54.0, co2_ppm=680, battery_pct=92)

        r1 = renderer.render(req, device_telemetry=telem)
        r2 = renderer.render(req, device_telemetry=telem)

        self.assertEqual(r1.encoded.frame_hash_hex, r2.encoded.frame_hash_hex)
        self.assertEqual(r1.bw_plane, r2.bw_plane)
        self.assertEqual(r1.red_plane, r2.red_plane)
        self.assertEqual(len(r1.bw_plane), PLANE_BYTES)
        self.assertEqual(len(r1.red_plane), PLANE_BYTES)
        self.assertEqual(r1.encoded.codec, CODEC_ZLIB)
        # BWR dashboard compresses dramatically (< 6 KB vs 30 KB raw)
        self.assertLess(r1.encoded.payload_bytes, 6000)
        self.assertEqual(r1.rendered_items, 4)
        self.assertFalse(r1.truncated)

        # Round-trip wire decode
        bw_dec, red_dec, h_dec, fast = decode_frame_packet(r1.encoded.packet)
        self.assertEqual(bw_dec, r1.bw_plane)
        self.assertEqual(red_dec, r1.red_plane)
        self.assertEqual(h_dec, r1.encoded.frame_hash_u32)
        self.assertFalse(fast)

        # Corrupt a byte -> must fail CRC32
        corrupted = bytearray(r1.encoded.packet)
        corrupted[-1] ^= 0xFF
        with self.assertRaises(ValueError):
            decode_frame_packet(bytes(corrupted))

    def test_overflow_truncation_and_full_and_raw_modes(self) -> None:
        renderer = EInkRenderer()

        # 9 items -> must cleanly truncate within 200px height budget
        overflow_req = DisplayRequest.from_dict(
            {
                "mode": "split",
                "room": "书房",
                "time_text": "12/10 23:20",
                "panel": {
                    "title": "长列表测试",
                    "items": [{"type": "todo", "text": f"待办事项编号 {i + 1}"} for i in range(9)],
                },
            }
        )
        res_ov = renderer.render(overflow_req, device_telemetry=TelemetryData(temperature_c=23.0, humidity_pct=50.0))
        self.assertTrue(res_ov.truncated)
        self.assertGreaterEqual(res_ov.rendered_items, 4)
        self.assertLess(res_ov.rendered_items, 9)

        # Full-screen alert mode
        full_req = DisplayRequest.from_dict(
            {
                "mode": "full",
                "room": "玄关",
                "time_text": "12/10 23:20",
                "panel": {
                    "title": "安全提醒",
                    "badge": {"text": "紧急", "color": "red"},
                    "items": [
                        {"type": "alert", "text": "入户大门已开启超过 5 分钟，请确认锁闭", "wrap": 2, "color": "red"},
                        {"type": "kv", "text": "客厅窗户", "tag": "已关闭"},
                    ],
                },
            }
        )
        res_full = renderer.render(full_req)
        self.assertEqual(res_full.rendered_items, 2)
        self.assertFalse(res_full.truncated)
        self.assertGreater(res_full.red_ratio, 0.005)

        # Raw PNG passthrough mode
        img = Image.new("RGB", (400, 300), WHITE)
        d = ImageDraw.Draw(img)
        d.rectangle([20, 20, 120, 120], fill=BLACK)
        d.rectangle([200, 20, 300, 120], fill=RED)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        raw_req = DisplayRequest.from_dict(
            {"mode": "raw", "raw_png_base64": base64.b64encode(buf.getvalue()).decode("ascii")}
        )
        res_raw = renderer.render(raw_req)
        self.assertGreater(res_raw.black_ratio, 0.05)
        self.assertGreater(res_raw.red_ratio, 0.05)

    def test_http_closed_loop_uplink_throttle_and_urgent_bypass(self) -> None:
        clock = FakeClock()
        mqtt_events: list[tuple[str, TelemetryData]] = []

        engine = GatewayEngine(clock=clock, on_telemetry_uplink=lambda dev, t: mqtt_events.append((dev, t)))
        engine.register_device(
            "living_room",
            DevicePolicyConfig(default_room="客厅", mac_address="AC:A2:6A:65:93:8C", min_refresh_sec=300),
        )

        httpd, _ = create_server("127.0.0.1", 0, engine=engine)
        port = httpd.server_address[1]
        base = f"http://127.0.0.1:{port}"
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()

        try:
            # 0. Health check
            code, health = _http_json(f"{base}/health")
            self.assertEqual(code, 200)
            self.assertEqual(health["status"], "ok")

            # 1. HA pushes Zone A time + Zone C mixed alerts/todos
            code, disp = _http_json(
                f"{base}/api/v1/devices/living_room/display",
                method="PUT",
                payload={
                    "mode": "split",
                    "room": "客厅",
                    "time_text": "12/10 周四 23:15",
                    "panel": {
                        "title": "客厅动态",
                        "badge": {"text": "3项", "color": "black"},
                        "items": [
                            {"type": "todo", "text": "丢垃圾（厨余/回收）"},
                            {"type": "info", "text": "丰巢东门快递", "tag": "4821"},
                            {"type": "done", "text": "给客厅绿植浇水"},
                        ],
                    },
                },
            )
            self.assertEqual(code, 200)
            self.assertFalse(disp["truncated"])
            self.assertEqual(disp["rendered_items"], 3)

            # 2. ESP32-C3 wakes up (t=0s) with 60s sensor telemetry & empty/stale hash -> MUST refresh!
            code, dec1 = _http_json(
                f"{base}/api/v1/devices/living_room/uplink",
                method="POST",
                payload={
                    "temperature_c": 24.6,
                    "humidity_pct": 54.0,
                    "co2_ppm": 680,
                    "battery_pct": 92,
                    "current_frame_hash": "00000000",
                },
            )
            self.assertEqual(code, 200)
            self.assertTrue(dec1["need_refresh"])
            self.assertEqual(dec1["reason"], "hash_changed")
            self.assertEqual(len(mqtt_events), 1)
            target_h1 = dec1["target_hash"]

            # 3. Fetch compressed wire frame & preview PNG
            f_code, frame_bin, f_ct = _http_bytes(f"{base}/api/v1/devices/living_room/frame.bin")
            self.assertEqual(f_code, 200)
            self.assertEqual(f_ct, "application/octet-stream")
            _, _, dec_hash, _ = decode_frame_packet(frame_bin)
            self.assertEqual(f"{dec_hash:08x}", target_h1)

            p_code, png_bytes, p_ct = _http_bytes(f"{base}/api/v1/devices/living_room/preview.png?scale=2")
            self.assertEqual(p_code, 200)
            self.assertEqual(p_ct, "image/png")
            self.assertTrue(png_bytes.startswith(b"\x89PNG"))

            # 4. Next 60s wakeup reports matching hash -> up_to_date (no refresh!)
            clock.advance(60)
            code, dec2 = _http_json(
                f"{base}/api/v1/devices/living_room/uplink",
                method="POST",
                payload={
                    "temperature_c": 24.7,  # < 0.3C delta -> no re-render
                    "humidity_pct": 54.5,
                    "co2_ppm": 690,
                    "battery_pct": 92,
                    "current_frame_hash": target_h1,
                },
            )
            self.assertEqual(code, 200)
            self.assertFalse(dec2["need_refresh"])
            self.assertEqual(dec2["reason"], "up_to_date")

            # 5. HA updates time_text at t=120s with normal priority -> throttled (<300s min_refresh_sec)
            clock.advance(60)
            _http_json(
                f"{base}/api/v1/devices/living_room/display",
                method="PUT",
                payload={
                    "mode": "split",
                    "room": "客厅",
                    "time_text": "12/10 周四 23:17",
                    "panel": {"title": "客厅动态", "items": [{"type": "todo", "text": "丢垃圾（厨余/回收）"}]},
                    "policy": {"priority": "normal"},
                },
            )
            code, dec3 = _http_json(
                f"{base}/api/v1/devices/living_room/uplink",
                method="POST",
                payload={
                    "temperature_c": 24.7,
                    "humidity_pct": 54.5,
                    "co2_ppm": 690,
                    "battery_pct": 92,
                    "current_frame_hash": target_h1,
                },
            )
            self.assertEqual(code, 200)
            self.assertFalse(dec3["need_refresh"])
            self.assertEqual(dec3["reason"], "throttled")
            self.assertGreater(dec3["retry_after_sec"], 0)

            # 6. HA sends URGENT washer-done alert at t=180s -> bypasses throttle immediately!
            clock.advance(60)
            _http_json(
                f"{base}/api/v1/devices/living_room/display",
                method="PUT",
                payload={
                    "mode": "split",
                    "room": "客厅",
                    "time_text": "12/10 周四 23:18",
                    "panel": {
                        "title": "客厅动态",
                        "badge": {"text": "1告警", "color": "red"},
                        "items": [
                            {"type": "alert", "text": "洗衣机已完成未取", "tag": "25m", "color": "red"},
                            {"type": "todo", "text": "丢垃圾（厨余/回收）"},
                        ],
                    },
                    "policy": {"priority": "urgent"},
                },
            )
            code, dec4 = _http_json(
                f"{base}/api/v1/devices/living_room/uplink",
                method="POST",
                payload={
                    "temperature_c": 24.7,
                    "humidity_pct": 54.5,
                    "co2_ppm": 690,
                    "battery_pct": 92,
                    "current_frame_hash": target_h1,
                },
            )
            self.assertEqual(code, 200)
            self.assertTrue(dec4["need_refresh"])
            self.assertEqual(dec4["reason"], "urgent_update")

            # 7. Bad payload returns 400
            code, err_body = _http_json(
                f"{base}/api/v1/devices/living_room/display",
                method="PUT",
                payload={"mode": "bogus"},
            )
            self.assertEqual(code, 400)
            self.assertIn("error", err_body)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_ble_protocol_codec_matches_esp32_struct(self) -> None:
        import struct

        flags = ADV_FLAG_CO2_FRESH | ADV_FLAG_USB_POWERED | ADV_FLAG_SCD41_OK
        raw_adv = struct.pack("<BBHhHHHI", 1, flags, 42, 2235, 6470, 575, 0, 0x718C9BE9)
        self.assertEqual(len(raw_adv), 16)
        dec = decode_adv_telemetry(raw_adv)
        self.assertEqual(dec.seq, 42)
        self.assertAlmostEqual(dec.temperature_c, 22.35, places=2)
        self.assertAlmostEqual(dec.humidity_pct, 64.7, places=1)
        self.assertEqual(dec.co2_ppm, 575)
        self.assertEqual(dec.battery_pct, 100)  # USB powered
        self.assertTrue(dec.co2_fresh)
        self.assertTrue(dec.usb_powered)
        self.assertTrue(dec.scd41_ok)
        self.assertEqual(dec.current_frame_hash_hex, "718c9be9")

        begin_pkt = encode_ctrl_begin(2880, 0x718C9BE9)
        self.assertEqual(len(begin_pkt), 9)
        self.assertEqual(begin_pkt[0], 0x01)
        self.assertEqual(decode_ctrl_response(struct.pack("<BI", CTRL_RSP_OK, 0x718C9BE9)), (CTRL_RSP_OK, 0x718C9BE9))


if __name__ == "__main__":
    unittest.main()
