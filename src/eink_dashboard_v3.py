"""4.2-inch E-Ink Home Assistant Dashboard Enclosure (v3.2 — Review Studio Refined SCD41).

Caliper-calibrated physical dimensions (2026-12-12):
  - 4.2" SSD1683 bare glass   : 90.13 x 76.18 x 1.12 mm  -> margins 1.89 mm (L/R/Top), 8.83 mm (Bottom chin)
  - Green 24-pin driver board : 26.38 x 36.50 x 3.58 mm  -> 2x9 parallel tail pads along TOP edge (+Y):
                                PHOTO-VERIFIED order [CS2, BUSY, CS, DC, RST, SDA, SCK, 3V3, GND]
  - 305060 LiPo w/ PCM & tape : 60.90 x 46.90 x 3.19 mm  -> rear bottom bay (Z = 0.8 .. 4.2)
  - 4.2V 1S Type-C charger    : 16.88 x 13.22 mm (+1.7 mm USB-C) -> 4 tail pads along LEFT edge (-X):
                                [OUT-, B-, B+, OUT+]
  - ESP32-C3 SuperMini        : 22.50 x 18.00 x 4.40 mm  -> 16 castellated pads on TOP (+Y) & BOTTOM (-Y)
                                long edges ONLY (ZERO pins on left antenna tail; STRICTLY 1 wire/pad!)
  - SS12D00 slide switch      : 8.54 x 3.63 x 3.60 mm body, recessed 3.6 mm inside right wall
  - Sensirion SCD41 blue CO2  : 20.78 x 12.61 x 7.91 mm  -> sits flat on rear floor (Z = 0.85 .. 8.76),
                                top-surface castellated-style horizontal wire exit (0 mm bottom protrusion!)

Outer envelope: 94.0 x 81.8 x 12.2 mm (symmetric 3.75 mm Top/Left/Right ultra-narrow bezel!).

Run:
  ~/.local/bin/cad run Projects/Active/eink_ha_dashboard/src/eink_dashboard_v3.py
"""

from __future__ import annotations

import math
import os
import build123d as bd
from bd_materials import metals, plastics
from cad import model
from cad.build123d import animation, materials

VARIANT = os.environ.get("EINK_VARIANT", "scd41").strip().lower()
if VARIANT not in ("sht40", "scd41"):
    raise ValueError(f"Unsupported EINK_VARIANT={VARIANT!r}; choose 'sht40' or 'scd41'")

# =============================================================================
# 1. CALIPER-CALIBRATED DIMENSIONS (mm)
# =============================================================================

OUTER_W = 94.0
OUTER_H = 81.8
OUTER_R = 3.2
WALL_T = 1.6

# Z-Stack (Rear magnetic face Z = 0, Display faces +Z)
Z_REAR_OUTER = 0.0
Z_MAG_FLOOR = 0.8
Z_BAT_FLOOR = 0.8
Z_MID_BOT = 4.2          # Clears real 3.19 mm 305060 LiPo + 0.21 mm cushion
Z_MID_FLOOR_TOP = 5.0    # 0.8 mm solid insulating separator floor
Z_SPLIT = 9.40           # Split seam clears USB-C shells (Z = 5.15 + 4.15 = 9.30)
Z_SCREEN_BOT = 9.85      # 4.2" glass bottom (1.09 mm cushion above 7.91 mm SCD41!)
Z_SCREEN_TOP = 11.05
Z_FRONT_OUTER = 12.25    # Total ultra-slim thickness = 12.25 mm!

# --- 4.2" E-Ink Bare Panel (Caliper: 90.13 x 76.18 x 1.12 mm; margins 1.89 mm L/R/Top, 8.83 mm chin) ---
EPD_W = 90.15
EPD_H = 76.20
EPD_T = 1.15
EPD_CY = 0.90
EPD_MARGIN_LR = 1.89
EPD_MARGIN_TOP = 1.89
EPD_MARGIN_BOT = 8.83
EPD_AA_W = EPD_W - 2.0 * EPD_MARGIN_LR             # 86.37 mm
EPD_AA_H = EPD_H - EPD_MARGIN_TOP - EPD_MARGIN_BOT # 65.48 mm
EPD_AA_CY = (EPD_CY + EPD_H / 2 - EPD_MARGIN_TOP) - EPD_AA_H / 2  # +4.37 mm
EPD_CLR = 0.30
FPC_OFFSET_X = -3.5
FPC_W = 14.0

# --- Green 24-Pin Driver Board (Caliper: 26.38 x 36.50 x 3.58 mm) ---
# 24P ZIF at BOTTOM (-Y, facing -Z); 2x9 parallel solder header at TOP TAIL (+Y = +0.75 & -1.79)
DRV_W = 26.4
DRV_H = 36.5
DRV_PCB_T = 1.20
DRV_COMP_H = 2.34        # Downward components 5.04 .. 7.36; PCB 7.38 .. 8.58
DRV_PCB_Z0 = 7.38
DRV_CX = FPC_OFFSET_X    # -3.5 mm (X: -16.7 .. +9.7)
DRV_CY = -15.5           # Y: -33.75 .. +2.75
# PHOTO-VERIFIED 9-pin top-tail X coordinates (2.54 mm pitch, left -> right):
# [CS2(NC), BUSY, CS, DC, RST, SDA, SCK, 3V3, GND]
DRV_PAD_XS = [DRV_CX - 10.16 + i * 2.54 for i in range(9)]
DRV_PAD_Y = DRV_CY + DRV_H / 2 - 2.0   # +0.75 mm (Row 1, outer)
DRV_PAD_Y2 = DRV_PAD_Y - 2.54          # -1.79 mm (Row 2, inner parallel pad)

# --- 305060 1200mAh LiPo Battery (Caliper: 60.90 x 46.90 x 3.19 mm) ---
BAT_W = 60.9
BAT_H = 46.9
BAT_T = 3.20
BAT_CX = -13.9           # X: -44.35 .. +16.55
BAT_CY = -1.4            # Y: -24.85 .. +22.05
BAT_CLR = 0.35

# --- ESP32-C3 SuperMini (22.5 x 18.0 x 4.4 mm, USB-C RIGHT +X, Antenna LEFT -X) ---
# 16 real castellated pads on TOP (+Y) and BOTTOM (-Y) long edges ONLY (2.54 mm pitch, 15.24 mm spacing):
#   TOP (+Y = C3_CY + 7.62), right -> left: [IO5, IO6(SDA), IO7(CS), IO8, IO9, IO10(DC), IO20(I2C_SDA), IO21(I2C_SCL)]
#   BOT (-Y = C3_CY - 7.62), right -> left: [5V, GND, 3V3, IO4(SCK), IO3(RST), IO2, IO1(BUSY), IO0]
C3_W = 22.5
C3_H = 18.0
C3_PCB_T = 1.2
C3_CX = 33.6             # X: +22.35 .. +44.85 (USB-C flush inside +47.0 wall!)
C3_CY = 14.5             # Y: +5.50 .. +23.50
C3_PAD_XS = [C3_CX + 8.89 - i * 2.54 for i in range(8)]  # 42.49 down to 24.71
C3_TOP_Y = C3_CY + 7.62  # +22.12 mm
C3_BOT_Y = C3_CY - 7.62  # +6.88 mm

# --- 4.2V 1S Mini Type-C Charger (Caliper: 16.88 x 13.22 mm, +1.7 mm USB-C overhang) ---
# 4 thru-hole pads along LEFT TAIL (X = CHG_CX - CHG_W/2 + 1.5 = +29.45), rotated 180° so USB-C faces +X:
#   top -> bottom: [OUT-, B-, B+, OUT+]  (verified against MKD16110 4.2V black charger schematic!)
CHG_W = 16.9
CHG_H = 13.22
CHG_PCB_T = 1.2
CHG_CX = 36.4            # X: +27.95 .. +44.85
CHG_CY = -11.0           # Y: -17.61 .. -4.39
CHG_PAD_X = CHG_CX - CHG_W / 2 + 1.5  # +29.45
CHG_PAD_YS = [CHG_CY + 3.81 - i * 2.54 for i in range(4)]  # -7.19(OUT-), -9.73(B-), -12.27(B+), -14.81(OUT+)

# --- SS12D00 Slide Power Switch (Caliper: 8.54 x 3.63 x 3.60 mm, recessed 3.6 mm) ---
SW_W = 3.63
SW_H = 8.54
SW_T = 3.60
SW_CX = 41.6             # X: +39.78 .. +43.42 (trim 5.3 mm knob -> 3.3 mm for sleek flush fit!)
SW_CY = -25.0            # Y: -29.27 .. -20.73

# --- Sensor Modules (Caliper-calibrated) ---
SHT_W = 12.1
SHT_H = 9.5
SHT_T = 1.56
SHT_CX = -30.5
SHT_CY = 30.8

