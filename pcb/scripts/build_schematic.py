#!/usr/bin/env python3
"""
Build `pcb/eink_carrier.kicad_sch` for the 86 x 64 mm zero-fly-wire carrier PCB (v0.1 draft).

Run with:
  ~/.local/bin/cad run Projects/Active/eink_ha_dashboard/pcb/scripts/build_schematic.py
"""

from __future__ import annotations

from pathlib import Path
from cad import kicad_sch
from kicode.geometry import Vector2
from kicode.schematic_types import (
    LocalLabel,
    NoConnectMarker,
    SchematicLine,
    SchematicLineType,
)

PCB_DIR = Path(__file__).resolve().parents[1]
SCH_PATH = PCB_DIR / "eink_carrier.kicad_sch"


def pin_at(symbol, num: str) -> Vector2:
    """Return schematic sheet coordinate of pin end (y-down, symbol at 0 deg)."""
    pin = next(p for p in symbol.definition.pins if p.number == num)
    return symbol.position + pin.position


def make_wire(p0: Vector2, p1: Vector2) -> SchematicLine:
    w = SchematicLine()
    w.type = SchematicLineType.SLT_WIRE
    w.start = p0
    w.end = p1
    return w


def make_label(name: str, pos: Vector2) -> LocalLabel:
    lbl = LocalLabel()
    lbl.text.value = name
    lbl.position = pos
    return lbl


def make_nc(pos: Vector2) -> NoConnectMarker:
    nc = NoConnectMarker()
    nc.position = pos
    return nc


def attach_stub_label(items: list, symbol, pin_num: str, net_name: str, dx_mm: float) -> None:
    p0 = pin_at(symbol, pin_num)
    p1 = Vector2.from_xy_mm(p0.x / 1e6 + dx_mm, p0.y / 1e6)
    items.append(make_wire(p0, p1))
    items.append(make_label(net_name, p1))


