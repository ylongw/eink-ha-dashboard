#!/usr/bin/env python3
"""
Generate self-contained KiCad symbol library (carrier_parts.kicad_sym) and
footprint library (carrier_parts.pretty/*.kicad_mod) for the 86 x 64 mm
zero-fly-wire passive carrier PCB (v0.1 draft).

All module pad coordinates are documented explicitly:
  - ESP32C3_SuperMini : verified standard 18.0 x 22.52 mm, 2x8 @ 2.54 mm, 15.24 mm row spacing
  - EPD_H_L20_AB      : 20.0 x 20.0 mm draft (8P @ 2.54 mm top edge; VERIFY pin order & pitch with seller drawing)
  - CHG_4V2_1S        : 16.0 x 14.0 mm draft (MKD16110; VERIFY B+/B-/OUT+/OUT- hole centers with caliper)
  - SCD41_Module      : 13.5 x 10.5 mm draft (4P @ 2.54 mm: GND/VDD/SCL/SDA; VERIFY body size with caliper)
  - SW_SS12D00        : standard right-angle 3P @ 2.54 mm slide switch
  - Optional hand-solder passives: SMA Schottky D1, 2-pad SolderJumper JP1, 1206 R1/R2/C1, BAT_Pads J1
"""

from __future__ import annotations

from pathlib import Path

PCB_DIR = Path(__file__).resolve().parents[1]
SYM_OUT = PCB_DIR / "carrier_parts.kicad_sym"
FP_DIR = PCB_DIR / "carrier_parts.pretty"


def _sym_prop(name: str, val: str, x: float, y: float, hide: bool = False) -> str:
    h = " (hide yes)" if hide else ""
    return (
        f'    (property "{name}" "{val}" (at {x:.2f} {y:.2f} 0)\n'
        f'      (effects (font (size 1.27 1.27)){h})\n'
        f"    )"
    )


def _sym_pin(num: str, name: str, x: float, y: float, angle: int, etype: str = "passive", length: float = 2.54) -> str:
    return (
        f'      (pin {etype} line (at {x:.2f} {y:.2f} {angle}) (length {length:.2f})\n'
        f'        (name "{name}" (effects (font (size 1.27 1.27))))\n'
        f'        (number "{num}" (effects (font (size 1.27 1.27))))\n'
        f"      )"
    )


def _box_symbol(
    sym_name: str,
    ref_prefix: str,
    default_val: str,
    fp: str,
    left_pins: list[tuple[str, str]],
    right_pins: list[tuple[str, str]],
    half_w: float = 10.16,
    pitch: float = 2.54,
) -> str:
    n_rows = max(len(left_pins), len(right_pins), 1)
    top_y = ((n_rows - 1) / 2.0) * pitch
    box_h = top_y + pitch
    lines = [
        f'  (symbol "{sym_name}" (in_bom yes) (on_board yes)',
        _sym_prop("Reference", ref_prefix, -half_w, box_h + 1.5),
        _sym_prop("Value", default_val, half_w, box_h + 1.5),
        _sym_prop("Footprint", fp, 0, -box_h - 2.0, hide=True),
        _sym_prop("Datasheet", "~", 0, -box_h - 4.0, hide=True),
        f'    (symbol "{sym_name}_0_1"',
        f"      (rectangle (start {-half_w:.2f} {box_h:.2f}) (end {half_w:.2f} {-box_h:.2f})"
        f" (stroke (width 0.254) (type default)) (fill (type background)))",
        "    )",
        f'    (symbol "{sym_name}_1_1"',
    ]
    for i, (num, pname) in enumerate(left_pins):
        py = top_y - i * pitch
        lines.append(_sym_pin(num, pname, -half_w - 2.54, py, 0))
    for i, (num, pname) in enumerate(right_pins):
        py = top_y - i * pitch
        lines.append(_sym_pin(num, pname, half_w + 2.54, py, 180))
    lines.append("    )")
    lines.append("  )")
    return "\n".join(lines)