# Sensirion SCD41 Blue Module (Caliper: 20.78 x 12.61 x 7.91 mm)
# Sits FLAT on rear floor (Z=0.85, 0 mm underside protrusion) with castellated-style horizontal wire exit:
#   - Silver optical metal cavity sits on LEFT (-X), right under top & rear vents
#   - 4 flat-soldered tail pads along RIGHT TAIL (X = -19.40):
#     top -> bottom: [SDA (+34.61), SCL (+32.07), VDD (+29.53), GND (+26.99)]
SCD_W = 20.8
SCD_H = 12.6
SCD_PCB_T = 1.60
SCD_TOTAL_T = 7.91
SCD_CX = -27.4           # X: -37.80 .. -17.00 (clears top-left M2 screw column by >1.2 mm!)
SCD_CY = 30.8            # Y: +24.50 .. +37.10
SCD_Z0 = 0.85            # Flush flat-soldered on top (no underside pins) -> sits on Z=0.8 floor, top Z=8.76 (0.99 mm clear of glass!)
SCD_PAD_X = SCD_CX + SCD_W / 2 - 1.8   # -19.40
SCD_PAD_YS = [SCD_CY + 3.81 - i * 2.54 for i in range(4)]  # 34.61, 32.07, 29.53, 26.99

# --- Stock Hardware (4x N38 Dia 12x3 mm Magnets + 4x M2x5 mm Screws) ---
MAG_D = 12.0
MAG_T = 3.0
MAG_POCKET_D = 12.30
MAG_POSITIONS = [(-6.5, 31.0), (14.0, 31.0), (-16.0, -32.2), (14.0, -32.2)]

SCREW_POSITIONS = [(-42.8, 36.7), (42.8, 36.7), (-42.8, -36.7), (42.8, -36.7)]
SCREW_BOSS_D = 4.4
SCREW_CBORE_D = 4.4
SCREW_CLEAR_D = 2.3
SCREW_PILOT_D = 1.75
Z_SCREW_SEAT = 3.9
Z_SCREW_BOSS_JOIN = 5.5
SCREW_SHAFT_LEN = 5.0
SCREW_PILOT_TOP = 8.85

WIRE_D = 1.05
WIRE_R = WIRE_D / 2.0
MID_FIT_CLR = 0.25
PCB_CLR = 0.35


# =============================================================================
# 2. GEOMETRY HELPERS
# =============================================================================

def _rounded_rect_plate(w: float, h: float, r: float, z0: float, z1: float) -> bd.Solid:
    with bd.BuildPart() as bp:
        with bd.BuildSketch(bd.Plane.XY.offset(z0)):
            bd.RectangleRounded(w, h, r)
        bd.extrude(amount=z1 - z0)
    return bp.part.solids()[0]


def _box_at(x0: float, x1: float, y0: float, y1: float, z0: float, z1: float) -> bd.Solid:
    return bd.Pos((x0 + x1) / 2.0, (y0 + y1) / 2.0, (z0 + z1) / 2.0) * bd.Box(
        x1 - x0, y1 - y0, z1 - z0
    )


def _cyl_at(x: float, y: float, z0: float, z1: float, d: float) -> bd.Solid:
    return bd.Pos(x, y, (z0 + z1) / 2.0) * bd.Cylinder(d / 2.0, z1 - z0)


def _silkscreen_labels(
    items: list[tuple[str, float, float, float, float]],
    z_base: float,
    label: str,
    thickness: float = 0.06,
    color: str = "#f8fafc",
) -> bd.Compound:
    """Create crisp 3D PCB silkscreen pin text labels: items = [(txt, x, y, font_size, rot_z_deg)]."""
    solids: list[bd.Solid] = []
    for txt, x, y, fsize, rot_deg in items:
        with bd.BuildPart() as bp:
            with bd.BuildSketch(bd.Plane.XY.offset(z_base)):
                with bd.Locations((x, y)):
                    bd.Text(
                        txt,
                        font_size=fsize,
                        font="Helvetica",
                        font_style=bd.FontStyle.BOLD,
                        align=(bd.Align.CENTER, bd.Align.CENTER),
                        rotation=rot_deg,
                    )
            bd.extrude(amount=thickness)
        solids.extend(bp.part.solids())
    comp = bd.Compound(children=solids, label=label)
    comp.material = plastics.pla()
    comp.color = color
    return comp


def _sweep_wire(points: list[tuple[float, float, float]], radius: float = WIRE_R) -> tuple[bd.Solid, float]:
    pts = [bd.Vector(*p) for p in points]
    edges: list[bd.Edge] = []
    n = len(pts)
    prev_end = pts[0]
    for i in range(1, n - 1):
        p_prev, p_curr, p_next = pts[i - 1], pts[i], pts[i + 1]
        v_in, v_out = p_curr - p_prev, p_next - p_curr
        l_in, l_out = v_in.length, v_out.length
        if l_in < 1e-4 or l_out < 1e-4:
            continue
        u_in, u_out = v_in / l_in, v_out / l_out
        if max(-0.999, min(0.999, u_in.dot(u_out))) > 0.999:
            continue
        trim = min(1.3, 0.35 * l_in, 0.35 * l_out)
        p_a = p_curr - u_in * trim
        p_b = p_curr + u_out * trim
        bis = -u_in + u_out
        if bis.length > 1e-4:
            bis = bis / bis.length
            cos_half = max(0.05, min(0.999, (-u_in).dot(bis)))
            sin_half = math.sqrt(max(1e-6, 1.0 - cos_half * cos_half))
            r_arc = trim * (sin_half / cos_half)
            d_mid = (trim / cos_half) - r_arc
            p_mid = p_curr + bis * d_mid
            if (p_a - prev_end).length > 1e-4:
                edges.append(bd.Edge.make_line(prev_end, p_a))
            edges.append(bd.Edge.make_three_point_arc(p_a, p_mid, p_b))
            prev_end = p_b
    if (pts[-1] - prev_end).length > 1e-4:
        edges.append(bd.Edge.make_line(prev_end, pts[-1]))

    wire = bd.Wire(edges)
    length = wire.length
    plane = bd.Plane(origin=wire.position_at(0), z_dir=wire.tangent_at(0))
    with bd.BuildPart() as bp:
        with bd.BuildSketch(plane):
            bd.Circle(radius)
        bd.sweep(path=wire)
    return bp.part.solids()[0], length


# =============================================================================
# 3. PRINTABLE ENCLOSURE PARTS (Zero-Support FDM for Bambu Lab P2S)
# =============================================================================

