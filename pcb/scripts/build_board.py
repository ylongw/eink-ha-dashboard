#!/usr/bin/env python3
"""
Build `pcb/eink_carrier.kicad_pcb` — 86.0 x 64.0 mm 2-layer zero-fly-wire carrier PCB (v0.1 draft).

Replaces the 0.8 mm 3D-printed mid_tray insulating shelf with a rigid FR-4 passive carrier board
(well under JLCPCB's 100 x 100 mm free-coupon boundary):
  - U1 (ESP32-C3 SuperMini): top-right, USB-C exposed on right edge, F.Cu+B.Cu antenna keepout
  - U2 (H-L20-AB 24P EPD):   bottom-center (aligned to -3.5 mm FPC offset), 24P ZIF facing down
  - U3 (4.2V 1S Charger):    bottom-right, USB-C exposed on right edge + J1 battery pads beside it
  - U4 (SCD41 Blue Module):  top-left, isolated by an Edge.Cuts thermal relief cutout slot
  - SW1 (SS12D00 switch):    mid-right edge + optional D1 Schottky // JP1 bypass + DNP R1/R2/C1
  - H1..H4 (4x M2.4 NPTH):   four corner mounting holes aligned with enclosure corner bosses

Run with:
  ~/.local/bin/cad run Projects/Active/eink_ha_dashboard/pcb/scripts/build_board.py
"""

from __future__ import annotations

import json
from pathlib import Path
from cad import kicad_pcb, kicad_sch
from cad.kicad import route
from kicode.board_types import (
    BoardSegment,
    BoardText,
    Zone,
    ZoneConnectionStyle,
    ZoneType,
)
from kicode.geometry import PolyLine, PolyLineNode, PolygonWithHoles, Vector2
from kicode.proto.board.board_types_pb2 import BoardLayer
from kicode.util.units import from_mm

PCB_DIR = Path(__file__).resolve().parents[1]
SCH_PATH = PCB_DIR / "eink_carrier.kicad_sch"
PRO_PATH = PCB_DIR / "eink_carrier.kicad_pro"
PCB_PATH = PCB_DIR / "eink_carrier.kicad_pcb"
NET_DIR = PCB_DIR / "tmp"

BOARD_W = 86.0
BOARD_H = 64.0
CORNER_R = 2.5


def _edge_line(x0: float, y0: float, x1: float, y1: float) -> BoardSegment:
    seg = BoardSegment()
    seg.layer = BoardLayer.BL_Edge_Cuts
    seg.start = Vector2.from_xy_mm(x0, y0)
    seg.end = Vector2.from_xy_mm(x1, y1)
    seg.attributes.stroke.width = from_mm(0.15)
    return seg


def _rect_poly(x0: float, y0: float, x1: float, y1: float) -> PolygonWithHoles:
    poly = PolyLine()
    poly.closed = True
    for px, py in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        poly.append(PolyLineNode.from_point(Vector2.from_xy_mm(px, py)))
    out = PolygonWithHoles()
    out.outline = poly
    return out


