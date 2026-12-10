#!/usr/bin/env python3
"""
Server-side style 400x300 BWR (Black/White/Red) Home Assistant Dashboard Renderer.

Generates:
  1. firmware/main/demo_frame_bwr.h  -- Exact SSD1683 dual-plane C byte arrays:
       * demo_frame_bw[15000]  : Command 0x24 (1 = White, 0 = Black)
       * demo_frame_red[15000] : Command 0x26 (1 = Red,   0 = Not Red)
  2. previews/demo_screen_preview.png -- 2x crisp preview for visual inspection.

This exact BWR packing pipeline will later run on the FnOS NAS server to stream
30 KB pre-rendered frames to ESP32-C3 thin clients over BLE/Wi-Fi.
"""

from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

WIDTH = 400
HEIGHT = 300
PLANE_BYTES = (WIDTH // 8) * HEIGHT  # 15,000 bytes

# Exact 3-color palette used on canvas before packing
WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
RED = (210, 28, 28)

PROJECT_DIR = Path(__file__).resolve().parents[2]
HEADER_OUT = PROJECT_DIR / "firmware" / "main" / "demo_frame_bwr.h"
PREVIEW_OUT = PROJECT_DIR / "previews" / "demo_screen_preview.png"


def load_font(candidates: list[str], size: int) -> ImageFont.FreeTypeFont:
    for path in candidates:
        p = Path(path)
        if p.exists():
            return ImageFont.truetype(str(p), size)
    raise FileNotFoundError(f"None of font candidates found: {candidates}")


CJK_BOLD = [
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
]
CJK_REG = [
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
]
LATIN_BOLD = [
    "/System/Library/Fonts/SFNS.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
]
MONO_FONT = [
    "/System/Library/Fonts/SFNSMono.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
]


def draw_sharp_text(
    canvas: Image.Image,
    xy: tuple[int, int],
    text: str,
    font: ImageFont.FreeTypeFont,
    color: tuple[int, int, int],
    threshold: int = 92,
) -> tuple[int, int, int, int]:
    """Render 1-bit razor-sharp (non-antialiased) text onto RGB BWR canvas."""
    mask = Image.new("L", canvas.size, 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.text(xy, text, font=font, fill=255)
    bbox = mdraw.textbbox(xy, text, font=font)
    # Threshold to hard 1-bit mask so e-ink strokes stay solid and crisp
    hard = mask.point(lambda p: 255 if p >= threshold else 0, mode="1")
    canvas.paste(color, (0, 0), hard)
    return bbox


def draw_centered_text(
    canvas: Image.Image,
    box: tuple[int, int, int, int],
    text: str,
    font: ImageFont.FreeTypeFont,
    color: tuple[int, int, int],
    threshold: int = 92,
) -> None:
    tmp = ImageDraw.Draw(Image.new("L", (1, 1)))
    l, t, r, b = tmp.textbbox((0, 0), text, font=font)
    tw, th = r - l, b - t
    x = box[0] + (box[2] - box[0] - tw) // 2 - l
    y = box[1] + (box[3] - box[1] - th) // 2 - t
    draw_sharp_text(canvas, (x, y), text, font, color, threshold=threshold)


def render_dashboard() -> Image.Image:
    img = Image.new("RGB", (WIDTH, HEIGHT), WHITE)
    draw = ImageDraw.Draw(img)

    f_hdr = load_font(CJK_BOLD, 16)
    f_badge = load_font(CJK_BOLD, 12)
    f_label = load_font(CJK_BOLD, 13)
    f_big_num = load_font(LATIN_BOLD, 42)
    f_unit = load_font(LATIN_BOLD, 20)
    f_med_num = load_font(LATIN_BOLD, 26)
    f_todo_title = load_font(CJK_BOLD, 16)
    f_todo = load_font(CJK_BOLD, 14)
    f_todo_sub = load_font(CJK_BOLD, 12)
    f_date = load_font(CJK_BOLD, 13)
    f_mono = load_font(MONO_FONT, 12)

    # ------------------------------------------------------------------
    # 1. Top Header Bar (y = 0..35)
    # ------------------------------------------------------------------
    draw.rectangle([0, 0, WIDTH - 1, 35], fill=BLACK)
    draw.rectangle([0, 0, 5, 35], fill=RED)
    draw_sharp_text(img, (14, 9), "客厅看板 · Home Assistant", f_hdr, WHITE, threshold=95)

    # Right header status pill (RED background, WHITE crisp text)
    pill_hdr = (272, 7, 344, 28)
    draw.rounded_rectangle(pill_hdr, radius=4, fill=RED)
    draw_centered_text(img, pill_hdr, "BWR 验收", f_badge, WHITE, threshold=90)

    # Crisp battery icon (right edge)
    draw.rectangle([354, 11, 386, 25], outline=WHITE, width=2)
    draw.rectangle([387, 15, 390, 21], fill=WHITE)
    draw.rectangle([358, 15, 378, 21], fill=WHITE)

    # ------------------------------------------------------------------
    # 2. Left Column: Environmental Cards (x = 10..176)
    # ------------------------------------------------------------------
    # Card 1: Temperature & Humidity (y = 44..148)
    draw.rounded_rectangle([10, 44, 176, 148], radius=6, outline=BLACK, width=2)
    draw.ellipse([20, 54, 28, 62], fill=RED)
    draw_sharp_text(img, (33, 51), "室内温湿度", f_label, BLACK, threshold=92)

    # Large temperature reading + tight °C unit
    tbox = draw_sharp_text(img, (20, 68), "24.6", f_big_num, BLACK, threshold=100)
    draw_sharp_text(img, (tbox[2] + 5, 74), "°C", f_unit, RED, threshold=95)

    # Divider inside card 1
    draw.line([20, 119, 166, 119], fill=BLACK, width=1)
    draw_sharp_text(img, (20, 126), "湿度 54%", f_label, BLACK, threshold=92)
    pill_hum = (106, 123, 166, 142)
    draw.rounded_rectangle(pill_hum, radius=3, fill=BLACK)
    draw_centered_text(img, pill_hum, "体感舒适", f_badge, WHITE, threshold=90)

    # Card 2: CO2 Air Quality (y = 156..218)
    draw.rounded_rectangle([10, 156, 176, 218], radius=6, outline=BLACK, width=2)
    draw_sharp_text(img, (20, 163), "CO2 空气质量", f_label, BLACK, threshold=92)
    cbox = draw_sharp_text(img, (20, 183), "680", f_med_num, BLACK, threshold=100)
    draw_sharp_text(img, (cbox[2] + 4, 195), "ppm", f_mono, BLACK, threshold=90)
    pill_co2 = (112, 185, 166, 208)
    draw.rounded_rectangle(pill_co2, radius=4, outline=RED, width=2)
    draw_centered_text(img, pill_co2, "优·清新", f_badge, RED, threshold=90)

    # Card 3: Date & Refresh Info (y = 226..264)
    draw.rounded_rectangle([10, 226, 176, 264], radius=6, outline=BLACK, width=2)
    draw_sharp_text(img, (20, 231), "12月10日  星期四", f_date, BLACK, threshold=92)
    draw_sharp_text(img, (20, 248), "SYNC 22:30 · 60s BLE", f_mono, RED, threshold=88)

    # ------------------------------------------------------------------
    # 3. Right Column: Family Todo List (x = 186..390, y = 44..264)
    # ------------------------------------------------------------------
    draw.rounded_rectangle([186, 44, 390, 264], radius=6, outline=BLACK, width=2)

    # Todo Header
    draw_sharp_text(img, (198, 51), "今日待办", f_todo_title, BLACK, threshold=92)
    pill_todo = (308, 49, 380, 69)
    draw.rounded_rectangle(pill_todo, radius=4, fill=RED)
    draw_centered_text(img, pill_todo, "3 项待办", f_badge, WHITE, threshold=90)
    draw.line([196, 75, 380, 75], fill=BLACK, width=2)

    # Todo 1: Urgent (RED accent + geometric exclamation icon)
    y1 = 85
    draw.rounded_rectangle([198, y1 + 1, 214, y1 + 17], radius=3, fill=RED)
    draw.rectangle([205, y1 + 4, 207, y1 + 11], fill=WHITE)
    draw.rectangle([205, y1 + 13, 207, y1 + 15], fill=WHITE)
    draw_sharp_text(img, (222, y1), "丢垃圾（厨余/回收）", f_todo, RED, threshold=92)
    draw_sharp_text(img, (222, y1 + 19), "今日 21:00 前 · 优先级高", f_todo_sub, RED, threshold=88)
    draw.line([198, y1 + 38, 378, y1 + 38], fill=BLACK, width=1)

    # Todo 2: Normal
    y2 = 130
    draw.rounded_rectangle([198, y2 + 1, 214, y2 + 17], radius=3, outline=BLACK, width=2)
    draw_sharp_text(img, (222, y2), "洗衣服并阳台晾晒", f_todo, BLACK, threshold=92)
    draw_sharp_text(img, (222, y2 + 19), "客厅阳台 · 洗衣已完成", f_todo_sub, BLACK, threshold=88)
    draw.line([198, y2 + 38, 378, y2 + 38], fill=BLACK, width=1)

    # Todo 3: Normal
    y3 = 175
    draw.rounded_rectangle([198, y3 + 1, 214, y3 + 17], radius=3, outline=BLACK, width=2)
    draw_sharp_text(img, (222, y3), "取楼下快递柜包裹", f_todo, BLACK, threshold=92)
    draw_sharp_text(img, (222, y3 + 19), "丰巢东门 · 取件码 4821", f_todo_sub, BLACK, threshold=88)
    draw.line([198, y3 + 38, 378, y3 + 38], fill=BLACK, width=1)

    # Todo 4: Completed (checked + exact-width strikethrough)
    y4 = 220
    draw.rounded_rectangle([198, y4 + 1, 214, y4 + 17], radius=3, fill=BLACK)
    draw.line([(201, y4 + 9), (205, y4 + 13), (211, y4 + 5)], fill=WHITE, width=2)
    done_box = draw_sharp_text(img, (222, y4), "给客厅绿植浇水", f_todo, BLACK, threshold=92)
    mid_y = (done_box[1] + done_box[3]) // 2
    draw.line([done_box[0] - 1, mid_y, done_box[2] + 1, mid_y], fill=BLACK, width=1)
    draw_sharp_text(img, (222, y4 + 19), "已完成 · 09:15", f_todo_sub, BLACK, threshold=88)

    # ------------------------------------------------------------------
    # 4. Bottom Live Telemetry Bar (y = 272..299)
    #    Left badge pre-drawn; right area (x = 48..395) stamped at runtime
    #    by ESP32-C3 C firmware with live SSD1683 die temp & SPI verify status.
    # ------------------------------------------------------------------
    draw.line([0, 272, WIDTH - 1, 272], fill=BLACK, width=2)
    pill_hw = (8, 277, 42, 294)
    draw.rounded_rectangle(pill_hw, radius=3, fill=RED)
    draw_centered_text(img, pill_hw, "HW", f_badge, WHITE, threshold=90)

    return img


def pack_ssd1683_planes(img: Image.Image) -> tuple[bytearray, bytearray]:
    """
    Pack 400x300 RGB image into SSD1683 GDEY042Z98 dual-plane buffers:
      - BW plane  (cmd 0x24): 1 = White, 0 = Black  (MSB first)
      - RED plane (cmd 0x26): 1 = Red,   0 = Not Red (MSB first)
    """
    bw = bytearray([0xFF] * PLANE_BYTES)
    red = bytearray([0x00] * PLANE_BYTES)
    px = img.load()

    for y in range(HEIGHT):
        row_off = y * (WIDTH // 8)
        for x in range(WIDTH):
            r, g, b = px[x, y]
            byte_idx = row_off + (x >> 3)
            bit_mask = 0x80 >> (x & 7)
            if r > 140 and g < 90 and b < 90:
                # RED pixel: set bit in RED plane, leave BW bit = 1 (white)
                red[byte_idx] |= bit_mask
            elif (r + g + b) < 384:
                # BLACK pixel: clear bit in BW plane
                bw[byte_idx] &= ~bit_mask
            # else WHITE: BW=1, RED=0 (default)

    return bw, red


def write_c_header(bw: bytearray, red: bytearray, out_path: Path) -> None:
    def format_array(name: str, data: bytearray) -> str:
        lines = [f"static const uint8_t {name}[{len(data)}] = {{"]
        for i in range(0, len(data), 16):
            chunk = ", ".join(f"0x{b:02X}" for b in data[i : i + 16])
            lines.append(f"    {chunk},")
        lines.append("};")
        return "\n".join(lines)

    content = (
        "/* Auto-generated by firmware/tools/gen_demo_frame.py — DO NOT EDIT BY HAND */\n"
        "#pragma once\n\n"
        "#include <stdint.h>\n\n"
        f"#define DEMO_FRAME_WIDTH   {WIDTH}\n"
        f"#define DEMO_FRAME_HEIGHT  {HEIGHT}\n"
        f"#define DEMO_FRAME_BYTES   {PLANE_BYTES}\n\n"
        + format_array("demo_frame_bw", bw)
        + "\n\n"
        + format_array("demo_frame_red", red)
        + "\n"
    )
    out_path.write_text(content, encoding="utf-8")


def main() -> None:
    img = render_dashboard()
    bw, red = pack_ssd1683_planes(img)
    HEADER_OUT.parent.mkdir(parents=True, exist_ok=True)
    PREVIEW_OUT.parent.mkdir(parents=True, exist_ok=True)
    write_c_header(bw, red, HEADER_OUT)

    # Save crisp 2x preview image (with simulated runtime footer text for preview only)
    preview = img.copy()
    pdraw = ImageDraw.Draw(preview)
    f_mono = load_font(MONO_FONT, 11)
    draw_sharp_text(
        preview,
        (50, 280),
        "SSD1683 OK | DIE:25.4C | RAM:OK | BUSY:14.2s",
        f_mono,
        BLACK,
    )
    preview.resize((WIDTH * 2, HEIGHT * 2), Image.Resampling.NEAREST).save(PREVIEW_OUT)

    black_px = sum(bin(~b & 0xFF).count("1") for b in bw)
    red_px = sum(bin(b).count("1") for b in red)
    total_px = WIDTH * HEIGHT
    print(
        f"Generated {HEADER_OUT} ({len(bw)}+{len(red)} bytes)\n"
        f"Preview:  {PREVIEW_OUT}\n"
        f"Coverage: Black={black_px*100/total_px:.1f}%, Red={red_px*100/total_px:.1f}%, "
        f"White={(total_px-black_px-red_px)*100/total_px:.1f}%"
    )


if __name__ == "__main__":
    main()