def _build_rear_base_assembled() -> bd.Solid:
    inner_w = OUTER_W - 2 * WALL_T
    inner_h = OUTER_H - 2 * WALL_T
    inner_r = max(OUTER_R - WALL_T, 1.5)

    body = _rounded_rect_plate(OUTER_W, OUTER_H, OUTER_R, Z_REAR_OUTER, Z_SPLIT)
    body = body - _rounded_rect_plate(inner_w, inner_h, inner_r, Z_MID_BOT, Z_SPLIT + 0.5)

    # 305060 LiPo battery bay (Z = 0.8 .. 4.2)
    bat_x0 = BAT_CX - BAT_W / 2 - BAT_CLR
    bat_x1 = BAT_CX + BAT_W / 2 + BAT_CLR
    bat_y0 = BAT_CY - BAT_H / 2 - BAT_CLR
    bat_y1 = BAT_CY + BAT_H / 2 + BAT_CLR
    body = body - _box_at(bat_x0, bat_x1, bat_y0, bat_y1, Z_BAT_FLOOR, Z_MID_BOT + 0.5)

    # Battery lead rise trough right of PCM
    body = body - _box_at(bat_x1 - 1.0, 24.5, -16.5, -8.5, 1.2, Z_MID_BOT + 0.5)

    # 4x N38 Magnet drop-in pockets (Z = 0.8 .. 4.2)
    for mx, my in MAG_POSITIONS:
        body = body - _cyl_at(mx, my, Z_MAG_FLOOR, Z_MID_BOT + 0.5, MAG_POCKET_D)

    # Top-left Sensor Chamber
    if VARIANT == "scd41":
        sx0 = SCD_CX - SCD_W / 2 - PCB_CLR  # -38.75
        sx1 = SCD_CX + SCD_W / 2 + PCB_CLR  # -17.25
        sy0 = SCD_CY - SCD_H / 2 - PCB_CLR  # +24.15
        sy1 = SCD_CY + SCD_H / 2 + PCB_CLR  # +37.45
        body = body - _box_at(sx0, sx1, sy0, sy1, Z_BAT_FLOOR, Z_MID_BOT + 0.5)
        # Flat horizontal wire-exit shelf (castellated-style flat exit right off top of SCD41 PCB!)
        body = body - _box_at(sx1 - 0.5, -13.6, 25.4, 36.2, 2.38, Z_MID_BOT + 0.5)
        for idx in range(4):
            vy = sy0 + 2.1 + idx * 3.0
            if vy + 0.8 < sy1:
                body = body - _box_at(SCD_CX - 6.8, SCD_CX + 6.8, vy - 0.75, vy + 0.75, -0.5, 2.0)
        vent_cx, vent_count, vent_pitch = SCD_CX, 5, 3.6
    else:
        sx0 = SHT_CX - SHT_W / 2 - 0.5
        sx1 = SHT_CX + SHT_W / 2 + 0.5
        sy0 = max(SHT_CY - SHT_H / 2 - 0.3, bat_y1 + 2.0)
        sy1 = SHT_CY + SHT_H / 2 + 0.5
        body = body - _box_at(sx0, sx1, sy0, sy1, 1.0, Z_MID_BOT + 0.5)
        for idx in range(4):
            vy = sy0 + 1.5 + idx * 2.3
            if vy + 0.7 < sy1:
                body = body - _box_at(SHT_CX - 5.0, SHT_CX + 5.0, vy - 0.65, vy + 0.65, -0.5, 2.0)
        vent_cx, vent_count, vent_pitch = SHT_CX, 3, 3.6

    # 4 Corner M2 Screw Columns
    outer_clip = _rounded_rect_plate(OUTER_W, OUTER_H, OUTER_R, Z_REAR_OUTER, Z_SCREW_BOSS_JOIN)
    for sx, sy in SCREW_POSITIONS:
        boss_col = _cyl_at(sx, sy, Z_REAR_OUTER, Z_SCREW_BOSS_JOIN, SCREW_BOSS_D + 2.0)
        body = body + (boss_col & outer_clip)

    for sx, sy in SCREW_POSITIONS:
        body = body - _cyl_at(sx, sy, -0.5, Z_SCREW_SEAT, SCREW_CBORE_D)
        cone = bd.Pos(sx, sy, 0.175) * bd.Cone(SCREW_CBORE_D / 2 + 0.35, SCREW_CBORE_D / 2, 0.35)
        body = body - cone
        body = body - _cyl_at(sx, sy, Z_SCREW_SEAT - 0.1, Z_SCREW_BOSS_JOIN + 0.5, SCREW_CLEAR_D)

    # Right Wall U-Notches: Dual USB-C + Recessed SS12D00 Switch
    body = body - _box_at(OUTER_W / 2 - WALL_T - 1.0, OUTER_W / 2 + 1.0,
                          C3_CY - 4.8, C3_CY + 4.8, 5.4, Z_SPLIT + 0.5)
    body = body - _box_at(OUTER_W / 2 - WALL_T - 1.0, OUTER_W / 2 + 1.0,
                          CHG_CY - 4.8, CHG_CY + 4.8, 5.4, Z_SPLIT + 0.5)
    body = body - _box_at(OUTER_W / 2 - WALL_T - 1.0, OUTER_W / 2 + 1.0,
                          SW_CY - 3.8, SW_CY + 3.8, 5.6, Z_SPLIT + 0.5)

    # Top-edge convection vents above sensor
    start_x = vent_cx - (vent_count - 1) * vent_pitch / 2.0
    for idx in range(vent_count):
        vx = start_x + idx * vent_pitch
        body = body - _box_at(vx - 0.85, vx + 0.85,
                              OUTER_H / 2 - WALL_T - 1.0, OUTER_H / 2 + 1.0, 5.2, Z_SPLIT + 0.5)

    bottom_outer_edges = [
        e for e in body.edges()
        if abs(e.bounding_box().min.Z) < 0.05 and abs(e.bounding_box().max.Z) < 0.05
        and (abs(e.center().X) > OUTER_W / 2 - 3.0 or abs(e.center().Y) > OUTER_H / 2 - 3.0)
    ]
    if bottom_outer_edges:
        try:
            body = bd.chamfer(bottom_outer_edges, 0.5)
        except Exception:
            pass

    solids = body.solids()
    assert len(solids) == 1, f"rear_base should be 1 solid, got {len(solids)}"
    part = solids[0]
    part.label = "rear_base"
    part.material = plastics.petg()
    part.color = "#dfe5dc" if VARIANT == "sht40" else "#d9e3ec"
    return part