def main() -> None:
    # Start fresh cleanly for deterministic v0.1 generation
    for stale in (SCH_PATH, PCB_DIR / "eink_carrier.kicad_pro"):
        if stale.exists():
            stale.unlink()

    with kicad_sch.edit(str(SCH_PATH)) as s:
        placed = {}

        def place(lib_id: str, ref: str, x_mm: float, y_mm: float, val: str | None = None):
            sym = s.place_symbol_from_library(lib_id, Vector2.from_xy_mm(x_mm, y_mm), reference=ref)
            if val is not None:
                sym.value = val
                s.update_items(sym)
            placed[ref] = sym
            return sym

        # ------------------------------------------------------------------
        # 1. Power Block (Top-Left): J1 -> U3 -> SW1 -> D1 // JP1 -> +5V_IN
        # ------------------------------------------------------------------
        j1 = place("carrier:BAT_Pads", "J1", 35.56, 55.88)
        u3 = place("carrier:CHG_4V2_1S", "U3", 76.20, 55.88)
        sw1 = place("carrier:SW_SS12D00", "SW1", 119.38, 55.88)
        p_u3_outp = pin_at(u3, "3")
        d1 = place("carrier:D_Schottky", "D1", 162.56, 50.80, "SS14_OPT")
        jp1 = place("carrier:JP_Bypass", "JP1", 162.56, 66.04, "BYPASS_D1")

        # ------------------------------------------------------------------
        # 2. Optional Battery ADC Divider (Bottom-Left): R1, R2, C1 (DNP)
        # ------------------------------------------------------------------
        r1 = place("carrier:R_1206", "R1", 45.72, 104.14, "200k_DNP")
        r2 = place("carrier:R_1206", "R2", 83.82, 104.14, "200k_DNP")
        c1 = place("carrier:C_1206", "C1", 83.82, 121.92, "0.1uF_DNP")

        # ------------------------------------------------------------------
        # 3. Mechanical Mounting Holes (Bottom-Left)
        # ------------------------------------------------------------------
        for idx, mx in enumerate((38.10, 53.34, 68.58, 83.82), start=1):
            place("carrier:MountingHole_M2", f"H{idx}", mx, 149.86)

        # ------------------------------------------------------------------
        # 4. MCU Center: ESP32-C3 SuperMini
        # ------------------------------------------------------------------
        u1 = place("carrier:ESP32C3_SuperMini", "U1", 149.86, 114.30)

        # ------------------------------------------------------------------
        # 5. Peripherals Right: U2 (H-L20-AB 24P EPD) & U4 (SCD41 CO2/T/H)
        # ------------------------------------------------------------------
        u2 = place("carrier:EPD_H_L20_AB", "U2", 228.60, 71.12)
        u4 = place("carrier:SCD41_Module", "U4", 228.60, 134.62)

        items = []

        # --- Power Block Nets (direct wires where adjacent, crisp spaced labels elsewhere) ---
        items.append(make_wire(pin_at(j1, "1"), pin_at(u3, "1")))
        items.append(make_label("VBAT_POS", Vector2.from_xy_mm(52.07, 54.61)))
        items.append(make_wire(pin_at(j1, "2"), pin_at(u3, "2")))
        items.append(make_label("VBAT_NEG", Vector2.from_xy_mm(52.07, 57.15)))

        p_sw_com = pin_at(sw1, "2")
        items.append(make_wire(p_u3_outp, p_sw_com))
        items.append(make_label("CHG_OUT", Vector2.from_xy_mm((p_u3_outp.x + p_sw_com.x) / 2e6, p_u3_outp.y / 1e6)))
        attach_stub_label(items, u3, "4", "GND", +7.62)

        items.append(make_nc(pin_at(sw1, "1")))
        attach_stub_label(items, sw1, "3", "SW_PWR", +7.62)

        attach_stub_label(items, d1, "1", "SW_PWR", -7.62)
        attach_stub_label(items, d1, "2", "V5_IN", +7.62)
        attach_stub_label(items, jp1, "1", "SW_PWR", -7.62)
        attach_stub_label(items, jp1, "2", "V5_IN", +7.62)

        # --- Optional Battery Voltage Divider (DNP) ---
        attach_stub_label(items, r1, "1", "SW_PWR", -7.62)
        items.append(make_wire(pin_at(r1, "2"), pin_at(r2, "1")))
        items.append(make_label("BAT_ADC", Vector2.from_xy_mm(63.50, 104.14)))
        attach_stub_label(items, r2, "2", "GND", +7.62)
        attach_stub_label(items, c1, "1", "BAT_ADC", -7.62)
        attach_stub_label(items, c1, "2", "GND", +7.62)

        # --- ESP32-C3 SuperMini (matches firmware/main/board_pins.h 1:1!) ---
        # Left pins (1..8)
        items.append(make_nc(pin_at(u1, "1")))                      # IO5 unused
        attach_stub_label(items, u1, "2", "EPD_MOSI", -10.16)       # IO6
        attach_stub_label(items, u1, "3", "EPD_CS", -10.16)         # IO7
        items.append(make_nc(pin_at(u1, "4")))                      # IO8 LED/strap
        items.append(make_nc(pin_at(u1, "5")))                      # IO9 BOOT
        attach_stub_label(items, u1, "6", "EPD_DC", -10.16)         # IO10
        attach_stub_label(items, u1, "7", "I2C_SDA", -10.16)        # IO20
        attach_stub_label(items, u1, "8", "I2C_SCL", -10.16)        # IO21

        # Right pins (9..16)
        attach_stub_label(items, u1, "9", "V5_IN", +10.16)          # 5V
        attach_stub_label(items, u1, "10", "GND", +10.16)           # GND
        attach_stub_label(items, u1, "11", "V3V3", +10.16)          # 3V3
        attach_stub_label(items, u1, "12", "EPD_SCK", +10.16)       # IO4
        attach_stub_label(items, u1, "13", "EPD_RST", +10.16)       # IO3
        items.append(make_nc(pin_at(u1, "14")))                     # IO2 strap
        attach_stub_label(items, u1, "15", "EPD_BUSY", +10.16)      # IO1
        attach_stub_label(items, u1, "16", "BAT_ADC", +10.16)       # IO0

        # --- H-L20-AB 24-Pin EPD Module ---
        epd_nets = [
            ("1", "EPD_BUSY"),
            ("2", "EPD_RST"),
            ("3", "EPD_DC"),
            ("4", "EPD_CS"),
            ("5", "EPD_SCK"),
            ("6", "EPD_MOSI"),
            ("7", "GND"),
            ("8", "V3V3"),
        ]
        for pnum, nname in epd_nets:
            attach_stub_label(items, u2, pnum, nname, -10.16)

        # --- SCD41 CO2 + T/H Module ---
        attach_stub_label(items, u4, "1", "GND", +10.16)
        attach_stub_label(items, u4, "2", "V3V3", +10.16)
        attach_stub_label(items, u4, "3", "I2C_SCL", +10.16)
        attach_stub_label(items, u4, "4", "I2C_SDA", +10.16)

        s.create_items(items)

    # Read back and verify every net!
    sch = kicad_sch.read(str(SCH_PATH))
    print(f"Created {SCH_PATH} with {len(sch.parts)} parts and {len(sch.nets)} nets:")
    for net in sorted(sch.nets, key=lambda n: n.name):
        pins = ", ".join(f"{p.ref}.{p.number}" for p in net.pins)
        print(f"  {net.name:12s} : {pins}")


if __name__ == "__main__":
    main()