def build_symbol_library() -> str:
    symbols: list[str] = []

    # 1. ESP32-C3 SuperMini (16 pins)
    # Left side in schematic = GPIOs + I2C + SPI, Right side = Power + ADC + control
    symbols.append(
        _box_symbol(
            "ESP32C3_SuperMini",
            "U",
            "ESP32-C3_SuperMini",
            "carrier:ESP32C3_SuperMini",
            left_pins=[
                ("1", "IO5"),
                ("2", "IO6_MOSI"),
                ("3", "IO7_CS"),
                ("4", "IO8"),
                ("5", "IO9_BOOT"),
                ("6", "IO10_DC"),
                ("7", "IO20_SDA"),
                ("8", "IO21_SCL"),
            ],
            right_pins=[
                ("9", "5V_IN"),
                ("10", "GND"),
                ("11", "3V3_OUT"),
                ("12", "IO4_SCK"),
                ("13", "IO3_RST"),
                ("14", "IO2"),
                ("15", "IO1_BUSY"),
                ("16", "IO0_ADC"),
            ],
            half_w=12.7,
        )
    )

    # 2. H-L20-AB 24-Pin E-Ink Driver Module (8 castellated pads)
    symbols.append(
        _box_symbol(
            "EPD_H_L20_AB",
            "U",
            "H-L20-AB_24P_EPD",
            "carrier:EPD_H_L20_AB",
            left_pins=[
                ("1", "BUSY"),
                ("2", "RST"),
                ("3", "DC"),
                ("4", "CS"),
                ("5", "SCK"),
                ("6", "SDA"),
                ("7", "GND"),
                ("8", "3V3"),
            ],
            right_pins=[],
            half_w=10.16,
        )
    )

    # 3. 4.2V 1S Mini Type-C Charger (MKD16110)
    symbols.append(
        _box_symbol(
            "CHG_4V2_1S",
            "U",
            "4.2V_1S_Charger",
            "carrier:CHG_4V2_1S",
            left_pins=[
                ("1", "B+"),
                ("2", "B-"),
            ],
            right_pins=[
                ("3", "OUT+"),
                ("4", "OUT-"),
            ],
            half_w=8.89,
        )
    )

    # 4. Sensirion SCD41 Blue I2C Module (GND, VDD, SCL, SDA)
    symbols.append(
        _box_symbol(
            "SCD41_Module",
            "U",
            "SCD41_CO2_TH",
            "carrier:SCD41_Module",
            left_pins=[],
            right_pins=[
                ("1", "GND"),
                ("2", "VDD"),
                ("3", "SCL"),
                ("4", "SDA"),
            ],
            half_w=8.89,
        )
    )

    # 5. SS12D00 SPDT Slide Switch
    symbols.append(
        _box_symbol(
            "SW_SS12D00",
            "SW",
            "SS12D00",
            "carrier:SW_SS12D00",
            left_pins=[("2", "COM")],
            right_pins=[("1", "OFF"), ("3", "ON")],
            half_w=6.35,
        )
    )

    # 6. Optional Schottky Diode (1N5819 / SS14)
    symbols.append(
        _box_symbol(
            "D_Schottky",
            "D",
            "SS14_OPT",
            "carrier:D_SMA_HandSolder",
            left_pins=[("1", "A")],
            right_pins=[("2", "K")],
            half_w=5.08,
        )
    )

    # 7. Solder Jumper Bypass (parallel to D1)
    symbols.append(
        _box_symbol(
            "JP_Bypass",
            "JP",
            "BYPASS_D1",
            "carrier:SolderJumper_2P",
            left_pins=[("1", "1")],
            right_pins=[("2", "2")],
            half_w=5.08,
        )
    )

    # 8. Optional 1206 Resistor
    symbols.append(
        _box_symbol(
            "R_1206",
            "R",
            "200k_DNP",
            "carrier:R_1206_HandSolder",
            left_pins=[("1", "1")],
            right_pins=[("2", "2")],
            half_w=5.08,
        )
    )

    # 9. Optional 1206 Capacitor
    symbols.append(
        _box_symbol(
            "C_1206",
            "C",
            "0.1uF_DNP",
            "carrier:C_1206_HandSolder",
            left_pins=[("1", "1")],
            right_pins=[("2", "2")],
            half_w=5.08,
        )
    )

    # 10. Battery 305060 Solder Pads
    symbols.append(
        _box_symbol(
            "BAT_Pads",
            "J",
            "BAT_305060",
            "carrier:BAT_SolderPads_2P",
            left_pins=[],
            right_pins=[("1", "B+"), ("2", "B-")],
            half_w=6.35,
        )
    )

    # 11. Mechanical Mounting Hole (0 pins)
    symbols.append(
        """  (symbol "MountingHole_M2" (in_bom no) (on_board yes)
    (property "Reference" "H" (at 0 3.0 0) (effects (font (size 1.27 1.27))))
    (property "Value" "M2_2.4mm" (at 0 -3.0 0) (effects (font (size 1.27 1.27))))
    (property "Footprint" "carrier:MountingHole_2.4mm_M2" (at 0 -5.0 0) (effects (font (size 1.27 1.27)) (hide yes)))
    (property "Datasheet" "~" (at 0 -7.0 0) (effects (font (size 1.27 1.27)) (hide yes)))
    (symbol "MountingHole_M2_0_1"
      (circle (center 0 0) (radius 1.27) (stroke (width 0.254) (type default)) (fill (type none)))
    )
  )"""
    )

    return (
        '(kicad_symbol_lib\n'
        '  (version 20241209)\n'
        '  (generator "carrier_make_libs")\n'
        '  (generator_version "1.0")\n'
        + "\n".join(symbols)
        + "\n)\n"
    )