def _build_mid_tray_assembled() -> bd.Solid:
    tray_w = OUTER_W - 2 * WALL_T - 2 * MID_FIT_CLR
    tray_h = OUTER_H - 2 * WALL_T - 2 * MID_FIT_CLR
    tray_r = max(OUTER_R - WALL_T - MID_FIT_CLR, 1.2)
    z0 = Z_MID_BOT          # 4.2
    z_fl = Z_MID_FLOOR_TOP  # 5.0
    z_rib = 8.1

    tray = _rounded_rect_plate(tray_w, tray_h, tray_r, z0, z_fl)

    # Battery lead rise slot
    tray = tray - _box_at(18.2, 24.5, -16.0, -8.8, z0 - 0.5, z_fl + 0.5)

    # Bottom-center FPC gentle bend relief notch
    tray = tray - _box_at(FPC_OFFSET_X - FPC_W / 2 - 1.5, FPC_OFFSET_X + FPC_W / 2 + 1.5,
                          -tray_h / 2 - 1.0, -34.5, z0 - 0.5, z_fl + 0.5)

    rib_t = 1.2

    # --- A. Green 24-Pin Driver Board Cradle ---
    drv_x0 = DRV_CX - DRV_W / 2 - PCB_CLR  # -17.05
    drv_x1 = DRV_CX + DRV_W / 2 + PCB_CLR  # +10.05
    drv_y0 = DRV_CY - DRV_H / 2 - PCB_CLR  # -34.10
    drv_y1 = DRV_CY + DRV_H / 2 + PCB_CLR  # +3.10
    tray = tray + _box_at(drv_x0 - rib_t, drv_x0, drv_y0, drv_y1, z_fl - 0.1, z_rib)
    tray = tray + _box_at(drv_x1, drv_x1 + rib_t, drv_y0, -5.2, z_fl - 0.1, z_rib)
    tray = tray + _box_at(drv_x0 - rib_t, FPC_OFFSET_X - FPC_W / 2 - 2.0,
                          drv_y0 - rib_t, drv_y0, z_fl - 0.1, z_rib)
    tray = tray + _box_at(FPC_OFFSET_X + FPC_W / 2 + 2.0, drv_x1 + rib_t,
                          drv_y0 - rib_t, drv_y0, z_fl - 0.1, z_rib)
    tray = tray + _box_at(drv_x0 - rib_t, drv_x0 + 2.2, drv_y1, drv_y1 + rib_t, z_fl - 0.1, z_rib)
    # 4 corner standoff ledges supporting driver PCB at Z = 7.38
    tray = tray + _box_at(drv_x0 - 0.1, drv_x0 + 2.2, drv_y0 - 0.1, drv_y0 + 2.4, z_fl - 0.1, DRV_PCB_Z0 - 0.05)
    tray = tray + _box_at(drv_x1 - 2.2, drv_x1 + 0.1, drv_y0 - 0.1, drv_y0 + 2.4, z_fl - 0.1, DRV_PCB_Z0 - 0.05)
    tray = tray + _box_at(drv_x0 - 0.1, drv_x0 + 2.2, drv_y1 - 2.4, drv_y1 + 0.1, z_fl - 0.1, DRV_PCB_Z0 - 0.05)
    tray = tray + _box_at(drv_x1 - 2.2, drv_x1 + 0.1, -7.8, -5.2, z_fl - 0.1, DRV_PCB_Z0 - 0.05)

    # --- B. ESP32-C3 SuperMini Cradle ---
    # Open along ALL 16 top & bottom castellated pads (X=23.7..43.5)!
    # Left end thrust stops at X=20.8..22.0 (split around red antenna center); right side open for USB-C!
    c3_x0 = C3_CX - C3_W / 2 - PCB_CLR   # +22.00
    c3_x1 = C3_CX + C3_W / 2 + PCB_CLR   # +45.20
    c3_y0 = C3_CY - C3_H / 2 - PCB_CLR   # +5.15
    c3_y1 = C3_CY + C3_H / 2 + PCB_CLR   # +23.85
    # Left end thrust stops (resists USB-C plug force; leaves middle clear of antenna)
    tray = tray + _box_at(c3_x0 - rib_t, c3_x0, c3_y1 - 4.0, c3_y1 + rib_t, z_fl - 0.1, z_rib)
    tray = tray + _box_at(c3_x0 - rib_t, c3_x0, c3_y0 - rib_t, c3_y0 + 4.0, z_fl - 0.1, z_rib)
    # Compact corner retention tabs STRICTLY outside pad span (left <23.6, right >=43.6 flush to tray edge 45.15)!
    tray = tray + _box_at(c3_x0 - rib_t, c3_x0 + 1.4, c3_y1, c3_y1 + rib_t, z_fl - 0.1, z_rib)
    tray = tray + _box_at(43.6, tray_w / 2, c3_y1, c3_y1 + rib_t, z_fl - 0.1, z_rib)
    tray = tray + _box_at(c3_x0 - rib_t, c3_x0 + 1.4, c3_y0 - rib_t, c3_y0, z_fl - 0.1, z_rib)
    tray = tray + _box_at(43.6, tray_w / 2, c3_y0 - rib_t, c3_y0, z_fl - 0.1, z_rib)

    # --- C. 4.2V Mini Type-C Charger Cradle (4 pads along left tail X=+29.45) ---
    chg_x0 = CHG_CX - CHG_W / 2 - PCB_CLR  # +27.60
    chg_y0 = CHG_CY - CHG_H / 2 - PCB_CLR  # -17.96
    chg_y1 = CHG_CY + CHG_H / 2 + PCB_CLR  # -4.04
    tray = tray + _box_at(chg_x0, tray_w / 2, chg_y1, chg_y1 + rib_t, z_fl - 0.1, z_rib)
    tray = tray + _box_at(chg_x0, tray_w / 2, chg_y0 - rib_t, chg_y0, z_fl - 0.1, z_rib)
    tray = tray + _box_at(chg_x0 - rib_t, chg_x0, chg_y1 - 2.2, chg_y1 + rib_t, z_fl - 0.1, z_rib)
    tray = tray + _box_at(chg_x0 - rib_t, chg_x0, chg_y0 - rib_t, chg_y0 + 2.2, z_fl - 0.1, z_rib)

    # --- D. Recessed SS12D00 Slide Switch Cradle ---
    sw_x0 = SW_CX - SW_W / 2 - 0.25   # +39.53
    sw_x1 = SW_CX + SW_W / 2 + 0.25   # +43.67
    sw_y0 = SW_CY - SW_H / 2 - 0.25   # -29.52
    sw_y1 = SW_CY + SW_H / 2 + 0.25   # -20.48
    tray = tray + _box_at(sw_x0 - rib_t, sw_x0, sw_y0, sw_y0 + 1.8, z_fl - 0.1, z_rib)
    tray = tray + _box_at(sw_x0 - rib_t, sw_x0, sw_y1 - 1.8, sw_y1, z_fl - 0.1, z_rib)
    tray = tray + _box_at(sw_x0 - rib_t, tray_w / 2, sw_y0 - rib_t, sw_y0, z_fl - 0.1, z_rib)
    tray = tray + _box_at(sw_x0 - rib_t, tray_w / 2, sw_y1, chg_y0 - rib_t + 0.2, z_fl - 0.1, z_rib)
    tray = tray + _box_at(sw_x1, tray_w / 2, sw_y0, sw_y0 + 1.5, z_fl - 0.1, z_rib)
    tray = tray + _box_at(sw_x1, tray_w / 2, sw_y1 - 1.5, sw_y1, z_fl - 0.1, z_rib)

    # --- E. Sensor Chamber: SCD41 Sunken Recess + Flat Wire Exit Opening ---
    if VARIANT == "scd41":
        sx0 = SCD_CX - SCD_W / 2 - PCB_CLR  # -38.75
        sx1 = SCD_CX + SCD_W / 2 + PCB_CLR  # -17.25
        sy0 = SCD_CY - SCD_H / 2 - PCB_CLR  # +24.15
        sy1 = SCD_CY + SCD_H / 2 + PCB_CLR  # +37.45
        tray = tray - _box_at(sx0, sx1, sy0, sy1, z0 - 0.5, z_fl + 0.5)
        # Extended right-side ramp cutout for flat horizontal castellated-style SCD41 wire exit!
        tray = tray - _box_at(sx1 - 0.5, -12.4, 25.4, 36.2, z0 - 0.5, z_fl + 0.5)
        # Left & bottom thermal collar walls (capped cleanly at sy1 so top margin is 1.60 mm >= 0.8 mm!)
        tray = tray + _box_at(sx0 - rib_t, sx0, sy0 - rib_t, sy1, z_fl - 0.1, z_rib + 0.7)
        tray = tray + _box_at(sx0 - rib_t, sx1 + rib_t, sy0 - rib_t, sy0, z_fl - 0.1, z_rib + 0.7)
        tray = tray + _box_at(sx1, sx1 + rib_t, 36.2, sy1, z_fl - 0.1, z_rib + 0.7)
        # Top channel guide rib along Y=+36.4 (keeps top bundle neat without blocking SPI/I2C branches!)
        tray = tray + _box_at(-11.5, 20.0, 36.4, 36.4 + rib_t, z_fl - 0.1, 7.6)
    else:
        tray = tray - _box_at(SHT_CX - 4.6, SHT_CX + 4.6, SHT_CY - 3.4, SHT_CY + 3.4, z0 - 0.5, z_fl + 0.5)
        sx0 = SHT_CX - SHT_W / 2 - PCB_CLR
        sx1 = SHT_CX + SHT_W / 2 + PCB_CLR
        sy0 = SHT_CY - SHT_H / 2 - PCB_CLR
        sy1 = SHT_CY + SHT_H / 2 + PCB_CLR
        tray = tray + _box_at(sx0 - rib_t, sx0, sy0 - rib_t, sy1, z_fl - 0.1, z_rib + 0.6)
        tray = tray + _box_at(sx0 - rib_t, sx1, sy0 - rib_t, sy0, z_fl - 0.1, z_rib + 0.6)

    # 4 perimeter Z-clamping pads (clear of top wire corridor & >= 1.0 mm inside outer wall!)
    for px, py in [(-31.0, -36.5), (31.0, -36.5), (-42.2, 0.0), (31.0, 36.8)]:
        tray = tray + _box_at(px - 2.0, px + 2.0, py - 1.1, py + 1.1, z_fl - 0.1, Z_SPLIT - 0.15)

    for sx, sy in SCREW_POSITIONS:
        tray = tray - _cyl_at(sx, sy, z0 - 0.5, Z_SPLIT + 1.0, SCREW_BOSS_D + 2.4)

    solids = tray.solids()
    assert len(solids) == 1, f"mid_tray should be 1 solid, got {len(solids)}"
    part = solids[0]
    part.label = "mid_tray"
    part.material = plastics.petg()
    part.color = "#f2eee6"
    return part


def _build_front_bezel_assembled() -> bd.Solid:
    bezel = _rounded_rect_plate(OUTER_W, OUTER_H, OUTER_R, Z_SPLIT, Z_FRONT_OUTER)

    # Caliper-calibrated window: matches real 1.89 mm L/R/Top margins & 8.83 mm bottom chin!
    # Leaves a crisp symmetric 3.75 mm bezel on Top/Left/Right & 1.85 mm glass retention lip!
    win_w = EPD_AA_W + 0.08  # 86.45 mm
    win_h = EPD_AA_H + 0.08  # 65.56 mm
    bezel = bezel - _box_at(-win_w / 2, win_w / 2,
                            EPD_AA_CY - win_h / 2, EPD_AA_CY + win_h / 2,
                            Z_SPLIT - 1.0, Z_FRONT_OUTER + 1.0)

    rab_w = EPD_W + 2 * EPD_CLR
    rab_h = EPD_H + 2 * EPD_CLR
    bezel = bezel - _box_at(-rab_w / 2, rab_w / 2,
                            EPD_CY - rab_h / 2, EPD_CY + rab_h / 2,
                            Z_SPLIT - 0.5, Z_SCREEN_TOP + 0.1)

    bezel = bezel - _box_at(FPC_OFFSET_X - FPC_W / 2 - 1.5, FPC_OFFSET_X + FPC_W / 2 + 1.5,
                            -OUTER_H / 2 + WALL_T + 0.05, EPD_CY - rab_h / 2 + 1.0, Z_SPLIT - 0.5, 9.95)

    # 4 corner M2 screw bosses (Z=5.5..9.80) fused monolithically into outer bezel walls at Z=9.40..9.80!
    inner_clip = _rounded_rect_plate(OUTER_W - 2 * WALL_T - 0.3, OUTER_H - 2 * WALL_T - 0.3,
                                     max(OUTER_R - WALL_T - 0.15, 1.2),
                                     Z_SCREW_BOSS_JOIN, Z_SPLIT + 0.05)
    upper_clip = _rounded_rect_plate(OUTER_W - 0.2, OUTER_H - 0.2,
                                     max(OUTER_R - 0.1, 1.2),
                                     Z_SPLIT, Z_SCREEN_BOT - 0.03)
    for sx, sy in SCREW_POSITIONS:
        sign_x = 1.0 if sx > 0 else -1.0
        sign_y = 1.0 if sy > 0 else -1.0
        boss_cyl = _cyl_at(sx, sy, Z_SCREW_BOSS_JOIN, Z_SCREEN_BOT - 0.03, SCREW_BOSS_D)
        # Upper corner gusset (Z=9.40..9.82) bridges straight into both X & Y outer bezel rims!
        gx0 = min(sx - sign_x * 2.4, sign_x * (OUTER_W / 2 - 0.2))
        gx1 = max(sx - sign_x * 2.4, sign_x * (OUTER_W / 2 - 0.2))
        gy0 = min(sy - sign_y * 2.4, sign_y * (OUTER_H / 2 - 0.2))
        gy1 = max(sy - sign_y * 2.4, sign_y * (OUTER_H / 2 - 0.2))
        gusset = _box_at(gx0, gx1, gy0, gy1, Z_SPLIT, Z_SCREEN_BOT - 0.03) & upper_clip
        bezel = bezel + (boss_cyl & inner_clip) + gusset

    for sx, sy in SCREW_POSITIONS:
        bezel = bezel - _cyl_at(sx, sy, Z_SCREW_BOSS_JOIN - 0.2, SCREW_PILOT_TOP, SCREW_PILOT_D)

    bezel = bezel - _box_at(-rab_w / 2, rab_w / 2,
                            EPD_CY - rab_h / 2, EPD_CY + rab_h / 2,
                            Z_SCREEN_BOT - 0.03, Z_SCREEN_TOP + 0.1)

    top_edges = [
        e for e in bezel.edges()
        if abs(e.bounding_box().min.Z - Z_FRONT_OUTER) < 0.05
        and abs(e.bounding_box().max.Z - Z_FRONT_OUTER) < 0.05
    ]
    if top_edges:
        try:
            bezel = bd.chamfer(top_edges, 0.6)
        except Exception:
            pass

    solids = bezel.solids()
    assert len(solids) == 1, f"front_bezel should be 1 solid, got {len(solids)}"
    part = solids[0]
    part.label = "front_bezel"
    part.material = plastics.petg()
    part.color = "#2f3640"
    return part


