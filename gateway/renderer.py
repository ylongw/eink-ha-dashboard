"""
High-Legibility 400x300 @ 120 DPI BWR (Black/White/Red) E-Ink Renderer (v2).

Empirically calibrated on Good Display GDEY042Z98 (SSD1683, 4.2" 120 DPI):
  - Body CJK font floor: >= 16 px bold (eliminates 12 px stroke fuzziness).
  - Red accents prefer bold foreground or 2px red-outline pills on white rather
    than tiny white-on-red text, maximizing optical contrast on 3-color microcapsules.
  - 100% deterministic: identical DisplayRequest + TelemetryData -> identical bytes & hash.
"""

from __future__ import annotations

import base64
import io
import os
from dataclasses import dataclass
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

from .models import DisplayRequest, PanelItem, PanelSpec, TelemetryData
from .protocol import (
    PANEL_HEIGHT,
    PANEL_WIDTH,
    PLANE_BYTES,
    EncodedFrame,
    encode_frame_packet,
)

WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
RED = (210, 28, 28)

CJK_FONT_CANDIDATES = [
    os.environ.get("EINK_FONT_CJK", ""),
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
]

LATIN_FONT_CANDIDATES = [
    os.environ.get("EINK_FONT_LATIN", ""),
    "/System/Library/Fonts/SFNS.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]

MONO_FONT_CANDIDATES = [
    os.environ.get("EINK_FONT_MONO", ""),
    "/System/Library/Fonts/SFNSMono.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
]


@dataclass(frozen=True)
class RenderResult:
    image: Image.Image
    bw_plane: bytes
    red_plane: bytes
    encoded: EncodedFrame
    rendered_items: int
    total_items: int
    truncated: bool
    black_ratio: float
    red_ratio: float

    def to_png_bytes(self, scale: int = 1) -> bytes:
        img = self.image
        if scale > 1:
            img = img.resize((PANEL_WIDTH * scale, PANEL_HEIGHT * scale), Image.Resampling.NEAREST)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()


def _load_font(candidates: list[str], size: int) -> ImageFont.FreeTypeFont:
    for path in candidates:
        if not path:
            continue
        p = Path(path)
        if p.exists():
            return ImageFont.truetype(str(p), size)
    # Fallback to default Pillow font if system fonts missing
    return ImageFont.load_default(size=size)


class EInkRenderer:
    """Stateless, deterministic 400x300 BWR dashboard renderer."""

    def __init__(self) -> None:
        self._font_cache: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}
        self._measure_draw = ImageDraw.Draw(Image.new("L", (1, 1)))

    def _font(self, family: str, size: int) -> ImageFont.FreeTypeFont:
        key = (family, size)
        if key not in self._font_cache:
            cands = {
                "cjk": CJK_FONT_CANDIDATES,
                "latin": LATIN_FONT_CANDIDATES,
                "mono": MONO_FONT_CANDIDATES,
            }[family]
            self._font_cache[key] = _load_font(cands, size)
        return self._font_cache[key]

    def _text_size(self, text: str, font: ImageFont.FreeTypeFont) -> tuple[int, int]:
        if not text:
            return (0, 0)
        l, t, r, b = self._measure_draw.textbbox((0, 0), text, font=font)
        return (r - l, b - t)

    def _draw_sharp_text(
        self,
        canvas: Image.Image,
        xy: tuple[int, int],
        text: str,
        font: ImageFont.FreeTypeFont,
        color: tuple[int, int, int],
        threshold: int = 92,
    ) -> tuple[int, int, int, int]:
        if not text:
            return (xy[0], xy[1], xy[0], xy[1])
        mask = Image.new("L", canvas.size, 0)
        mdraw = ImageDraw.Draw(mask)
        mdraw.text(xy, text, font=font, fill=255)
        bbox = mdraw.textbbox(xy, text, font=font)
        hard = mask.point(lambda p: 255 if p >= threshold else 0, mode="1")
        canvas.paste(color, (0, 0), hard)
        return bbox

    def _draw_centered_text(
        self,
        canvas: Image.Image,
        box: tuple[int, int, int, int],
        text: str,
        font: ImageFont.FreeTypeFont,
        color: tuple[int, int, int],
        threshold: int = 90,
    ) -> None:
        l, t, r, b = self._measure_draw.textbbox((0, 0), text, font=font)
        tw, th = r - l, b - t
        x = box[0] + (box[2] - box[0] - tw) // 2 - l
        y = box[1] + (box[3] - box[1] - th) // 2 - t
        self._draw_sharp_text(canvas, (x, y), text, font, color, threshold=threshold)

    def _wrap_text(self, text: str, font: ImageFont.FreeTypeFont, max_w: int, max_lines: int) -> list[str]:
        """Greedy pixel-accurate wrap supporting CJK + ASCII mixed strings."""
        if not text or max_w <= 8:
            return []
        lines: list[str] = []
        remaining = text

        for line_idx in range(max_lines):
            if not remaining:
                break
            if self._text_size(remaining, font)[0] <= max_w:
                lines.append(remaining)
                remaining = ""
                break

            is_last = line_idx == max_lines - 1
            ellipsis = "…" if is_last else ""
            limit_w = max_w - (self._text_size(ellipsis, font)[0] if ellipsis else 0)

            cut = 1
            for i in range(1, len(remaining) + 1):
                if self._text_size(remaining[:i], font)[0] <= limit_w:
                    cut = i
                else:
                    break

            lines.append(remaining[:cut].rstrip() + ellipsis)
            remaining = remaining[cut:].lstrip()

        return lines

    # ------------------------------------------------------------------
    # Zone A: Top Status Bar (400 x 34 px)
    # ------------------------------------------------------------------
    def _draw_header(
        self,
        img: Image.Image,
        draw: ImageDraw.ImageDraw,
        room: str,
        time_text: str,
        battery_pct: int | None,
    ) -> None:
        draw.rectangle([0, 0, PANEL_WIDTH - 1, 33], fill=BLACK)
        draw.rectangle([0, 0, 5, 33], fill=RED)

        f_room = self._font("cjk", 18)
        f_time = self._font("cjk", 15)

        title = room or "智能看板"
        self._draw_sharp_text(img, (13, 7), title, f_room, WHITE, threshold=90)

        # Battery icon on far right (x = 358..390)
        bx0, by0, bx1, by1 = 358, 10, 388, 24
        draw.rectangle([bx0, by0, bx1, by1], outline=WHITE, width=2)
        draw.rectangle([bx1 + 1, by0 + 4, bx1 + 4, by1 - 4], fill=WHITE)
        if battery_pct is not None:
            fill_max = (bx1 - bx0) - 6
            fill_w = max(2, int(round(fill_max * (battery_pct / 100.0))))
            bar_color = RED if battery_pct <= 20 else WHITE
            draw.rectangle([bx0 + 3, by0 + 3, bx0 + 3 + fill_w, by1 - 3], fill=bar_color)
        else:
            # USB / unknown indicator: subtle horizontal dash inside battery
            draw.line([bx0 + 6, (by0 + by1) // 2, bx1 - 6, (by0 + by1) // 2], fill=WHITE, width=2)

        # Caller-owned time string right-aligned to the left of battery icon
        if time_text:
            tw, _ = self._text_size(time_text, f_time)
            tx = max(120, bx0 - 10 - tw)
            self._draw_sharp_text(img, (tx, 9), time_text, f_time, WHITE, threshold=90)

    # ------------------------------------------------------------------
    # Zone B: Left Telemetry Slot (x=6..151, y=40..292 -> 146 x 252 px)
    # ------------------------------------------------------------------
    def _draw_telemetry_zone(
        self,
        img: Image.Image,
        draw: ImageDraw.ImageDraw,
        telem: TelemetryData,
    ) -> None:
        x0, y0, x1, y1 = 6, 40, 151, 292
        draw.rounded_rectangle([x0, y0, x1, y1], radius=6, outline=BLACK, width=2)

        f_label = self._font("cjk", 15)
        f_temp = self._font("latin", 42)
        f_unit = self._font("latin", 19)
        f_hum = self._font("cjk", 17)
        f_co2 = self._font("latin", 28)
        f_ppm = self._font("mono", 14)
        f_badge = self._font("cjk", 14)
        f_foot = self._font("mono", 13)

        # Header inside telemetry box
        draw.ellipse([x0 + 10, y0 + 12, x0 + 18, y0 + 20], fill=RED)
        self._draw_sharp_text(img, (x0 + 24, y0 + 8), "室内环境", f_label, BLACK, threshold=90)

        # Big temperature reading
        temp_str = f"{telem.temperature_c:.1f}" if telem.temperature_c is not None else "--.-"
        t_font = self._font("latin", 36) if len(temp_str) >= 5 else f_temp
        tbox = self._draw_sharp_text(img, (x0 + 10, y0 + 34), temp_str, t_font, BLACK, threshold=98)
        self._draw_sharp_text(img, (min(tbox[2] + 3, x1 - 28), y0 + 40), "°C", f_unit, RED, threshold=92)

        # Humidity row
        draw.line([x0 + 10, y0 + 88, x1 - 10, y0 + 88], fill=BLACK, width=1)
        hum_str = f"湿度 {telem.humidity_pct:.0f}%" if telem.humidity_pct is not None else "湿度 --%"
        self._draw_sharp_text(img, (x0 + 10, y0 + 97), hum_str, f_hum, BLACK, threshold=90)

        # Middle block: CO2 if present, otherwise large comfort status
        draw.line([x0 + 10, y0 + 130, x1 - 10, y0 + 130], fill=BLACK, width=2)
        if telem.co2_ppm is not None:
            self._draw_sharp_text(img, (x0 + 10, y0 + 142), "CO2", f_label, BLACK, threshold=90)
            if telem.co2_ppm <= 800:
                co2_tag, co2_col = "优·清新", BLACK
            elif telem.co2_ppm <= 1200:
                co2_tag, co2_col = "良·适中", BLACK
            else:
                co2_tag, co2_col = "请通风", RED

            pill = (x0 + 60, y0 + 139, x1 - 8, y0 + 162)
            draw.rounded_rectangle(pill, radius=4, outline=co2_col, width=2)
            self._draw_centered_text(img, pill, co2_tag, f_badge, co2_col, threshold=90)

            cbox = self._draw_sharp_text(
                img,
                (x0 + 10, y0 + 172),
                str(telem.co2_ppm),
                f_co2,
                RED if telem.co2_ppm > 1200 else BLACK,
                threshold=98,
            )
            self._draw_sharp_text(img, (cbox[2] + 4, y0 + 185), "ppm", f_ppm, BLACK, threshold=90)
        else:
            # SHT40-only balanced comfort block
            if telem.humidity_pct is None:
                comfort, c_col = "等待传感", BLACK
            elif 40 <= telem.humidity_pct <= 65 and (
                telem.temperature_c is None or 20 <= telem.temperature_c <= 27
            ):
                comfort, c_col = "体感舒适", BLACK
            elif telem.humidity_pct < 40:
                comfort, c_col = "空气偏干", RED
            elif telem.humidity_pct > 65:
                comfort, c_col = "空气偏湿", RED
            else:
                comfort, c_col = "注意温差", RED

            pill = (x0 + 12, y0 + 146, x1 - 12, y0 + 182)
            draw.rounded_rectangle(pill, radius=5, outline=c_col, width=2)
            self._draw_centered_text(img, pill, comfort, self._font("cjk", 18), c_col, threshold=90)

        # Footer line inside telemetry card
        draw.line([x0 + 10, y1 - 30, x1 - 10, y1 - 30], fill=BLACK, width=1)
        if telem.battery_pct is not None:
            foot_str = f"BAT {telem.battery_pct}%"
            foot_col = RED if telem.battery_pct <= 20 else BLACK
        elif telem.sensor_source:
            foot_str = telem.sensor_source[:11]
            foot_col = BLACK
        else:
            foot_str = "60s BLE"
            foot_col = BLACK
        self._draw_sharp_text(img, (x0 + 10, y1 - 22), foot_str, f_foot, foot_col, threshold=88)

    # ------------------------------------------------------------------
    # Zone C: Caller-Controlled Content Slot (split: 236x252, full: 388x252)
    # ------------------------------------------------------------------
    def _draw_item_icon(
        self,
        draw: ImageDraw.ImageDraw,
        item_type: str,
        x: int,
        y: int,
        color: tuple[int, int, int],
    ) -> None:
        # 16x16 crisp geometric icon aligned vertically with 16px text
        if item_type == "alert":
            draw.rounded_rectangle([x, y, x + 16, y + 16], radius=3, fill=RED)
            draw.rectangle([x + 7, y + 3, x + 9, y + 10], fill=WHITE)
            draw.rectangle([x + 7, y + 12, x + 9, y + 14], fill=WHITE)
        elif item_type == "todo":
            draw.rounded_rectangle([x, y, x + 16, y + 16], radius=3, outline=color, width=2)
        elif item_type == "done":
            draw.rounded_rectangle([x, y, x + 16, y + 16], radius=3, fill=BLACK)
            draw.line([(x + 3, y + 8), (x + 7, y + 12), (x + 13, y + 4)], fill=WHITE, width=2)
        elif item_type == "info":
            draw.ellipse([x + 4, y + 4, x + 12, y + 12], fill=color)

    def _draw_content_zone(
        self,
        img: Image.Image,
        draw: ImageDraw.ImageDraw,
        box: tuple[int, int, int, int],
        panel: PanelSpec,
        body_font_size: int = 16,
    ) -> tuple[int, bool]:
        x0, y0, x1, y1 = box
        draw.rounded_rectangle([x0, y0, x1, y1], radius=6, outline=BLACK, width=2)

        f_title = self._font("cjk", 18)
        f_badge = self._font("cjk", 14)
        f_body = self._font("cjk", body_font_size)
        f_tag = self._font("cjk", 15)
        f_more = self._font("cjk", 14)

        pad_x = 10
        inner_x0 = x0 + pad_x
        inner_x1 = x1 - pad_x

        # Panel Header (height ~36 px)
        self._draw_sharp_text(img, (inner_x0, y0 + 8), panel.title, f_title, BLACK, threshold=90)

        if panel.badge:
            bw, _ = self._text_size(panel.badge.text, f_badge)
            pill_w = min(bw + 16, 92)
            pill = (inner_x1 - pill_w, y0 + 7, inner_x1, y0 + 29)
            if panel.badge.color == "red":
                # 2px red outline + bold red text on white: razor-sharp on 120 DPI glass
                draw.rounded_rectangle(pill, radius=4, outline=RED, width=2)
                self._draw_centered_text(img, pill, panel.badge.text, f_badge, RED, threshold=88)
            else:
                draw.rounded_rectangle(pill, radius=4, fill=BLACK)
                self._draw_centered_text(img, pill, panel.badge.text, f_badge, WHITE, threshold=88)

        header_line_y = y0 + 36
        draw.line([inner_x0, header_line_y, inner_x1, header_line_y], fill=BLACK, width=2)

        # Empty state
        if not panel.items:
            empty_box = (inner_x0, header_line_y + 20, inner_x1, y1 - 20)
            self._draw_centered_text(img, empty_box, panel.empty_text, f_body, BLACK, threshold=90)
            return (0, False)

        # Body rendering with strict height budget & overflow detection
        cursor_y = header_line_y + 12
        bottom_limit = y1 - 8
        overflow_reserve = 22
        line_h = body_font_size + 5
        item_gap = 16

        rendered = 0
        total = len(panel.items)

        for idx, item in enumerate(panel.items):
            color = RED if item.color == "red" else BLACK
            has_icon = item.type != "kv"
            text_x = inner_x0 + (23 if has_icon else 0)

            tag_w = 0
            if item.tag:
                tw, _ = self._text_size(item.tag, f_tag)
                tag_w = tw + 12

            avail_w = (inner_x1 - text_x) - tag_w
            lines = self._wrap_text(item.text, f_body, max(40, avail_w), item.wrap)
            if not lines:
                continue

            item_h = len(lines) * line_h
            remaining_after = total - (idx + 1)
            needed_bottom = cursor_y + item_h + (overflow_reserve if remaining_after > 0 else 0)

            if needed_bottom > bottom_limit:
                break

            # Draw icon
            if has_icon:
                self._draw_item_icon(draw, item.type, inner_x0, cursor_y + 1, color)

            # Draw text lines
            for li, line in enumerate(lines):
                ly = cursor_y + li * line_h
                tbox = self._draw_sharp_text(img, (text_x, ly), line, f_body, color, threshold=90)
                if item.type == "done":
                    mid_y = (tbox[1] + tbox[3]) // 2
                    draw.line([tbox[0] - 1, mid_y, tbox[2] + 1, mid_y], fill=color, width=1)

            # Draw right-aligned tag on first line (same row -> no tiny subtitle row!)
            if item.tag:
                tw, _ = self._text_size(item.tag, f_tag)
                tx = inner_x1 - tw
                tag_color = RED if (item.type == "alert" or item.color == "red") else BLACK
                self._draw_sharp_text(img, (tx, cursor_y + 2), item.tag, f_tag, tag_color, threshold=88)

            rendered += 1
            cursor_y += item_h

            # Subtle divider between items (not after last rendered item)
            if idx + 1 < total and (cursor_y + item_gap + line_h) <= bottom_limit:
                div_y = cursor_y + item_gap // 2
                draw.line([inner_x0, div_y, inner_x1, div_y], fill=BLACK, width=1)
                cursor_y += item_gap
            else:
                cursor_y += item_gap // 2

        truncated = rendered < total
        if truncated:
            omitted = total - rendered
            more_txt = f"+{omitted} 项未显示"
            mw, _ = self._text_size(more_txt, f_more)
            self._draw_sharp_text(img, (inner_x1 - mw, y1 - 22), more_txt, f_more, RED, threshold=88)

        return (rendered, truncated)

    # ------------------------------------------------------------------
    # Raw Mode: Quantize caller-supplied 400x300 PNG to exact BWR palette
    # ------------------------------------------------------------------
    def _render_raw_png(self, png_b64: str) -> Image.Image:
        raw_bytes = base64.b64decode(png_b64)
        src = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
        if src.size != (PANEL_WIDTH, PANEL_HEIGHT):
            src = src.resize((PANEL_WIDTH, PANEL_HEIGHT), Image.Resampling.LANCZOS)

        out = Image.new("RGB", (PANEL_WIDTH, PANEL_HEIGHT), WHITE)
        spx = src.load()
        opx = out.load()
        for y in range(PANEL_HEIGHT):
            for x in range(PANEL_WIDTH):
                r, g, b = spx[x, y]
                if r > 140 and (r - max(g, b)) > 60:
                    opx[x, y] = RED
                elif (r + g + b) < 384:
                    opx[x, y] = BLACK
                else:
                    opx[x, y] = WHITE
        return out

    # ------------------------------------------------------------------
    # Main Entry Point
    # ------------------------------------------------------------------
    def render(
        self,
        req: DisplayRequest,
        device_telemetry: TelemetryData | None = None,
        default_room: str = "",
        *,
        fast_refresh: bool = False,
    ) -> RenderResult:
        if req.mode == "raw":
            assert req.raw_png_base64 is not None
            img = self._render_raw_png(req.raw_png_base64)
            rendered_items = 0
            total_items = 0
            truncated = False
        else:
            img = Image.new("RGB", (PANEL_WIDTH, PANEL_HEIGHT), WHITE)
            draw = ImageDraw.Draw(img)

            # Merge telemetry: caller override fields take priority over live 60s uplink
            telem = _merge_telemetry(device_telemetry, req.telemetry_override)
            room_name = req.room or default_room or "智能看板"

            self._draw_header(img, draw, room_name, req.time_text, telem.battery_pct)

            if req.mode == "full":
                rendered_items, truncated = self._draw_content_zone(
                    img, draw, (6, 40, 393, 292), req.panel, body_font_size=18
                )
            else:
                self._draw_telemetry_zone(img, draw, telem)
                rendered_items, truncated = self._draw_content_zone(
                    img, draw, (158, 40, 393, 292), req.panel, body_font_size=16
                )
            total_items = len(req.panel.items)

        bw, red, black_ratio, red_ratio = pack_ssd1683_planes(img)
        encoded = encode_frame_packet(bw, red, compress=True, fast_refresh=fast_refresh)

        return RenderResult(
            image=img,
            bw_plane=bw,
            red_plane=red,
            encoded=encoded,
            rendered_items=rendered_items,
            total_items=total_items,
            truncated=truncated,
            black_ratio=black_ratio,
            red_ratio=red_ratio,
        )


def _merge_telemetry(base: TelemetryData | None, override: TelemetryData | None) -> TelemetryData:
    if base is None and override is None:
        return TelemetryData()
    if base is None:
        return override or TelemetryData()
    if override is None:
        return base
    return TelemetryData(
        temperature_c=override.temperature_c if override.temperature_c is not None else base.temperature_c,
        humidity_pct=override.humidity_pct if override.humidity_pct is not None else base.humidity_pct,
        co2_ppm=override.co2_ppm if override.co2_ppm is not None else base.co2_ppm,
        battery_pct=override.battery_pct if override.battery_pct is not None else base.battery_pct,
        battery_mv=override.battery_mv if override.battery_mv is not None else base.battery_mv,
        rssi_dbm=override.rssi_dbm if override.rssi_dbm is not None else base.rssi_dbm,
        sensor_source=override.sensor_source or base.sensor_source,
    )


def pack_ssd1683_planes(img: Image.Image) -> tuple[bytes, bytes, float, float]:
    """
    Pack 400x300 RGB image into SSD1683 GDEY042Z98 dual-plane buffers:
      - BW plane  (cmd 0x24): 1 = White, 0 = Black  (MSB first)
      - RED plane (cmd 0x26): 1 = Red,   0 = Not Red (MSB first)
    """
    bw = bytearray([0xFF] * PLANE_BYTES)
    red = bytearray([0x00] * PLANE_BYTES)
    px = img.load()

    black_px = 0
    red_px = 0

    for y in range(PANEL_HEIGHT):
        row_off = y * (PANEL_WIDTH // 8)
        for x in range(PANEL_WIDTH):
            r, g, b = px[x, y]
            byte_idx = row_off + (x >> 3)
            bit_mask = 0x80 >> (x & 7)
            if r > 140 and g < 90 and b < 90:
                red[byte_idx] |= bit_mask
                red_px += 1
            elif (r + g + b) < 384:
                bw[byte_idx] &= ~bit_mask
                black_px += 1

    total_px = PANEL_WIDTH * PANEL_HEIGHT
    return bytes(bw), bytes(red), black_px / total_px, red_px / total_px


def export_c_header(bw: bytes, red: bytes, out_path: Path, banner: str = "gateway.renderer") -> None:
    """Export SSD1683 dual planes as firmware/main/demo_frame_bwr.h for direct USB flashing."""
    def fmt(name: str, data: bytes) -> str:
        lines = [f"static const uint8_t {name}[{len(data)}] = {{"]
        for i in range(0, len(data), 16):
            chunk = ", ".join(f"0x{b:02X}" for b in data[i : i + 16])
            lines.append(f"    {chunk},")
        lines.append("};")
        return "\n".join(lines)

    text = (
        f"/* Auto-generated by {banner} — DO NOT EDIT BY HAND */\n"
        "#pragma once\n\n"
        "#include <stdint.h>\n\n"
        f"#define DEMO_FRAME_WIDTH   {PANEL_WIDTH}\n"
        f"#define DEMO_FRAME_HEIGHT  {PANEL_HEIGHT}\n"
        f"#define DEMO_FRAME_BYTES   {PLANE_BYTES}\n\n"
        + fmt("demo_frame_bw", bw)
        + "\n\n"
        + fmt("demo_frame_red", red)
        + "\n"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text, encoding="utf-8")