def _fp_header(name: str, ref_y: float, val_text: str, val_y: float, descr: str) -> str:
    return (
        f'(footprint "{name}"\n'
        f'  (version 20241229)\n'
        f'  (generator "carrier_make_libs")\n'
        f'  (layer "F.Cu")\n'
        f'  (descr "{descr}")\n'
        f'  (property "Reference" "REF**" (at 0 {ref_y:.2f} 0) (layer "F.SilkS")\n'
        f'    (effects (font (size 1.0 1.0) (thickness 0.15)))\n'
        f'  )\n'
        f'  (property "Value" "{val_text}" (at 0 {val_y:.2f} 0) (layer "F.Fab")\n'
        f'    (effects (font (size 1.0 1.0) (thickness 0.15)))\n'
        f'  )\n'
    )


def _fp_rect(x0: float, y0: float, x1: float, y1: float, layer: str, width: float = 0.12) -> str:
    return f'  (fp_rect (start {x0:.2f} {y0:.2f}) (end {x1:.2f} {y1:.2f}) (stroke (width {width:.2f}) (type solid)) (fill none) (layer "{layer}"))\n'


def _fp_text(text: str, x: float, y: float, layer: str = "F.Fab", size: float = 0.9) -> str:
    return (
        f'  (fp_text user "{text}" (at {x:.2f} {y:.2f} 0) (layer "{layer}")\n'
        f'    (effects (font (size {size:.2f} {size:.2f}) (thickness 0.15)))\n'
        f'  )\n'
    )


def _pad_tht(num: str, x: float, y: float, sx: float = 1.7, sy: float = 1.7, drill: float = 1.0, shape: str = "oval") -> str:
    return (
        f'  (pad "{num}" thru_hole {shape} (at {x:.2f} {y:.2f}) (size {sx:.2f} {sy:.2f}) '
        f'(drill {drill:.2f}) (layers "*.Cu" "*.Mask"))\n'
    )


def _pad_smd(num: str, x: float, y: float, sx: float, sy: float) -> str:
    return (
        f'  (pad "{num}" smd roundrect (at {x:.2f} {y:.2f}) (size {sx:.2f} {sy:.2f}) '
        f'(layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.15))\n'
    )