# =============================================================================
# 4. CALIPER-CALIBRATED BOARDS WITH ALL REAL PHYSICAL GOLD PADS MODELED!
# =============================================================================

def _build_eink_panel() -> bd.Compound:
    panel = _box_at(-EPD_W / 2, EPD_W / 2,
                    EPD_CY - EPD_H / 2, EPD_CY + EPD_H / 2,
                    Z_SCREEN_BOT, Z_SCREEN_TOP - 0.06)
    panel.label = "epd_substrate"
    panel.material = plastics.fr4()
    panel.color = "#d8d6ce"

    active = _box_at(-EPD_AA_W / 2, EPD_AA_W / 2,
                     EPD_AA_CY - EPD_AA_H / 2, EPD_AA_CY + EPD_AA_H / 2,
                     Z_SCREEN_TOP - 0.05, Z_SCREEN_TOP)
    active.label = "epd_active_area"
    active.material = plastics.pla()
    active.color = "#f6f5f0"

    y_glass_bot = EPD_CY - EPD_H / 2
    z_top = Z_SCREEN_BOT - 0.15
    z_bot = 6.25
    z_mid = (z_top + z_bot) / 2.0
    r_bend = (z_top - z_bot) / 2.0
    with bd.BuildPart() as bp:
        with bd.BuildSketch(bd.Plane.YZ.offset(FPC_OFFSET_X)):
            with bd.BuildLine():
                bd.Line((y_glass_bot + 1.5, z_top), (y_glass_bot - 0.3, z_top))
                bd.ThreePointArc((y_glass_bot - 0.3, z_top), (y_glass_bot - 0.3 - r_bend, z_mid), (y_glass_bot - 0.3, z_bot))
                bd.Line((y_glass_bot - 0.3, z_bot), (-33.8, z_bot))
                bd.Line((-33.8, z_bot), (-33.8, z_bot + 0.28))
                bd.Line((-33.8, z_bot + 0.28), (y_glass_bot - 0.3, z_bot + 0.28))
                bd.ThreePointArc((y_glass_bot - 0.3, z_bot + 0.28), (y_glass_bot - 0.3 - (r_bend - 0.28), z_mid), (y_glass_bot - 0.3, z_top - 0.28))
                bd.Line((y_glass_bot - 0.3, z_top - 0.28), (y_glass_bot + 1.5, z_top - 0.28))
                bd.Line((y_glass_bot + 1.5, z_top - 0.28), (y_glass_bot + 1.5, z_top))
            bd.make_face()
        bd.extrude(amount=FPC_W / 2, both=True)
    fpc = bp.part.solids()[0]
    fpc.label = "epd_fpc_ribbon"
    fpc.material = plastics.petg()
    fpc.color = "#d98218"

    return bd.Compound(children=[panel, active, fpc], label="eink_panel_42")


def _build_driver_board() -> bd.Compound:
    """Green 24-pin EPD driver board with 2x9 parallel gold tail pads & 3D silkscreen labels."""
    z_pcb0 = DRV_PCB_Z0           # 7.38
    z_pcb1 = z_pcb0 + DRV_PCB_T   # 8.58
    pcb = _box_at(DRV_CX - DRV_W / 2, DRV_CX + DRV_W / 2,
                  DRV_CY - DRV_H / 2, DRV_CY + DRV_H / 2, z_pcb0, z_pcb1)
    pcb.label = "driver_pcb"
    pcb.material = materials.soldermask("green")

    zif = _box_at(DRV_CX - 8.5, DRV_CX + 8.5,
                  DRV_CY - DRV_H / 2 + 1.5, DRV_CY - DRV_H / 2 + 6.5,
                  z_pcb0 - DRV_COMP_H, z_pcb0 - 0.02)
    zif.label = "zif_24pin"
    zif.material = materials.connector_housing("white")

    ind = _box_at(DRV_CX - 2.4, DRV_CX + 2.4, DRV_CY - 2.4, DRV_CY + 2.4,
                  z_pcb0 - DRV_COMP_H, z_pcb0 - 0.02)
    ind.label = "boost_inductor"
    ind.material = materials.mold_compound()

    # 2x9 parallel gold tail pads along TOP edge (PHOTO-VERIFIED: CS2, BUSY, CS, DC, RST, SDA, SCK, 3V3, GND)
    pads = []
    for px in DRV_PAD_XS:
        for py in (DRV_PAD_Y, DRV_PAD_Y2):
            pads.append(_cyl_at(px, py, z_pcb1 + 0.01, z_pcb1 + 0.09, 1.45))
    pad_strip = bd.Compound(children=pads, label="drv_tail_pads_2x9")
    pad_strip.material = materials.enig()

    # Crisp 3D white silkscreen pin labels below Row 2 (clear of spi_gnd at Y=-3.9!)
    drv_names = ["CS2", "BUSY", "CS", "DC", "RST", "SDA", "SCK", "3V3", "GND"]
    label_items = [(nm, px, -7.2, 1.55, 90.0) for nm, px in zip(drv_names, DRV_PAD_XS)]
    label_items.append(("EPD DRV 24P", DRV_CX, -18.5, 2.3, 0.0))
    silk = _silkscreen_labels(label_items, z_pcb1 + 0.02, "drv_pin_labels")

    return bd.Compound(children=[pcb, zif, ind, pad_strip, silk], label="epd_driver_board")


def _build_esp32_c3() -> bd.Compound:
    """ESP32-C3 SuperMini with 16 real castellated gold pads & 3D silkscreen pin labels."""
    z_pcb0 = Z_MID_FLOOR_TOP + 0.15  # 5.15
    z_pcb1 = z_pcb0 + C3_PCB_T       # 6.35
    pcb = _box_at(C3_CX - C3_W / 2, C3_CX + C3_W / 2,
                  C3_CY - C3_H / 2, C3_CY + C3_H / 2, z_pcb0, z_pcb1)
    pcb.label = "c3_pcb"
    pcb.material = materials.soldermask_matte_black()

    chip = bd.Pos(C3_CX - 1.5, C3_CY, z_pcb1 + 0.45) * bd.Rot(0, 0, 45) * bd.Box(5.0, 5.0, 0.85)
    chip.label = "esp32_c3_ic"
    chip.material = materials.mold_compound()

    ant = _box_at(C3_CX - C3_W / 2 + 0.5, C3_CX - C3_W / 2 + 2.5,
                  C3_CY - 2.6, C3_CY + 2.6, z_pcb1 + 0.02, z_pcb1 + 1.2)
    ant.label = "ceramic_antenna_no_pins"
    ant.material = plastics.pla()
    ant.color = "#cc2929"

    usbc = _box_at(C3_CX + C3_W / 2 - 5.5, C3_CX + C3_W / 2 + 1.7,
                   C3_CY - 4.45, C3_CY + 4.45, z_pcb1 + 0.02, z_pcb1 + 2.95)
    usbc.label = "c3_usbc_debug"
    usbc.material = metals.stainless()

    btn1 = _box_at(C3_CX + 2.2, C3_CX + 4.8, C3_CY - 3.6, C3_CY - 1.0, z_pcb1 + 0.02, z_pcb1 + 1.2)
    btn1.label = "c3_btn_boot"
    btn1.material = metals.stainless()
    btn2 = _box_at(C3_CX + 2.2, C3_CX + 4.8, C3_CY + 1.0, C3_CY + 3.6, z_pcb1 + 0.02, z_pcb1 + 1.2)
    btn2.label = "c3_btn_rst"
    btn2.material = metals.stainless()

    # 16 real castellated pads along TOP (Y=+22.12) & BOTTOM (Y=+6.88) long edges
    pads = []
    for px in C3_PAD_XS:
        pads.append(_cyl_at(px, C3_TOP_Y, z_pcb1 + 0.02, z_pcb1 + 0.14, 1.45))
        pads.append(_cyl_at(px, C3_BOT_Y, z_pcb1 + 0.02, z_pcb1 + 0.14, 1.45))
    pad_comp = bd.Compound(children=pads, label="c3_castellated_pads_16p")
    pad_comp.material = materials.enig()

    # Crisp 3D white silkscreen pin labels along TOP & BOTTOM edges (clear of chip/buttons/USB!)
    top_names = ["5", "6", "7", "8", "9", "10", "20", "21"]
    bot_names = ["5V", "G", "3V", "4", "3", "2", "1", "0"]
    c3_labels = [(nm, px, C3_TOP_Y - 1.9, 1.30, 0.0) for nm, px in zip(top_names, C3_PAD_XS)]
    c3_labels += [(nm, px, C3_BOT_Y + 1.9, 1.25, 0.0) for nm, px in zip(bot_names, C3_PAD_XS)]
    silk = _silkscreen_labels(c3_labels, z_pcb1 + 0.02, "c3_pin_labels")

    return bd.Compound(children=[pcb, chip, ant, usbc, btn1, btn2, pad_comp, silk], label="esp32_c3_supermini")