def _configure_project_rules() -> None:
    """Configure JLCPCB-friendly 2-layer rules & netclasses in eink_carrier.kicad_pro."""
    if not PRO_PATH.exists():
        return
    pro = json.loads(PRO_PATH.read_text(encoding="utf-8"))
    pro.setdefault("board", {}).setdefault("design_settings", {}).setdefault("rules", {}).update(
        {
            "min_clearance": 0.20,
            "min_track_width": 0.20,
            "min_via_diameter": 0.60,
            "min_via_annular_width": 0.15,
            "min_through_hole_diameter": 0.30,
            "min_copper_edge_clearance": 0.40,
            "min_hole_clearance": 0.25,
            "min_hole_to_hole": 0.25,
            "min_silk_clearance": 0.10,
        }
    )
    ns = pro.setdefault("net_settings", {})
    ns["classes"] = [
        {
            "name": "Default",
            "clearance": 0.20,
            "track_width": 0.25,
            "via_diameter": 0.60,
            "via_drill": 0.30,
            "bus_width": 12,
            "diff_pair_gap": 0.25,
            "diff_pair_via_gap": 0.25,
            "diff_pair_width": 0.20,
            "microvia_diameter": 0.30,
            "microvia_drill": 0.10,
            "pcb_color": "rgba(0, 0, 0, 0.000)",
            "priority": 2147483647,
            "schematic_color": "rgba(0, 0, 0, 0.000)",
            "wire_width": 6,
        },
        {
            "name": "Power",
            "clearance": 0.25,
            "track_width": 0.60,
            "via_diameter": 0.70,
            "via_drill": 0.35,
            "bus_width": 12,
            "diff_pair_gap": 0.25,
            "diff_pair_via_gap": 0.25,
            "diff_pair_width": 0.20,
            "microvia_diameter": 0.30,
            "microvia_drill": 0.10,
            "pcb_color": "rgba(0, 0, 0, 0.000)",
            "priority": 1,
            "schematic_color": "rgba(0, 0, 0, 0.000)",
            "wire_width": 6,
        },
    ]
    ns["netclass_assignments"] = {
        "/VBAT_POS": ["Power"],
        "/VBAT_NEG": ["Power"],
        "/CHG_OUT": ["Power"],
        "/SW_PWR": ["Power"],
        "/V5_IN": ["Power"],
        "/V3V3": ["Power"],
        "/GND": ["Power"],
    }
    PRO_PATH.write_text(json.dumps(pro, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    NET_DIR.mkdir(parents=True, exist_ok=True)
    kicad_sch.export(str(SCH_PATH), "netlist", str(NET_DIR))
    net_file = NET_DIR / "eink_carrier.net"

    if PCB_PATH.exists():
        PCB_PATH.unlink()

    _configure_project_rules()

    with kicad_pcb.edit(str(PCB_PATH)) as b:
        # 1. Import schematic netlist (parts + nets)
        b.import_netlist(str(net_file))

        # 2. Board outline (86 x 64 mm with 2.5 mm chamfered corners) + SCD41 thermal cutout slot
        c = CORNER_R
        outline_pts = [
            (c, 0.0), (BOARD_W - c, 0.0),
            (BOARD_W, c), (BOARD_W, BOARD_H - c),
            (BOARD_W - c, BOARD_H), (c, BOARD_H),
            (0.0, BOARD_H - c), (0.0, c),
        ]
        edge_items = []
        for i in range(len(outline_pts)):
            x0, y0 = outline_pts[i]
            x1, y1 = outline_pts[(i + 1) % len(outline_pts)]
            edge_items.append(_edge_line(x0, y0, x1, y1))

        # Thermal isolation milled slot separating SCD41 (top-left) from right-side heat sources
        # Vertical slot (1.6 mm wide) at x = 24.5..26.1, y = 1.5..26.5 (forces all 4 traces to bundle cleanly below!)
        slot_pts = [(24.5, 1.5), (26.1, 1.5), (26.1, 26.5), (24.5, 26.5)]
        for i in range(4):
            x0, y0 = slot_pts[i]
            x1, y1 = slot_pts[(i + 1) % 4]
            edge_items.append(_edge_line(x0, y0, x1, y1))
        b.create_items(edge_items)

        # 3. Place footprints cleanly inside 86 x 64 mm
        placements: dict[str, tuple[float, float]] = {
            # 4 corner M2 mounting holes
            "H1": (4.5, 4.5),
            "H2": (81.5, 4.5),
            "H3": (4.5, 59.5),
            "H4": (81.5, 59.5),
            # Top-left: SCD41 sensor isolated behind thermal slot
            "U4": (15.0, 15.5),
            # Top-right: ESP32-C3 SuperMini (USB-C flush right edge, RF antenna left @ x=61..67)
            "U1": (73.0, 16.5),
            # Mid-right: Power switch + optional anti-backfeed Schottky // bypass jumper
            "SW1": (82.0, 34.0),
            "D1": (71.0, 32.0),
            "JP1": (71.0, 36.5),
            # Mid-center: Optional 1206 battery divider (DNP) near U1.IO0
            "R1": (55.5, 30.5),
            "R2": (55.5, 34.5),
            "C1": (55.5, 38.5),
            # Bottom-right: 4.2V 1S Charger (USB-C flush right edge) + Battery solder pads
            "U3": (76.5, 47.0),
            "J1": (61.5, 47.0),
            # Bottom-center: H-L20-AB 24-Pin E-Ink Driver (aligned to -3.5 mm FPC offset!)
            "U2": (39.5, 51.0),
        }

        fps = b.get_footprints()
        moved = []
        for fp in fps:
            ref = fp.reference_field.text.value
            if ref in placements:
                x, y = placements[ref]
                fp.position = Vector2.from_xy_mm(x, y)
                moved.append(fp)
        b.update_items(moved)

        # 4. RF Antenna Copper Keepout Zone under U1's left ceramic antenna (clear of top/bottom pin rows)
        keepout = Zone()
        keepout.type = ZoneType.ZT_RULE_AREA
        keepout.layers = [BoardLayer.BL_F_Cu, BoardLayer.BL_B_Cu]
        keepout.outline = _rect_poly(59.0, 10.8, 66.5, 22.2)
        keepout.rule_area_settings.keepout_copper = True
        keepout.rule_area_settings.keepout_tracks = True
        keepout.rule_area_settings.keepout_vias = True
        keepout.rule_area_settings.keepout_pads = False
        b.create_items([keepout])

        # 5. Board Silkscreen Title & Draft Notice
        title_txt = BoardText()
        title_txt.layer = BoardLayer.BL_F_SilkS
        title_txt.position = Vector2.from_xy_mm(20.0, 36.0)
        title_txt.value = "E-INK HA CARRIER v0.1 DRAFT"
        title_txt.attributes.size = Vector2.from_xy_mm(1.3, 1.3)
        title_txt.attributes.stroke_width = from_mm(0.20)

        note_txt = BoardText()
        note_txt.layer = BoardLayer.BL_F_SilkS
        note_txt.position = Vector2.from_xy_mm(20.0, 38.8)
        note_txt.value = "86x64mm | ZERO-FLY-WIRE"
        note_txt.attributes.size = Vector2.from_xy_mm(1.1, 1.1)
        note_txt.attributes.stroke_width = from_mm(0.18)
        b.create_items([title_txt, note_txt])

        # 6. Directed octolinear routing (power nets at 0.60 mm, signals at 0.25 mm)
        #    Leave /GND to B.Cu ground pour + direct pads!
        plan = [
            # High-current battery & power rails first (0.60 mm)
            {"net": "/VBAT_POS", "width": 0.60, "layers": ["F.Cu", "B.Cu"]},
            {"net": "/VBAT_NEG", "width": 0.60, "layers": ["F.Cu", "B.Cu"]},
            {"net": "/CHG_OUT", "width": 0.60, "layers": ["F.Cu", "B.Cu"]},
            {"net": "/SW_PWR", "width": 0.60, "layers": ["F.Cu", "B.Cu"]},
            {"net": "/V5_IN", "width": 0.60, "layers": ["F.Cu", "B.Cu"]},
            {"net": "/V3V3", "width": 0.50, "layers": ["F.Cu", "B.Cu"]},
            # Optional ADC sense line
            {"net": "/BAT_ADC", "width": 0.25, "layers": ["F.Cu", "B.Cu"]},
            # Short clean SPI bus from U1 -> U2 (H-L20-AB)
            {"net": "/EPD_BUSY", "width": 0.25, "layers": ["F.Cu", "B.Cu"]},
            {"net": "/EPD_RST", "width": 0.25, "layers": ["F.Cu", "B.Cu"]},
            {"net": "/EPD_SCK", "width": 0.25, "layers": ["F.Cu", "B.Cu"]},
            {"net": "/EPD_DC", "width": 0.25, "layers": ["F.Cu", "B.Cu"]},
            {"net": "/EPD_CS", "width": 0.25, "layers": ["F.Cu", "B.Cu"]},
            {"net": "/EPD_MOSI", "width": 0.25, "layers": ["F.Cu", "B.Cu"]},
            # I2C bus routed cleanly beneath thermal cutout neck to U4 (SCD41)
            {"net": "/I2C_SDA", "width": 0.25, "layers": ["F.Cu", "B.Cu"]},
            {"net": "/I2C_SCL", "width": 0.25, "layers": ["F.Cu", "B.Cu"]},
            # Explicit GND stitch for SMD pads (R2.2, C1.2) on F.Cu + THT pads on B.Cu
            {"net": "/GND", "width": 0.50, "layers": ["F.Cu", "B.Cu"]},
        ]
        routed = route(b, plan, layers={"F.Cu": 1, "B.Cu": 1.6}, via_cost=2.5)
        print("=== ROUTER REPORT ===")
        print("\n".join(routed.human_lines()))

        # 7. Back-side GND copper pour (chamfered inset clear of board edge & corners!)
        nets = {n.name: n for n in b.get_nets()}
        gnd_net = nets["/GND"]
        gnd_zone = Zone()
        gnd_zone.type = ZoneType.ZT_COPPER
        gnd_zone.net = gnd_net
        gnd_zone.layers = [BoardLayer.BL_B_Cu]
        zi = 0.6
        zc = CORNER_R + 0.6
        zpoly = PolyLine()
        zpoly.closed = True
        for px, py in (
            (zc, zi), (BOARD_W - zc, zi),
            (BOARD_W - zi, zc), (BOARD_W - zi, BOARD_H - zc),
            (BOARD_W - zc, BOARD_H - zi), (zc, BOARD_H - zi),
            (zi, BOARD_H - zc), (zi, zc),
        ):
            zpoly.append(PolyLineNode.from_point(Vector2.from_xy_mm(px, py)))
        zout = PolygonWithHoles()
        zout.outline = zpoly
        gnd_zone.outline = zout
        gnd_zone.clearance = from_mm(0.30)
        gnd_zone.min_thickness = from_mm(0.20)
        gnd_zone.pad_connection = ZoneConnectionStyle.ZCS_THERMAL
        b.create_items([gnd_zone])
        b.refill_zones()

    # Refill zones under final project rules & verify DRC
    with kicad_pcb.edit(str(PCB_PATH)) as b:
        b.refill_zones()

    drc = kicad_pcb.drc(str(PCB_PATH))
    print("=== DRC REPORT ===")
    print("\n".join(drc.human_lines()))


if __name__ == "__main__":
    main()