def write_footprints() -> None:
    FP_DIR.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # 1. ESP32-C3 SuperMini (HORIZONTAL: USB-C on +X right edge, RF antenna on -X left edge!)
    #    Body: 22.52 x 18.0 mm (-11.26..+11.26 in X, -9.0..+9.0 in Y)
    #    Looking from TOP with USB-C on RIGHT (+X):
    #      Top row (Y = -7.62), RIGHT -> LEFT (USB end -> Antenna end):
    #        Pin 1(IO5), 2(IO6), 3(IO7), 4(IO8), 5(IO9), 6(IO10), 7(IO20), 8(IO21)
    #      Bottom row (Y = +7.62), RIGHT -> LEFT (USB end -> Antenna end):
    #        Pin 9(5V), 10(GND), 11(3V3), 12(IO4), 13(IO3), 14(IO2), 15(IO1), 16(IO0)
    #    Pads are elongated castellated-friendly THT/SMD hybrid (1.7 x 2.4 mm, 0.9 mm drill)
    # ------------------------------------------------------------------
    xs = [8.89 - i * 2.54 for i in range(8)]  # +8.89 down to -8.89 (7*2.54 = 17.78 mm)
    body = _fp_header(
        "ESP32C3_SuperMini", -10.6, "ESP32-C3_SuperMini", 10.6,
        "ESP32-C3 SuperMini 22.52x18.0mm horizontal (USB-C right +X, antenna left -X)"
    )
    body += _fp_rect(-11.26, -9.0, 11.26, 9.0, "F.Fab", 0.12)
    body += _fp_rect(-11.5, -9.2, 11.5, 9.2, "F.SilkS", 0.15)
    body += _fp_rect(-11.8, -9.6, 11.8, 9.6, "F.CrtYd", 0.05)
    # USB-C port indicator on +X right edge & RF antenna box on -X left edge
    body += _fp_rect(6.5, -4.5, 12.6, 4.5, "F.Fab", 0.12)
    body += _fp_text("USB-C", 8.8, 0.0, "F.Fab", 0.9)
    body += _fp_rect(-11.0, -5.5, -6.5, 5.5, "F.Fab", 0.12)
    body += _fp_text("ANTENNA", -8.8, 0.0, "F.Fab", 0.8)
    body += _fp_text("NO COPPER", -8.8, 1.8, "F.Fab", 0.7)
    for i, x in enumerate(xs):
        shape = "rect" if i == 0 else "oval"
        body += _pad_tht(str(i + 1), x, -7.62, sx=1.6, sy=2.3, drill=0.9, shape=shape)
    for i, x in enumerate(xs):
        shape = "rect" if i == 0 else "oval"
        body += _pad_tht(str(i + 9), x, 7.62, sx=1.6, sy=2.3, drill=0.9, shape=shape)
    body += ")\n"
    (FP_DIR / "ESP32C3_SuperMini.kicad_mod").write_text(body, encoding="utf-8")

    # ------------------------------------------------------------------
    # 2. H-L20-AB 24-Pin E-Ink Driver Module (20.0 x 20.0 mm)
    #    8 castellated pads @ 2.54 mm along TOP edge (Y = -8.8), FPC ZIF along BOTTOM edge (+Y)
    #    DRAFT: verify exact pin order & pad offset with seller drawing!
    # ------------------------------------------------------------------
    body = _fp_header(
        "EPD_H_L20_AB", -11.6, "H-L20-AB", 11.6,
        "20x20mm 24-Pin EPD Driver Board H-L20-AB (DRAFT: verify pinout with seller)"
    )
    body += _fp_rect(-10.0, -10.0, 10.0, 10.0, "F.Fab", 0.12)
    body += _fp_rect(-10.2, -10.2, 10.2, 10.2, "F.SilkS", 0.15)
    body += _fp_rect(-10.6, -10.6, 10.6, 10.6, "F.CrtYd", 0.05)
    body += _fp_rect(-7.5, 6.0, 7.5, 9.6, "F.Fab", 0.12)
    body += _fp_text("24P FPC DOWN", 0.0, 7.8, "F.Fab", 0.85)
    body += _fp_text("VERIFY PINOUT", 0.0, 0.0, "F.Fab", 0.85)
    epd_xs = [-8.89 + i * 2.54 for i in range(8)]
    for i, x in enumerate(epd_xs):
        shape = "rect" if i == 0 else "oval"
        body += _pad_tht(str(i + 1), x, -8.8, sx=1.6, sy=2.3, drill=0.9, shape=shape)
    body += ")\n"
    (FP_DIR / "EPD_H_L20_AB.kicad_mod").write_text(body, encoding="utf-8")

    # ------------------------------------------------------------------
    # 3. 4.2V 1S Mini Type-C Charger (MKD16110, 16.0 x 14.0 mm, USB-C on +X right edge)
    #    DRAFT: verify B+/B-/OUT+/OUT- hole pitch with caliper!
    # ------------------------------------------------------------------
    body = _fp_header(
        "CHG_4V2_1S", -8.6, "4.2V_1S_CHG", 8.6,
        "16x14mm 1S 4.2V Type-C Charger/Protector (DRAFT: verify pad centers with caliper)"
    )
    body += _fp_rect(-8.0, -7.0, 8.0, 7.0, "F.Fab", 0.12)
    body += _fp_rect(-8.2, -7.2, 8.2, 7.2, "F.SilkS", 0.15)
    body += _fp_rect(-8.6, -7.6, 8.6, 7.6, "F.CrtYd", 0.05)
    body += _fp_rect(2.5, -4.5, 9.2, 4.5, "F.Fab", 0.12)
    body += _fp_text("USB-C", 5.2, 0.0, "F.Fab", 0.85)
    body += _fp_text("VERIFY PADS", -1.5, 0.0, "F.Fab", 0.75)
    # 4 corner-ish wire-through flat-solder pads on left side (-6.2)
    body += _pad_tht("1", -6.2, -5.08, sx=2.0, sy=2.0, drill=1.1, shape="rect")    # B+
    body += _pad_tht("2", -6.2, -1.78, sx=2.0, sy=2.0, drill=1.1, shape="circle")  # B-
    body += _pad_tht("3", -6.2, 1.78, sx=2.0, sy=2.0, drill=1.1, shape="circle")   # OUT+
    body += _pad_tht("4", -6.2, 5.08, sx=2.0, sy=2.0, drill=1.1, shape="circle")   # OUT-
    body += ")\n"
    (FP_DIR / "CHG_4V2_1S.kicad_mod").write_text(body, encoding="utf-8")

    # ------------------------------------------------------------------
    # 4. Sensirion SCD41 Blue Module (13.5 x 10.5 mm, 4P @ 2.54 mm: GND/VDD/SCL/SDA)
    # ------------------------------------------------------------------
    body = _fp_header(
        "SCD41_Module", -7.0, "SCD41_CO2", 7.0,
        "SCD41 Blue I2C Module 13.5x10.5mm, 4P 2.54mm (1:GND 2:VDD 3:SCL 4:SDA)"
    )
    body += _fp_rect(-6.75, -5.25, 6.75, 5.25, "F.Fab", 0.12)
    body += _fp_rect(-7.0, -5.5, 7.0, 5.5, "F.SilkS", 0.15)
    body += _fp_rect(-7.4, -5.9, 7.4, 5.9, "F.CrtYd", 0.05)
    body += _fp_text("SCD41", 1.5, 0.0, "F.Fab", 0.9)
    for i, y in enumerate((-3.81, -1.27, 1.27, 3.81)):
        body += _pad_tht(str(i + 1), -5.0, y, sx=1.7, sy=1.7, drill=1.0, shape="rect" if i == 0 else "circle")
    body += ")\n"
    (FP_DIR / "SCD41_Module.kicad_mod").write_text(body, encoding="utf-8")

    # ------------------------------------------------------------------
    # 5. SS12D00 Right-Angle Slide Switch (3P @ 2.54 mm, actuator facing +X right edge)
    # ------------------------------------------------------------------
    body = _fp_header(
        "SW_SS12D00", -6.2, "SS12D00", 6.2,
        "SS12D00 SPDT Right-Angle Slide Switch (2.54 mm pitch)"
    )
    body += _fp_rect(-2.5, -4.5, 2.5, 4.5, "F.Fab", 0.12)
    body += _fp_rect(-2.7, -4.7, 2.7, 4.7, "F.SilkS", 0.15)
    body += _fp_rect(-3.1, -5.1, 3.1, 5.1, "F.CrtYd", 0.05)
    body += _pad_tht("1", 0.0, -2.54, sx=1.6, sy=1.6, drill=0.9, shape="rect")
    body += _pad_tht("2", 0.0, 0.0, sx=1.6, sy=1.6, drill=0.9, shape="circle")
    body += _pad_tht("3", 0.0, 2.54, sx=1.6, sy=1.6, drill=0.9, shape="circle")
    body += ")\n"
    (FP_DIR / "SW_SS12D00.kicad_mod").write_text(body, encoding="utf-8")

    # ------------------------------------------------------------------
    # 6. Hand-Solder SMA Schottky Diode (SS14 / 1N5819W)
    # ------------------------------------------------------------------
    body = _fp_header("D_SMA_HandSolder", -2.5, "SS14_OPT", 2.5, "SMA Schottky diode hand-solder pads")
    body += _fp_rect(-2.3, -1.4, 2.3, 1.4, "F.Fab", 0.12)
    body += _fp_rect(-3.6, -1.8, 3.6, 1.8, "F.CrtYd", 0.05)
    body += '  (fp_line (start 3.45 -1.4) (end 3.45 1.4) (stroke (width 0.25) (type solid)) (layer "F.SilkS"))\n'
    body += _pad_smd("1", -2.1, 0.0, 2.0, 1.8)
    body += _pad_smd("2", 2.1, 0.0, 2.0, 1.8)
    body += ")\n"
    (FP_DIR / "D_SMA_HandSolder.kicad_mod").write_text(body, encoding="utf-8")

    # ------------------------------------------------------------------
    # 7. Solder Jumper Bypass (parallel to D1)
    # ------------------------------------------------------------------
    body = _fp_header("SolderJumper_2P", -1.9, "BYPASS_D1", 1.9, "2-pad solder jumper to bypass D1 if unpopulated")
    body += _fp_rect(-2.2, -1.2, 2.2, 1.2, "F.SilkS", 0.12)
    body += _fp_rect(-2.5, -1.5, 2.5, 1.5, "F.CrtYd", 0.05)
    body += _pad_smd("1", -0.85, 0.0, 1.4, 1.6)
    body += _pad_smd("2", 0.85, 0.0, 1.4, 1.6)
    body += ")\n"
    (FP_DIR / "SolderJumper_2P.kicad_mod").write_text(body, encoding="utf-8")

    # ------------------------------------------------------------------
    # 8 & 9. Hand-Solder 1206 Resistor & Capacitor (Optional/DNP)
    # ------------------------------------------------------------------
    for fp_name, val in (("R_1206_HandSolder", "200k_DNP"), ("C_1206_HandSolder", "0.1uF_DNP")):
        body = _fp_header(fp_name, -2.0, val, 2.0, f"{fp_name} easy hand-solder footprint")
        body += _fp_rect(-1.6, -0.8, 1.6, 0.8, "F.Fab", 0.12)
        body += _fp_rect(-2.8, -1.3, 2.8, 1.3, "F.CrtYd", 0.05)
        body += _pad_smd("1", -1.65, 0.0, 1.6, 1.8)
        body += _pad_smd("2", 1.65, 0.0, 1.6, 1.8)
        body += ")\n"
        (FP_DIR / f"{fp_name}.kicad_mod").write_text(body, encoding="utf-8")

    # ------------------------------------------------------------------
    # 10. Battery 305060 Large Hand-Solder Pads (B+, B-)
    # ------------------------------------------------------------------
    body = _fp_header("BAT_SolderPads_2P", -4.4, "BAT_305060", 4.4, "Large solder pads for 305060 LiPo red/black leads")
    body += _fp_rect(-2.2, -3.6, 2.2, 3.6, "F.SilkS", 0.15)
    body += _fp_rect(-2.6, -4.0, 2.6, 4.0, "F.CrtYd", 0.05)
    body += _fp_text("B+", -3.4, -1.9, "F.SilkS", 0.9)
    body += _fp_text("B-", -3.4, 1.9, "F.SilkS", 0.9)
    body += _pad_tht("1", 0.0, -1.9, sx=2.8, sy=2.4, drill=1.3, shape="rect")
    body += _pad_tht("2", 0.0, 1.9, sx=2.8, sy=2.4, drill=1.3, shape="oval")
    body += ")\n"
    (FP_DIR / "BAT_SolderPads_2P.kicad_mod").write_text(body, encoding="utf-8")

    # ------------------------------------------------------------------
    # 11. M2 Mounting Hole (2.4 mm NPTH)
    # ------------------------------------------------------------------
    body = _fp_header("MountingHole_2.4mm_M2", -2.8, "M2_2.4mm", 2.8, "Non-plated 2.4 mm clearance hole for M2 boss")
    body += '  (fp_circle (center 0 0) (end 2.1 0) (stroke (width 0.12) (type solid)) (fill none) (layer "F.CrtYd"))\n'
    body += '  (fp_circle (center 0 0) (end 1.8 0) (stroke (width 0.15) (type solid)) (fill none) (layer "F.SilkS"))\n'
    body += '  (pad "" np_thru_hole circle (at 0 0) (size 2.4 2.4) (drill 2.4) (layers "*.Cu" "*.Mask"))\n'
    body += ")\n"
    (FP_DIR / "MountingHole_2.4mm_M2.kicad_mod").write_text(body, encoding="utf-8")


def main() -> None:
    SYM_OUT.write_text(build_symbol_library(), encoding="utf-8")
    write_footprints()
    print(f"Wrote {SYM_OUT} and {len(list(FP_DIR.glob('*.kicad_mod')))} footprints in {FP_DIR}")


if __name__ == "__main__":
    main()