def _build_charger_board() -> bd.Compound:
    """4.2V 1S Charger with 4 tail pads (OUT-, B-, B+, OUT+) & 3D silkscreen pin labels."""
    z_pcb0 = Z_MID_FLOOR_TOP + 0.15  # 5.15
    z_pcb1 = z_pcb0 + CHG_PCB_T      # 6.35
    pcb = _box_at(CHG_CX - CHG_W / 2, CHG_CX + CHG_W / 2,
                  CHG_CY - CHG_H / 2, CHG_CY + CHG_H / 2, z_pcb0, z_pcb1)
    pcb.label = "charger_pcb"
    pcb.material = materials.soldermask("blue")
    pcb.color = "#1e3a5f"

    usbc = _box_at(CHG_CX + CHG_W / 2 - 5.5, CHG_CX + CHG_W / 2 + 1.7,
                   CHG_CY - 4.45, CHG_CY + 4.45, z_pcb1 + 0.02, z_pcb1 + 2.95)
    usbc.label = "charger_usbc"
    usbc.material = metals.stainless()

    ic = _box_at(CHG_CX - 3.3, CHG_CX + 0.5, CHG_CY - 2.4, CHG_CY + 2.4,
                 z_pcb1 + 0.02, z_pcb1 + 1.1)
    ic.label = "charger_ic"
    ic.material = materials.mold_compound()

    pads = [_cyl_at(CHG_PAD_X, py, z_pcb1 + 0.02, z_pcb1 + 0.14, 1.55) for py in CHG_PAD_YS]
    pad_comp = bd.Compound(children=pads, label="charger_tail_pads_4p")
    pad_comp.material = materials.enig()

    chg_names = ["O-", "B-", "B+", "O+"]
    chg_labels = [(nm, CHG_PAD_X + 2.25, py, 1.40, 0.0) for nm, py in zip(chg_names, CHG_PAD_YS)]
    silk = _silkscreen_labels(chg_labels, z_pcb1 + 0.02, "charger_pin_labels")

    return bd.Compound(children=[pcb, usbc, ic, pad_comp, silk], label="charger_4v2_usbc")


def _build_slide_switch() -> bd.Compound:
    z0 = Z_MID_FLOOR_TOP + 0.15
    body = _box_at(SW_CX - SW_W / 2, SW_CX + SW_W / 2,
                   SW_CY - SW_H / 2, SW_CY + SW_H / 2, z0, z0 + SW_T)
    body.label = "switch_body"
    body.material = metals.stainless()

    knob = _box_at(SW_CX + SW_W / 2 + 0.02, OUTER_W / 2 + 0.5,
                   SW_CY - 1.25, SW_CY + 1.25, z0 + 0.8, z0 + SW_T - 0.8)
    knob.label = "switch_knob_trimmed"
    knob.material = materials.mold_compound()

    return bd.Compound(children=[body, knob], label="power_switch_ss12d00")


def _build_sensor() -> bd.Compound:
    if VARIANT == "scd41":
        z_pcb0 = SCD_Z0                     # 0.85
        z_pcb1 = z_pcb0 + SCD_PCB_T         # 2.45
        z_top = z_pcb0 + SCD_TOTAL_T        # 8.76
        pcb = _box_at(SCD_CX - SCD_W / 2, SCD_CX + SCD_W / 2,
                      SCD_CY - SCD_H / 2, SCD_CY + SCD_H / 2, z_pcb0, z_pcb1)
        pcb.label = "scd41_pcb"
        pcb.material = materials.soldermask("blue")
        pcb.color = "#1d4ed8"

        # Silver photoacoustic CO2 metal module on LEFT (-X), leaving RIGHT tail for 4 flat-soldered pads!
        can = _box_at(SCD_CX - 8.8, SCD_CX + 1.3,
                      SCD_CY - 5.05, SCD_CY + 5.05, z_pcb1 + 0.02, z_top)
        can.label = "scd41_metal_can"
        can.material = metals.stainless()
        can.color = "#cbd5e1"

        # 4 flat top-surface solder pads along RIGHT edge (castellated-style flat exit, top->bottom: SDA, SCL, VDD, GND)
        pads = [_box_at(SCD_PAD_X - 0.85, SCD_CX + SCD_W / 2 - 0.15, py - 0.72, py + 0.72, z_pcb1 + 0.02, z_pcb1 + 0.14) for py in SCD_PAD_YS]
        pad_comp = bd.Compound(children=pads, label="scd41_flat_pads_4p")
        pad_comp.material = materials.enig()

        scd_names = ["SDA", "SCL", "VDD", "GND"]
        scd_labels = [(nm, SCD_PAD_X - 3.6, py, 1.55, 0.0) for nm, py in zip(scd_names, SCD_PAD_YS)]
        silk = _silkscreen_labels(scd_labels, z_pcb1 + 0.02, "scd41_pin_labels")

        return bd.Compound(children=[pcb, can, pad_comp, silk], label="sensor_scd41")

    z_pcb0 = Z_MID_FLOOR_TOP + 0.15
    z_pcb1 = z_pcb0 + SHT_T
    pcb = _box_at(SHT_CX - SHT_W / 2, SHT_CX + SHT_W / 2,
                  SHT_CY - SHT_H / 2, SHT_CY + SHT_H / 2, z_pcb0, z_pcb1)
    pcb.label = "sht40_pcb"
    pcb.material = materials.soldermask("purple")

    ic = _box_at(SHT_CX - 1.2, SHT_CX + 1.2, SHT_CY - 1.2, SHT_CY + 1.2,
                 z_pcb0 - 0.85, z_pcb0 - 0.02)
    ic.label = "sht40_ic"
    ic.material = materials.mold_compound()
    return bd.Compound(children=[pcb, ic], label="sensor_sht40")


def _build_battery() -> bd.Compound:
    z0 = Z_BAT_FLOOR + 0.05
    z1 = z0 + BAT_T - 0.05
    pouch = _box_at(BAT_CX - BAT_W / 2, BAT_CX + BAT_W / 2 - 4.2,
                    BAT_CY - BAT_H / 2, BAT_CY + BAT_H / 2, z0, z1)
    pouch.label = "lipo_pouch"
    pouch.material = plastics.pla()
    pouch.color = "#dce5ef"

    pcm = _box_at(BAT_CX + BAT_W / 2 - 4.15, BAT_CX + BAT_W / 2,
                  BAT_CY - BAT_H / 2 + 1.0, BAT_CY + BAT_H / 2 - 1.0, z0 + 0.1, z1 - 0.1)
    pcm.label = "lipo_pcm_kapton"
    pcm.material = plastics.petg()
    pcm.color = "#d49a1a"
    return bd.Compound(children=[pouch, pcm], label="battery_305060_1200mah")


def _build_magnets() -> bd.Compound:
    mags = []
    for idx, (mx, my) in enumerate(MAG_POSITIONS, 1):
        m = _cyl_at(mx, my, Z_MAG_FLOOR + 0.05, Z_MAG_FLOOR + 0.05 + MAG_T, MAG_D)
        m.label = f"magnet_n38_{idx}"
        m.material = metals.stainless()
        m.color = "#b8c2ce"
        mags.append(m)
    return bd.Compound(children=mags, label="magnets_n38")


