#!/usr/bin/env python3
"""
Render sample HA payloads through the real Gateway Renderer v2 (>=16px CJK bold),
save 2x preview PNGs, and export the split-mode frame directly into
`firmware/main/demo_frame_bwr.h` for live verification on the physical SSD1683 glass.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_DIR))

from gateway.models import DisplayRequest, TelemetryData  # noqa: E402
from gateway.renderer import EInkRenderer, export_c_header  # noqa: E402


def main() -> None:
    renderer = EInkRenderer()

    # Sample 1: Realistic HA mixed panel (washer alert + todo + express pickup + done)
    split_req = DisplayRequest.from_dict(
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
                    {"type": "kv", "text": "室外天气", "tag": "18°C 晴"},
                    {"type": "done", "text": "给客厅绿植浇水"},
                ],
            },
        }
    )
    telem = TelemetryData(
        temperature_c=24.6,
        humidity_pct=54.0,
        co2_ppm=680,
        battery_pct=92,
        sensor_source="SCD41",
    )

    res_split = renderer.render(split_req, device_telemetry=telem)
    previews_dir = PROJECT_DIR / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)

    split_png = previews_dir / "v2_gateway_split_preview.png"
    split_png.write_bytes(res_split.to_png_bytes(scale=2))

    # Export exact SSD1683 planes to firmware header
    fw_header = PROJECT_DIR / "firmware" / "main" / "demo_frame_bwr.h"
    export_c_header(
        res_split.bw_plane,
        res_split.red_plane,
        fw_header,
        banner="gateway/tools/render_to_firmware.py (Gateway v2 >=16px)",
    )

    # Sample 2: Full-screen urgent alert mode preview
    full_req = DisplayRequest.from_dict(
        {
            "mode": "full",
            "room": "玄关",
            "time_text": "12/10 周四 23:18",
            "panel": {
                "title": "全屋安全提醒",
                "badge": {"text": "紧急", "color": "red"},
                "items": [
                    {
                        "type": "alert",
                        "text": "阳台洗衣机已结束 30 分钟，请及时取出晾晒",
                        "wrap": 2,
                        "color": "red",
                    },
                    {"type": "alert", "text": "厨房净水器滤芯余量仅剩 8%", "color": "red"},
                    {"type": "kv", "text": "客厅温湿度 / CO2", "tag": "24.6°C 54% 680ppm"},
                    {"type": "info", "text": "明日早高峰预计有小雨，出门带伞"},
                ],
            },
            "policy": {"priority": "urgent"},
        }
    )
    res_full = renderer.render(full_req, device_telemetry=telem)
    full_png = previews_dir / "v2_gateway_full_preview.png"
    full_png.write_bytes(res_full.to_png_bytes(scale=2))

    print(
        f"[SPLIT] hash={res_split.encoded.frame_hash_hex} "
        f"raw={res_split.encoded.raw_bytes}B -> zlib={res_split.encoded.payload_bytes}B "
        f"({res_split.encoded.compression_ratio*100:.1f}%) "
        f"items={res_split.rendered_items}/{res_split.total_items} truncated={res_split.truncated}\n"
        f"  preview : {split_png}\n"
        f"  firmware: {fw_header}\n"
        f"[FULL ] hash={res_full.encoded.frame_hash_hex} "
        f"zlib={res_full.encoded.payload_bytes}B "
        f"items={res_full.rendered_items}/{res_full.total_items} truncated={res_full.truncated}\n"
        f"  preview : {full_png}"
    )


if __name__ == "__main__":
    main()