def _build_screws() -> bd.Compound:
    screws = []
    for idx, (sx, sy) in enumerate(SCREW_POSITIONS, 1):
        head = _cyl_at(sx, sy, Z_SCREW_SEAT - 1.35, Z_SCREW_SEAT - 0.02, 3.6)
        shaft = _cyl_at(sx, sy, Z_SCREW_SEAT - 0.02, Z_SCREW_SEAT + SCREW_SHAFT_LEN - 0.05, 1.65)
        sc = (head + shaft).solids()[0]
        sc.label = f"screw_m2x5_{idx}"
        sc.material = metals.mild_steel()
        sc.color = "#2f343a"
        screws.append(sc)
    return bd.Compound(children=screws, label="screws_m2x5")


# =============================================================================
# 5. EXACT PHYSICAL PAD-TO-PAD 17-WIRE 28AWG HARNESS (ZERO FAKE PINS!)
# =============================================================================

def _get_wire_specs() -> list[tuple[str, str, list[tuple[float, float, float]]]]:
    """
    v3.2 DISTRIBUTED-POWER 17-WIRE 28AWG HARNESS (ONLY 5 stock colors: Red, Black, Blue, Green, Yellow!)
    Every single ESP32-C3 castellated pad takes STRICTLY 1 WIRE (ZERO 2x/3x stacking!):
      - Driver 2x9 parallel pads (PHOTO-VERIFIED): [CS2, BUSY, CS, DC, RST, SDA, SCK, 3V3, GND]
        * Row 1 (+0.75): BUSY/CS/DC/RST/SDA/SCK -> C3, plus 3V3 & GND -> SCD41 (cuts ~85 mm wire!)
        * Row 2 (-1.79): 3V3 -> C3 3V3 (1 wire!), GND -> Charger OUT- (star ground, ~26 mm!)
      - Charger OUT- (large 1.7 mm pad): star ground feeding C3 GND (1 wire on C3!) + Driver GND Row 2
      - SCD41 RIGHT tail: flat horizontal castellated-style exit at Z=3.05 mm (no vertical hole stab!)
    """
    z_drv      = 9.00  # Clears driver Row 1 north of board (Y>=3.3)
    z_drv_row2 = 9.21  # Clears driver PCB top (8.58), pads (8.67) AND glass bottom (9.75)!
    z_lo       = 5.85  # Layer 1 (lower planar wire layer above mid_tray floor Z=5.0)
    z_mid      = 7.30  # Layer 2 (1.45 mm above z_lo -> 0.40 mm air gap)
    z_hi       = 8.70  # Layer 3 (1.40 mm above z_mid, 0.525 mm below EPD glass Z=9.75)

    c3_x_io5, c3_x_io6, c3_x_io7, _io8, _io9, c3_x_io10, c3_x_io20, c3_x_io21 = C3_PAD_XS
    c3_x_5v, c3_x_gnd, c3_x_3v3, c3_x_io4, c3_x_io3, _io2, c3_x_io1, _io0 = C3_PAD_XS
    # PHOTO-VERIFIED Green Driver pin order: CS2, BUSY, CS, DC, RST, SDA, SCK, 3V3, GND
    _cs2, d_busy, d_cs, d_dc, d_rst, d_sda, d_sck, d_3v3, d_gnd = DRV_PAD_XS
    chg_y_outn, chg_y_bn, chg_y_bp, chg_y_outp = CHG_PAD_YS

    y_drv_exit  = 3.45    # Just outside green driver board top edge (+2.75)
    y_c3_top_in = 24.45   # Entering C3 top castellated pad edge (+23.5)
    y_c3_bot_in = 4.60    # Entering C3 bottom castellated pad edge (+5.5)

    # ------------------------------------------------------------------
    # Group A: 8-Wire E-Ink SPI + Distributed Power/Ground
    # Adjacent-safe 5-color coding across ALL 4 boards:
    #   BUSY=Green, CS=Blue, DC=Yellow, RST=Blue, SDA=Green, SCK=Yellow, 3V3=Red, GND=Black
    # ------------------------------------------------------------------
    # A1. Driver Row 2 power/ground + 3 bottom-edge Row 1 signals -> C3 bottom & Charger OUT-
    spi_bot_wires = [
        # Driver GND (Row 2) -> Charger OUT- star ground (short ~26 mm, clears C3 GND completely!)
        ("spi_gnd",  "#1f2937", [(d_gnd, -2.55, z_drv_row2), (d_gnd, -3.9, z_drv_row2), (11.8, -3.9, z_drv_row2), (13.6, chg_y_outn, z_lo), (26.6, chg_y_outn, z_lo)]),
        # Driver 3V3 (Row 2) -> C3 3V3 (STRICTLY 1 wire on C3 3V3!)
        ("spi_3v3",  "#dc2626", [(d_3v3, -0.52, z_drv_row2), (11.8, -0.52, z_drv_row2), (13.6, -0.60, z_lo), (c3_x_3v3, -0.60, z_lo), (c3_x_3v3, y_c3_bot_in, z_lo)]),
        # 3 Bottom-Edge SPI signals (SCK, RST, BUSY)
        ("spi_sck",  "#eab308", [(d_sck,  y_drv_exit, z_drv), (d_sck,  5.4, z_drv), (14.4, 5.4, z_drv), (14.4, 0.75, z_lo), (c3_x_io4, 0.75, z_lo), (c3_x_io4, y_c3_bot_in, z_lo)]),
        ("spi_rst",  "#2563eb", [(d_rst,  y_drv_exit, z_drv), (d_rst,  6.9, z_drv), (15.9, 6.9, z_drv), (15.9, 2.05, z_lo), (c3_x_io3, 2.05, z_lo), (c3_x_io3, y_c3_bot_in, z_lo)]),
        ("spi_busy", "#16a34a", [(d_busy, y_drv_exit, z_drv), (d_busy, 8.4, z_drv), (17.4, 8.4, z_drv), (17.4, 3.30, z_lo), (c3_x_io1, 3.30, z_lo), (c3_x_io1, y_c3_bot_in, z_lo)]),
    ]

    # A2. 3 Top-Edge SPI wires (CS=Blue, DC=Yellow, SDA=Green): pass UNDER rst/busy at z_mid=7.30
    spi_top_wires = [
        ("spi_cs",  "#2563eb", [(d_cs,  y_drv_exit, z_drv), (d_cs,  4.6, z_mid), (d_cs, 10.5, z_mid), (d_cs, 12.0, z_hi), (d_cs, 29.0, z_hi), (c3_x_io7, 29.0, z_hi), (c3_x_io7, y_c3_top_in, z_hi)]),
        ("spi_dc",  "#eab308", [(d_dc,  y_drv_exit, z_drv), (d_dc,  4.6, z_mid), (d_dc, 27.4, z_mid), (24.0, 27.4, z_mid), (26.0, 27.4, z_hi), (c3_x_io10, 27.4, z_hi), (c3_x_io10, y_c3_top_in, z_hi)]),
        ("spi_sda", "#16a34a", [(d_sda, y_drv_exit, z_drv), (d_sda, 4.6, z_mid), (d_sda, 25.8, z_mid), (c3_x_io6, 25.8, z_mid), (c3_x_io6, y_c3_top_in, z_mid)]),
    ]

    # ------------------------------------------------------------------
    # Group B: 4-Wire SCD41 I2C + Local Driver Power/Ground (FLAT HORIZONTAL EXIT!)
    #   SDA/SCL -> C3 TOP IO20/IO21; VDD/GND -> Driver Row 1 3V3/GND (short ~50 mm, 0 detour!)
    # ------------------------------------------------------------------
    if VARIANT == "scd41":
        x_scd_exit = -17.70  # Flat horizontal exit right off the right edge of SCD41 surface pads
        z_scd_flat = SCD_Z0 + SCD_PCB_T + 0.68  # 3.13 mm (cleanly clears 2.59 mm flat gold pads!)
        y_sda, y_scl, y_vdd, y_gnd = SCD_PAD_YS
        i2c_wires = [
            ("i2c_sda", "#16a34a", [(x_scd_exit, y_sda, z_scd_flat), (-15.3, y_sda, z_scd_flat), (-13.0, y_sda, z_lo), (c3_x_io20, y_sda, z_lo), (c3_x_io20, y_c3_top_in, z_lo)]),
            ("i2c_scl", "#eab308", [(x_scd_exit, y_scl, z_scd_flat), (-15.3, y_scl, z_scd_flat), (-13.0, y_scl, z_lo), (c3_x_io21, y_scl, z_lo), (c3_x_io21, y_c3_top_in, z_lo)]),
            ("i2c_3v3", "#dc2626", [(x_scd_exit, y_vdd, z_scd_flat), (-15.3, y_vdd, z_scd_flat), (-13.0, y_vdd, z_lo), (d_3v3, y_vdd, z_lo), (d_3v3, 4.0, z_lo), (d_3v3, 3.3, z_drv)]),
            ("i2c_gnd", "#1f2937", [(x_scd_exit, y_gnd, z_scd_flat), (-15.3, y_gnd, z_scd_flat), (-13.0, y_gnd, z_lo), (1.5, y_gnd, z_lo), (1.5, 22.0, z_lo), (1.5, 19.5, z_mid), (d_gnd, 19.5, z_mid), (d_gnd, 16.0, z_lo), (d_gnd, 4.0, z_lo), (d_gnd, 3.3, z_drv)]),
        ]
    else:
        sx = -23.5
        i2c_wires = [
            ("i2c_sda", "#16a34a", [(sx, 34.0, z_lo), (c3_x_io20, 34.0, z_lo), (c3_x_io20, y_c3_top_in, z_lo)]),
            ("i2c_scl", "#eab308", [(sx, 32.0, z_lo), (c3_x_io21, 32.0, z_lo), (c3_x_io21, y_c3_top_in, z_lo)]),
            ("i2c_3v3", "#dc2626", [(sx, 29.8, z_lo), (d_3v3, 29.8, z_lo), (d_3v3, 4.0, z_lo), (d_3v3, 3.3, z_drv)]),
            ("i2c_gnd", "#1f2937", [(sx, 27.6, z_lo), (d_gnd, 27.6, z_lo), (d_gnd, 4.0, z_lo), (d_gnd, 3.3, z_drv)]),
        ]

    # ------------------------------------------------------------------
    # Group C: 5-Wire Power & Battery (Red = Positive, Black = Negative/GND)
    # ------------------------------------------------------------------
    x_chg_in = 26.6
    pwr_wires = [
        ("bat_pos", "#dc2626", [(17.2, chg_y_bp, 2.6), (20.2, chg_y_bp, 2.6), (20.2, chg_y_bp, z_lo), (x_chg_in, chg_y_bp, z_lo)]),
        ("bat_neg", "#1f2937", [(17.2, chg_y_bn, 2.6), (21.8, chg_y_bn, 2.6), (21.8, chg_y_bn, z_lo), (x_chg_in, chg_y_bn, z_lo)]),
        ("pwr_sw",  "#dc2626", [(x_chg_in, chg_y_outp, z_lo), (24.8, chg_y_outp, z_lo), (24.8, -26.4, z_lo), (37.4, -26.4, z_lo)]),
        ("pwr_5v",  "#dc2626", [(37.4, -24.0, z_mid), (23.0, -24.0, z_mid), (23.0, -4.5, z_mid), (23.0, -1.9, z_hi), (c3_x_5v, -1.9, z_hi), (c3_x_5v, y_c3_bot_in, z_hi)]),
        ("pwr_gnd", "#1f2937", [(x_chg_in, chg_y_outn, z_mid), (24.8, chg_y_outn, z_mid), (24.8, -1.9, z_mid), (c3_x_gnd, -1.9, z_mid), (c3_x_gnd, y_c3_bot_in, z_mid)]),
    ]

    return spi_bot_wires + spi_top_wires + i2c_wires + pwr_wires


def _build_wire_harness() -> tuple[bd.Compound, dict[str, float]]:
    wires = []
    lengths: dict[str, float] = {}
    for name, hex_color, pts in _get_wire_specs():
        w_solid, w_len = _sweep_wire(pts, WIRE_R)
        w_solid.label = f"wire_{name}"
        w_solid.material = plastics.tpu()
        w_solid.color = hex_color
        wires.append(w_solid)
        lengths[name] = round(w_len, 1)
    return bd.Compound(children=wires, label="wire_harness_28awg"), lengths


# =============================================================================
# 6. @model DEFINITIONS
# =============================================================================

@model
def rear_base_print():
    """Caliper-calibrated rear magnetic & battery shell in print orientation (0 support)."""
    return _build_rear_base_assembled()


@model
def mid_tray_print():
    """Caliper-calibrated mid insulating tray in print orientation (0 support)."""
    part = _build_mid_tray_assembled()
    placed = bd.Pos(0, 0, -Z_MID_BOT) * part
    placed.label = f"mid_tray_print_{VARIANT}"
    return placed


@model
def front_bezel_print():
    """Caliper-calibrated ultra-slim front bezel in print orientation (display face on Z=0)."""
    part = _build_front_bezel_assembled()
    placed = bd.Pos(0, 0, Z_FRONT_OUTER) * bd.Rot(180, 0, 0) * part
    placed.label = f"front_bezel_print_{VARIANT}"
    return placed


@model
def eink_dashboard_v3_assembly():
    """Full caliper-calibrated 4.2-inch E-Ink HA Dashboard v3.1 assembly (exact physical pads)."""
    rear = _build_rear_base_assembled()
    mags = _build_magnets()
    bat = _build_battery()
    mid = _build_mid_tray_assembled()
    drv = _build_driver_board()
    c3 = _build_esp32_c3()
    chg = _build_charger_board()
    sw = _build_slide_switch()
    sens = _build_sensor()
    wires, _ = _build_wire_harness()
    epd = _build_eink_panel()
    front = _build_front_bezel_assembled()
    screws = _build_screws()

    asm = bd.Compound(
        children=[rear, mags, bat, mid, drv, c3, chg, sw, sens, wires, epd, front, screws],
        label=f"eink_dashboard_v3_{VARIANT}",
    )

    exp = animation(asm, "explode", duration=4.0)
    exp.translation("screws_m2x5",            by=(0, 0, -34), start=0.2, end=3.2)
    exp.translation("rear_base",              by=(0, 0, -18), start=0.2, end=3.2)
    exp.translation("magnets_n38",            by=(0, 0,   4), start=0.2, end=3.2)
    exp.translation("battery_305060_1200mah", by=(0, 0,   6), start=0.2, end=3.2)
    exp.translation("mid_tray",               by=(0, 0,  28), start=0.2, end=3.2)
    exp.translation("epd_driver_board",       by=(0, 0,  46), start=0.2, end=3.2)
    exp.translation("esp32_c3_supermini",     by=(0, 0,  46), start=0.2, end=3.2)
    exp.translation("charger_4v2_usbc",       by=(0, 0,  46), start=0.2, end=3.2)
    exp.translation("power_switch_ss12d00",   by=(0, 0,  46), start=0.2, end=3.2)
    exp.translation(sens.label,               by=(0, 0,  20 if VARIANT == "scd41" else 46), start=0.2, end=3.2)
    exp.translation("wire_harness_28awg",     by=(0, 0,  60), start=0.2, end=3.2)
    exp.translation("eink_panel_42",          by=(0, 0,  78), start=0.2, end=3.2)
    exp.translation("front_bezel",            by=(0, 0,  96), start=0.2, end=3.2)

    return asm


@model
def eink_dashboard_v3_exploded():
    """Static Z-exploded assembly view for Review Studio & snapshots."""
    def mv(shape, dz):
        s = bd.Pos(0, 0, dz) * shape
        s.label = shape.label
        return s

    sens = _build_sensor()
    wires, _ = _build_wire_harness()
    children = [
        mv(_build_screws(),               -36.0),
        mv(_build_rear_base_assembled(),  -18.0),
        mv(_build_magnets(),                4.0),
        mv(_build_battery(),                6.0),
        mv(_build_mid_tray_assembled(),    30.0),
        mv(_build_driver_board(),          48.0),
        mv(_build_esp32_c3(),              48.0),
        mv(_build_charger_board(),         48.0),
        mv(_build_slide_switch(),          48.0),
        mv(sens,                           20.0 if VARIANT == "scd41" else 48.0),
        mv(wires,                          62.0),
        mv(_build_eink_panel(),            82.0),
        mv(_build_front_bezel_assembled(), 100.0),
    ]
    return bd.Compound(children=children, label=f"eink_dashboard_v3_exploded_{VARIANT}")


@model
def eink_dashboard_v3_internal():
    """Top-open internal layout & exact physical pad-to-pad 28AWG wire harness view."""
    rear = _build_rear_base_assembled()
    mags = _build_magnets()
    bat = _build_battery()
    mid = _build_mid_tray_assembled()
    drv = _build_driver_board()
    c3 = _build_esp32_c3()
    chg = _build_charger_board()
    sw = _build_slide_switch()
    sens = _build_sensor()
    wires, _ = _build_wire_harness()
    return bd.Compound(
        children=[rear, mags, bat, mid, drv, c3, chg, sw, sens, wires],
        label=f"eink_dashboard_v3_internal_{VARIANT}",
    )


if __name__ == "__main__":
    rear_base_print()
    mid_tray_print()
    front_bezel_print()
    eink_dashboard_v3_assembly()
    eink_dashboard_v3_exploded()
    eink_dashboard_v3_internal()
    _, wire_lengths = _build_wire_harness()
    print(f"\n=== v3.2 ({VARIANT.upper()}, REVIEW REFINED) Outer: {OUTER_W} x {OUTER_H} x {Z_FRONT_OUTER} mm ===")
    print("28AWG Exact Pad-to-Pad Routed & Cut Lengths (+12 mm solder strip/slack):")
    for k, v in wire_lengths.items():
        print(f"  {k:10s}: routed {v:5.1f} mm  -> cut {round(v + 12):3d} mm")
