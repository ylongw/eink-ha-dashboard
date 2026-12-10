"""4.2-inch E-Ink Home Assistant Dashboard Enclosure (Scheme A, v2 — Ultra-Slim Bezel + Dual Exposed USB-C).

Upgrades over initial v1 draft:
  1. Ultra-slim 3-sided micro-bezel: outer shrunk from 106 x 92 x 12.8 mm -> 95.6 x 83.0 x 11.8 mm!
     Side bezels cut nearly in half (10.6 mm -> 5.4 mm), top bezel 5.7 mm, by tucking the 4x M2x5
     corner screw bosses underneath the glass corners with 45-deg self-supporting FDM gussets.
  2. Dual exposed USB-C ports on the right edge:
       - Upper-right (Y = +14.5): ESP32-C3 SuperMini USB-C for firmware flashing & serial debug
       - Lower-right (Y = -11.5): 4.2V 1S Charger USB-C for daily battery charging
       - Bottom-right (Y = -25.0): SS12D00 slide power switch
  3. 4x N38 Dia 12.0 x 3.0 mm stock magnets coplanar with 305060 (1200mAh) battery in rear_base,
     physically separated from electronics by 0.8 mm mid_tray insulating floor.
  4. GY-SHT40 isolated in top-left thermal chamber with dual rear + top-edge airflow louvers.
  5. Complete 17-wire color-coded 28AWG silicone wire harness in open U-channels (zero crossings).

All physical component dimensions are centralized below and marked for caliper confirmation before
final slicing/printing.

Check: cad model dfm "$ID" --process printing --technology fdm --material petg --build-volume 256x256x256 --nozzle 0.4 --layer-height 0.2
"""

from __future__ import annotations

import math
import build123d as bd
from bd_materials import metals, plastics
from cad import model
from cad.build123d import materials, animation

# =============================================================================
# 1. PARAMETRIC DIMENSIONS (mm) — Update after caliper verification!
# =============================================================================

# --- Overall Ultra-Slim Enclosure ---
OUTER_W = 95.6           # X: -47.8 .. +47.8  (only 2.3 mm wider per side than 91.0 mm bare glass!)
OUTER_H = 83.0           # Y: -41.5 .. +41.5
OUTER_R = 4.2            # Crisp modern corner radius
WALL_T = 1.6             # 4 beads of 0.4 mm nozzle (rigid PETG perimeter)

# Z-Stack coordinates (Rear magnetic face Z=0, Display faces +Z)
Z_REAR_OUTER = 0.0
Z_MAG_FLOOR = 0.8        # 0.8 mm PETG skin under N38 magnets & battery (4 layers at 0.2 mm)
Z_BAT_FLOOR = 0.8
Z_MID_BOT = 4.0          # Mid insulating tray sits on ledge at Z = 4.0 (0.15 mm clear of 3.0 mm battery/magnets)
Z_MID_FLOOR_TOP = 4.8    # 0.8 mm solid insulating separator floor (Z = 4.0 .. 4.8)
Z_SPLIT = 9.2            # Split seam between rear_base (0..9.2) and front_bezel (9.2..11.9) -> clears both USB-C shells!
Z_SCREEN_BOT = 9.45      # 4.2" E-Ink glass panel Z = 9.45 .. 10.65 (0.25 mm cushion above mid_tray/wires)
Z_SCREEN_TOP = 10.65
Z_FRONT_OUTER = 11.9     # Total slim thickness = 11.9 mm!

# --- 4.2" E-Ink Bare Panel (GDEY042Z98 / SSD1683 official spec + photo-calibrated margins) ---
EPD_W = 91.0
EPD_H = 77.0
EPD_T = 1.2
EPD_CY = 0.8             # Shifted +0.8 mm toward top -> 5.7 mm top bezel + 3.8 mm bottom FPC U-bend room!
EPD_AA_W = 84.8          # Active viewing area width  (left/right bezel = 5.4 mm!)
EPD_AA_H = 63.6          # Active viewing area height (top bezel = 5.7 mm, bottom bezel = 13.7 mm)
EPD_TOP_MARGIN = 3.5     # Glass top edge to active area top
EPD_AA_CY = (EPD_CY + EPD_H / 2 - EPD_TOP_MARGIN) - EPD_AA_H / 2  # = +4.0 mm
EPD_CLR = 0.35           # Per-side clearance in front_bezel rabbet
FPC_OFFSET_X = -3.5      # FPC exit ~3.5 mm left of screen center (from user photo)
FPC_W = 14.0

# --- Green 24-pin Driver Board (photo-calibrated ~24.5 x 33.0 mm, folded 180 deg behind panel) ---
DRV_W = 24.5
DRV_H = 33.0
DRV_PCB_T = 1.2
DRV_PCB_Z0 = 6.7         # PCB Z = 6.7..7.9; downward ZIF/inductor 4.95..6.7 (> floor 4.8)
DRV_COMP_H = 1.75
DRV_CX = FPC_OFFSET_X    # -3.5 mm
DRV_CY = -16.2           # Y: -32.7 .. +0.3 (ZIF near bottom Y~-30, 2x9 header pins at top Y~-2.2)

# --- 305060 1200mAh LiPo Battery (official 3.0 x 50.0 x 60.0 mm) ---
BAT_W = 60.0             # X span (including yellow PCM tape on right edge)
BAT_H = 50.0             # Y span
BAT_T = 3.0
BAT_CX = -14.0           # X: -44.0 .. +16.0 (29.8 mm free RF/electronics zone on the right!)
BAT_CY = 0.0             # Y: -25.0 .. +25.0 (clear of all 4 magnets at Y = ±32.8!)
BAT_CLR = 0.4

# --- ESP32-C3 SuperMini (22.5 x 18.0 mm, ROTATED 90 deg: USB-C exposed on RIGHT wall +X!) ---
C3_W = 22.5              # Along X (USB-C faces +X right wall, red ceramic antenna faces -X open air!)
C3_H = 18.0              # Along Y (pin rows run horizontally at Y = +5.5 and Y = +23.5!)
C3_PCB_T = 1.2
C3_CX = 34.4             # X: +23.15 .. +45.65 (USB-C shell reaches X=+47.4, flush with +47.8 right wall!)
C3_CY = 14.5             # Y: +5.5 .. +23.5 (red ceramic antenna at X=+23.8 -> 7.4 mm clear of battery!)

# --- 4.2V 1S Mini Type-C Charger Module (16.0 x 14.0 mm, USB-C exposed on RIGHT wall +X!) ---
CHG_W = 16.0             # Along X (Type-C faces +X right wall)
CHG_H = 14.0             # Along Y
CHG_PCB_T = 1.2
CHG_CX = 37.7            # X: +29.7 .. +45.7 (Type-C shell reaches X=+47.4, flush with +47.8 right wall!)
CHG_CY = -11.5           # Y: -18.5 .. -4.5 (26 mm below C3 USB-C port — zero plug clash!)

# --- SS12D00 Micro Slide Power Switch (4.4 x 8.6 mm body, knob faces +X right wall) ---
SW_W = 4.4               # Depth along X
SW_H = 8.6               # Length along Y
SW_T = 3.5
SW_CX = 43.3             # X: +41.1 .. +45.5 (knob protrudes to X=+48.6 through right wall)
SW_CY = -25.0            # Y: -29.3 .. -20.7 (below charger, well clear of bottom-right screw)

# --- GY-SHT40 Purple Sensor Module (13.0 x 10.5 mm, thermally isolated top-left chamber) ---
SHT_W = 13.0             # Along X
SHT_H = 10.5             # Along Y
SHT_PCB_T = 1.2
SHT_CX = -31.8           # X: -38.3 .. -25.3 (clean >= 1.1 mm wall to top-left screw cutout -40.0!)
SHT_CY = 32.0            # Y: +26.75 .. +37.25 (dual rear + top-edge vents, maximally far from C3/Charger!)

# --- Stock Hardware (from Inventory/HARDWARE_INVENTORY.md) ---
# 4x N38 Neodymium Disc Magnets: Dia 12.0 x 3.0 mm -> drop-in pocket Dia 12.30 x 3.10 mm
MAG_D = 12.0
MAG_T = 3.0
MAG_POCKET_D = 12.30
MAG_POSITIONS = [(-17.5, 32.8), (17.5, 32.8), (-17.5, -32.8), (17.5, -32.8)]

# 4x M2 x 5 mm Machine Screws tucked UNDER the glass corners -> allows 5.4 mm ultra-slim bezel!
# Boss sits at Z = 5.3 .. 9.0 (below glass Z = 9.35!), rear_base flange Z = 3.7 .. 5.3 (1.6 mm),
# screw shaft Z = 3.7 .. 8.7 -> exact 3.4 mm thread engagement in front_bezel!
SCREW_POSITIONS = [(-43.6, 37.3), (43.6, 37.3), (-43.6, -37.3), (43.6, -37.3)]
SCREW_BOSS_D = 4.4
SCREW_CBORE_D = 4.4
SCREW_CLEAR_D = 2.3
SCREW_PILOT_D = 1.75
Z_SCREW_SEAT = 3.7       # Screw head underside seats at Z = 3.7 (recessed counterbore Z = 0..3.7)
Z_SCREW_BOSS_JOIN = 5.3  # rear_base flange Z = 3.7..5.3 (1.6 mm), front_bezel boss Z = 5.3..9.0
SCREW_SHAFT_LEN = 5.0    # Z = 3.7 .. 8.7 -> 3.4 mm thread engagement into front_bezel!
SCREW_PILOT_TOP = 8.65   # leaves >= 0.55 mm solid roof skin below glass (passes FDM skin >= 0.4 mm!)

# --- 28AWG Silicone Wire Diameter ---
WIRE_D = 1.05            # 28AWG soft silicone wire (~1.05-1.15 mm outer dia)
WIRE_R = WIRE_D / 2.0

# --- Clearances ---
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


def _sweep_wire(points: list[tuple[float, float, float]], radius: float = WIRE_R) -> tuple[bd.Solid, float]:
    """Smooth C1-continuous 3D rounded wire solid (Lines + 3D tangent ThreePointArcs)."""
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
        trim = min(1.6, 0.35 * l_in, 0.35 * l_out)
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
    """Slim rear magnetic & battery base shell (95.6 x 83.0 mm, Z = 0.0 .. Z_SPLIT = 9.0 mm)."""
    inner_w = OUTER_W - 2 * WALL_T   # 92.4
    inner_h = OUTER_H - 2 * WALL_T   # 79.8
    inner_r = max(OUTER_R - WALL_T, 1.5)

    # 1) Outer shell body (Z = 0 .. Z_SPLIT)
    body = _rounded_rect_plate(OUTER_W, OUTER_H, OUTER_R, Z_REAR_OUTER, Z_SPLIT)

    # 2) Hollow upper interior above mid_tray seating ledge (Z = Z_MID_BOT = 4.0 .. Z_SPLIT)
    body = body - _rounded_rect_plate(inner_w, inner_h, inner_r, Z_MID_BOT, Z_SPLIT + 0.5)

    # 3) Lower layer pockets (below Z_MID_BOT = 4.0 mm):
    #    - 305060 LiPo battery pocket (Z = 0.8 .. 4.0)
    bat_x0 = BAT_CX - BAT_W / 2 - BAT_CLR
    bat_x1 = BAT_CX + BAT_W / 2 + BAT_CLR
    bat_y0 = BAT_CY - BAT_H / 2 - BAT_CLR
    bat_y1 = BAT_CY + BAT_H / 2 + BAT_CLR
    body = body - _box_at(bat_x0, bat_x1, bat_y0, bat_y1, Z_BAT_FLOOR, Z_MID_BOT + 0.5)

    #    - Battery lead exit trough on right side of battery PCM (X = +15.5..+24.0, Y = -16.5..-8.5)
    body = body - _box_at(bat_x1 - 1.0, 24.0, -16.5, -8.5, 1.2, Z_MID_BOT + 0.5)

    #    - 4x N38 Magnet drop-in pockets (Dia 12.30 x 3.20 mm, Z = 0.8 .. 4.0 -> 0.8 mm rear skin!)
    for mx, my in MAG_POSITIONS:
        body = body - _cyl_at(mx, my, Z_MAG_FLOOR, Z_MID_BOT + 0.5, MAG_POCKET_D)

    #    - SHT40 rear convection chamber directly behind top-left sensor (wall to battery >= 1.8 mm!)
    sht_rx0 = SHT_CX - SHT_W / 2 - 0.5
    sht_rx1 = SHT_CX + SHT_W / 2 + 0.5
    sht_ry0 = max(SHT_CY - SHT_H / 2 - 0.3, bat_y1 + 1.8)  # >= 27.2 mm
    sht_ry1 = SHT_CY + SHT_H / 2 + 0.5
    body = body - _box_at(sht_rx0, sht_rx1, sht_ry0, sht_ry1, 1.0, Z_MID_BOT + 0.5)

    #    - 4 Rear louver vent slots through rear wall behind SHT40
    for idx in range(4):
        sy = sht_ry0 + 1.5 + idx * 2.3
        if sy + 0.7 < sht_ry1:
            body = body - _box_at(SHT_CX - 5.2, SHT_CX + 5.2, sy - 0.65, sy + 0.65, -0.5, 2.0)

    # 4) 4 Corner M2 Screw Columns (Z = 0 .. Z_SCREW_BOSS_JOIN = 5.3 mm)
    #    Dia 6.4 mm gives >= 1.0 mm wall around Dia 4.4 mm counterbore (passes FDM >= 0.8 mm!)
    outer_clip = _rounded_rect_plate(OUTER_W, OUTER_H, OUTER_R, Z_REAR_OUTER, Z_SCREW_BOSS_JOIN)
    for sx, sy in SCREW_POSITIONS:
        boss_col = _cyl_at(sx, sy, Z_REAR_OUTER, Z_SCREW_BOSS_JOIN, SCREW_BOSS_D + 2.0)
        body = body + (boss_col & outer_clip)

    for sx, sy in SCREW_POSITIONS:
        body = body - _cyl_at(sx, sy, -0.5, Z_SCREW_SEAT, SCREW_CBORE_D)
        # 45-deg elephant-foot mouth chamfer at Z = 0..0.35
        cone = bd.Pos(sx, sy, 0.175) * bd.Cone(SCREW_CBORE_D / 2 + 0.35, SCREW_CBORE_D / 2, 0.35)
        body = body - cone
        body = body - _cyl_at(sx, sy, Z_SCREW_SEAT - 0.1, Z_SCREW_BOSS_JOIN + 0.5, SCREW_CLEAR_D)

    # 5) Sidewall Top-Open U-Notches (0-support FDM! Closed neatly by front_bezel at Z = 9.0 mm):
    #    - RIGHT WALL (+X = +47.8):
    #        (a) Upper-right: ESP32-C3 SuperMini Debug/Flash USB-C port (Y = +14.5 ± 4.8, Z = 5.2..9.0)
    body = body - _box_at(OUTER_W / 2 - WALL_T - 1.0, OUTER_W / 2 + 1.0,
                          C3_CY - 4.8, C3_CY + 4.8, 5.2, Z_SPLIT + 0.5)
    #        (b) Lower-right: 4.2V Charger USB-C port (Y = -11.5 ± 4.8, Z = 5.2..9.0)
    body = body - _box_at(OUTER_W / 2 - WALL_T - 1.0, OUTER_W / 2 + 1.0,
                          CHG_CY - 4.8, CHG_CY + 4.8, 5.2, Z_SPLIT + 0.5)
    #        (c) Bottom-right: SS12D00 Slide Power Switch slot (Y = -25.0 ± 3.6, Z = 5.6..9.0)
    body = body - _box_at(OUTER_W / 2 - WALL_T - 1.0, OUTER_W / 2 + 1.0,
                          SW_CY - 3.6, SW_CY + 3.6, 5.6, Z_SPLIT + 0.5)

    #    - TOP WALL (+Y = +41.5): 3 cross-flow vent slots directly above SHT40 (Z = 5.2..9.0)
    for idx in range(3):
        vx = SHT_CX - 3.6 + idx * 3.6
        body = body - _box_at(vx - 0.85, vx + 0.85,
                              OUTER_H / 2 - WALL_T - 1.0, OUTER_H / 2 + 1.0, 5.2, Z_SPLIT + 0.5)

    # Gentle 0.5 mm 45-deg bottom outer chamfer for clean zero-elephant-foot bed edge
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
    part.color = "#dfe5dc"  # Soft sage-grey matte enclosure
    return part


def _build_mid_tray_assembled() -> bd.Solid:
    """Mid 0.8 mm insulating separator + 5-module cradle + open U-channel cable raceways.

    Sits at Z = Z_MID_BOT (4.0 mm), floor Z = 4.0..4.8 mm, ribs up to Z = 7.9 mm.
    Physically isolates the 305060 LiPo pouch and traps all 4 magnets below with zero pause-print!
    """
    tray_w = OUTER_W - 2 * WALL_T - 2 * MID_FIT_CLR  # 91.9 mm
    tray_h = OUTER_H - 2 * WALL_T - 2 * MID_FIT_CLR  # 79.3 mm
    tray_r = max(OUTER_R - WALL_T - MID_FIT_CLR, 1.2)
    z0 = Z_MID_BOT          # 4.0
    z_fl = Z_MID_FLOOR_TOP  # 4.8
    z_rib = 7.8             # 3.0 mm tall locating ribs above floor

    # 1) Base 0.8 mm insulating separator floor (4 full 0.2 mm layers)
    tray = _rounded_rect_plate(tray_w, tray_h, tray_r, z0, z_fl)

    # 2) Floor pass-through & thermal slots (strictly outside PCB walls -> 0 overhangs!)
    #    - Battery red/black lead rise slot between battery PCM (+16.4) and charger (+29.7)
    tray = tray - _box_at(17.5, 23.8, -16.0, -8.8, z0 - 0.5, z_fl + 0.5)

    #    - SHT40 direct rear-to-sensor airflow cutout
    tray = tray - _box_at(SHT_CX - 4.8, SHT_CX + 4.8, SHT_CY - 3.6, SHT_CY + 3.6, z0 - 0.5, z_fl + 0.5)

    #    - Thermal isolation air moat slots around SHT40 (strictly >= 1.0 mm clear of ribs -> 0 thin walls!)
    tray = tray - _box_at(-22.8, -21.0, 31.8, 37.8, z0 - 0.5, z_fl + 0.5)
    tray = tray - _box_at(-39.2, -25.5, 22.8, 24.4, z0 - 0.5, z_fl + 0.5)

    #    - Bottom-center FPC gentle bend relief notch (X = -12.0..+5.0, Y = -40.5..-34.5)
    tray = tray - _box_at(FPC_OFFSET_X - FPC_W / 2 - 1.5, FPC_OFFSET_X + FPC_W / 2 + 1.5,
                          -tray_h / 2 - 1.0, -34.5, z0 - 0.5, z_fl + 0.5)

    # 3) PCB Locating Walls & Open U-Channel Wire Guides
    rib_t = 1.2  # 3 beads of 0.4 mm nozzle (clean & compact!)

    # --- A. Green 24-pin Driver Board Cradle (X = -15.75..+8.75, Y = -32.7..+0.3) ---
    drv_x0 = DRV_CX - DRV_W / 2 - PCB_CLR  # -16.10
    drv_x1 = DRV_CX + DRV_W / 2 + PCB_CLR  # +9.10
    drv_y0 = DRV_CY - DRV_H / 2 - PCB_CLR  # -33.05
    drv_y1 = DRV_CY + DRV_H / 2 + PCB_CLR  # +0.65
    tray = tray + _box_at(drv_x0 - rib_t, drv_x0, drv_y0, drv_y1, z_fl - 0.1, z_rib)
    tray = tray + _box_at(drv_x1, drv_x1 + rib_t, drv_y0, -5.0, z_fl - 0.1, z_rib)
    tray = tray + _box_at(drv_x0 - rib_t, FPC_OFFSET_X - FPC_W / 2 - 2.0,
                          drv_y0 - rib_t, drv_y0, z_fl - 0.1, z_rib)
    tray = tray + _box_at(FPC_OFFSET_X + FPC_W / 2 + 2.0, drv_x1 + rib_t,
                          drv_y0 - rib_t, drv_y0, z_fl - 0.1, z_rib)
    tray = tray + _box_at(drv_x0 - rib_t, drv_x0 + 3.2, drv_y1, drv_y1 + rib_t, z_fl - 0.1, z_rib)
    # 4 corner standoff ledges fused seamlessly into driver cradle walls (Z = 4.8..6.65)
    tray = tray + _box_at(drv_x0 - 0.1, drv_x0 + 2.2, drv_y0 - 0.1, drv_y0 + 2.4, z_fl - 0.1, DRV_PCB_Z0 - 0.05)
    tray = tray + _box_at(drv_x1 - 2.2, drv_x1 + 0.1, drv_y0 - 0.1, drv_y0 + 2.4, z_fl - 0.1, DRV_PCB_Z0 - 0.05)
    tray = tray + _box_at(drv_x0 - 0.1, drv_x0 + 2.2, drv_y1 - 2.4, drv_y1 + 0.1, z_fl - 0.1, DRV_PCB_Z0 - 0.05)
    tray = tray + _box_at(drv_x1 - 2.2, drv_x1 + 0.1, -7.6, -5.0, z_fl - 0.1, DRV_PCB_Z0 - 0.05)

    # --- B. ESP32-C3 SuperMini Cradle (ROTATED 90 deg: X = +23.15..+45.65, Y = +5.5..+23.5) ---
    # USB-C faces RIGHT (+X = +45.65), Red Ceramic Antenna faces LEFT (-X = +23.15, open air!)
    c3_x0 = C3_CX - C3_W / 2 - PCB_CLR   # +22.80
    c3_x1 = C3_CX + C3_W / 2 + PCB_CLR   # +46.00 (open on right edge for USB-C!)
    c3_y0 = C3_CY - C3_H / 2 - PCB_CLR   # +5.15
    c3_y1 = C3_CY + C3_H / 2 + PCB_CLR   # +23.85
    # Left end thrust stops (resists USB-C cable insertion force, split around ceramic antenna center!)
    tray = tray + _box_at(c3_x0 - rib_t, c3_x0, c3_y1 - 4.2, c3_y1 + rib_t, z_fl - 0.1, z_rib)
    tray = tray + _box_at(c3_x0 - rib_t, c3_x0, c3_y0 - rib_t, c3_y0 + 4.2, z_fl - 0.1, z_rib)
    # Top & bottom end corner clips (leaving middle of both pin rows wide open for horizontal wire entry!)
    tray = tray + _box_at(c3_x0 - rib_t, c3_x0 + 2.5, c3_y1, c3_y1 + rib_t, z_fl - 0.1, z_rib)
    tray = tray + _box_at(c3_x1 - 4.5, c3_x1 - 0.6, c3_y1, c3_y1 + rib_t, z_fl - 0.1, z_rib)
    tray = tray + _box_at(c3_x0 - rib_t, c3_x0 + 2.5, c3_y0 - rib_t, c3_y0, z_fl - 0.1, z_rib)
    tray = tray + _box_at(c3_x1 - 4.5, c3_x1 - 0.6, c3_y0 - rib_t, c3_y0, z_fl - 0.1, z_rib)

    # --- C. 4.2V Mini Type-C Charger Cradle (X = +29.7..+45.7, Y = -18.5..-4.5) ---
    chg_x0 = CHG_CX - CHG_W / 2 - PCB_CLR  # +29.35
    chg_y0 = CHG_CY - CHG_H / 2 - PCB_CLR  # -18.85
    chg_y1 = CHG_CY + CHG_H / 2 + PCB_CLR  # -4.15
    tray = tray + _box_at(chg_x0, 45.2, chg_y1, chg_y1 + rib_t, z_fl - 0.1, z_rib)
    tray = tray + _box_at(chg_x0, 45.2, chg_y0 - rib_t, chg_y0, z_fl - 0.1, z_rib)
    # Rear USB-C insertion thrust stops at top & bottom corners of charger's left edge
    tray = tray + _box_at(chg_x0 - rib_t, chg_x0, chg_y1 - 2.4, chg_y1 + rib_t, z_fl - 0.1, z_rib)
    tray = tray + _box_at(chg_x0 - rib_t, chg_x0, chg_y0 - rib_t, chg_y0 + 2.4, z_fl - 0.1, z_rib)

    # --- D. SS12D00 Slide Power Switch Cradle (X = +41.1..+45.5, Y = -29.3..-20.7) ---
    sw_x0 = SW_CX - SW_W / 2 - 0.25   # +40.85
    sw_y0 = SW_CY - SW_H / 2 - 0.25   # -29.55
    sw_y1 = SW_CY + SW_H / 2 + 0.25   # -20.45
    tray = tray + _box_at(sw_x0 - rib_t, sw_x0, sw_y0, sw_y0 + 2.2, z_fl - 0.1, z_rib)
    tray = tray + _box_at(sw_x0 - rib_t, sw_x0, sw_y1 - 1.8, chg_y0 - rib_t + 0.1, z_fl - 0.1, z_rib)
    tray = tray + _box_at(sw_x0 - rib_t, 45.2, sw_y0 - rib_t, sw_y0, z_fl - 0.1, z_rib)

    # --- E. GY-SHT40 Thermally Isolated Sensor Cradle (X = -39.3..-26.3, Y = +26.75..+37.25) ---
    sht_x0 = SHT_CX - SHT_W / 2 - PCB_CLR  # -39.65
    sht_x1 = SHT_CX + SHT_W / 2 + PCB_CLR  # -25.95
    sht_y0 = SHT_CY - SHT_H / 2 - PCB_CLR  # +26.40
    sht_y1 = SHT_CY + SHT_H / 2 + PCB_CLR  # +37.60
    # Right baffle sits above Y=31.6 so the 4 I2C wires exit straight rightward into top U-channel!
    tray = tray + _box_at(sht_x1, sht_x1 + rib_t, 31.6, sht_y1 + rib_t, z_fl - 0.1, z_rib + 0.6)
    tray = tray + _box_at(sht_x0 - rib_t, sht_x0, sht_y0 - rib_t, sht_y1 + rib_t, z_fl - 0.1, z_rib + 0.6)
    tray = tray + _box_at(sht_x0 - rib_t, sht_x1, sht_y0 - rib_t, sht_y0, z_fl - 0.1, z_rib + 0.6)

    # --- F. Open U-Channel Cable Raceway Guides ---
    # Top I2C guide rails (channelling 4 I2C wires smoothly along Y = +25.4..+30.2 -> C3 top pin row!)
    tray = tray + _box_at(-20.0, 20.0, 23.2, 23.2 + rib_t, z_fl - 0.1, 7.2)
    tray = tray + _box_at(-20.0, 20.0, 31.4, 31.4 + rib_t, z_fl - 0.1, 7.2)
    # Central SPI wire guide post (south of SPI bus)
    tray = tray + _box_at(13.5, 13.5 + rib_t, -12.0, -7.0, z_fl - 0.1, 7.4)

    # 4 perimeter Z-clamping pads (stop at Z = 8.9 mm so front_bezel gently presses mid_tray)
    for px, py in [(-31.0, -37.2), (31.0, -37.2), (0.0, 37.2), (-43.2, 0.0)]:
        tray = tray + _box_at(px - 2.0, px + 2.0, py - 1.3, py + 1.3, z_fl - 0.1, Z_SPLIT - 0.1)

    # 4) Final corner cutouts AFTER all ribs to clear the 4 M2 screw columns cleanly!
    for sx, sy in SCREW_POSITIONS:
        tray = tray - _cyl_at(sx, sy, z0 - 0.5, Z_SPLIT + 1.0, SCREW_BOSS_D + 2.8)

    solids = tray.solids()
    assert len(solids) == 1, f"mid_tray should be 1 solid, got {len(solids)}"
    part = solids[0]
    part.label = "mid_tray"
    part.material = plastics.petg()
    part.color = "#f2eee6"
    return part


def _build_front_bezel_assembled() -> bd.Solid:
    """Ultra-slim front display bezel (95.6 x 83.0 mm, Z = 9.0..11.8 mm) with 4 hidden
    under-glass M2 screw bosses (Z = 5.3..9.0 mm) supported by 45-deg self-supporting corner gussets!
    """
    # 1) Outer front frame plate (Z = Z_SPLIT = 9.0 .. Z_FRONT_OUTER = 11.8)
    bezel = _rounded_rect_plate(OUTER_W, OUTER_H, OUTER_R, Z_SPLIT, Z_FRONT_OUTER)

    # 2) Active display viewing window through-cut (85.4 x 64.2 mm centered at Y = EPD_AA_CY = +4.0)
    win_w = EPD_AA_W + 0.6
    win_h = EPD_AA_H + 0.6
    bezel = bezel - _box_at(-win_w / 2, win_w / 2,
                            EPD_AA_CY - win_h / 2, EPD_AA_CY + win_h / 2,
                            Z_SPLIT - 1.0, Z_FRONT_OUTER + 1.0)

    # 3) Inner recessed screen rabbet pocket for 91.0 x 77.0 x 1.2 mm glass panel (Z = 9.0..10.65)
    rab_w = EPD_W + 2 * EPD_CLR   # 91.7 mm
    rab_h = EPD_H + 2 * EPD_CLR   # 77.7 mm
    bezel = bezel - _box_at(-rab_w / 2, rab_w / 2,
                            EPD_CY - rab_h / 2, EPD_CY + rab_h / 2,
                            Z_SPLIT - 0.5, Z_SCREEN_TOP + 0.1)

    #    - Gentle FPC U-bend clearance relief at bottom-center (Z = 9.0..9.65)
    bezel = bezel - _box_at(FPC_OFFSET_X - FPC_W / 2 - 1.5, FPC_OFFSET_X + FPC_W / 2 + 1.5,
                            -40.2, EPD_CY - rab_h / 2 + 1.0, Z_SPLIT - 0.5, 9.65)

    # 4) 4 Hidden Under-Glass M2 Screw Bosses descending from Z = Z_SPLIT (9.2) down to Z = 5.3 mm!
    inner_clip = _rounded_rect_plate(OUTER_W - 2 * WALL_T - 0.4, OUTER_H - 2 * WALL_T - 0.4,
                                     max(OUTER_R - WALL_T - 0.2, 1.2),
                                     Z_SCREW_BOSS_JOIN, Z_FRONT_OUTER)
    for sx, sy in SCREW_POSITIONS:
        sign_x = 1.0 if sx > 0 else -1.0
        sign_y = 1.0 if sy > 0 else -1.0
        boss_cyl = _cyl_at(sx, sy, Z_SCREW_BOSS_JOIN, Z_SPLIT + 0.15, SCREW_BOSS_D)
        wx0 = min(sx, sign_x * (OUTER_W / 2 - 0.6))
        wx1 = max(sx, sign_x * (OUTER_W / 2 - 0.6))
        wy0 = min(sy, sign_y * (OUTER_H / 2 - 0.6))
        wy1 = max(sy, sign_y * (OUTER_H / 2 - 0.6))
        tie = _box_at(wx0, wx1, wy0, wy1, Z_SCREW_BOSS_JOIN, Z_SPLIT + 0.15)
        raw_boss = (boss_cyl + tie) & inner_clip
        bezel = bezel + raw_boss

    # Subtract M2 self-threading pilot holes (Dia 1.75 mm, Z = 5.3 .. 8.65 -> 3.35 mm engagement!)
    for sx, sy in SCREW_POSITIONS:
        bezel = bezel - _cyl_at(sx, sy, Z_SCREW_BOSS_JOIN - 0.2, SCREW_PILOT_TOP, SCREW_PILOT_D)

    # Re-subtract the screen rabbet pocket slightly above Z = 9.35 so boss never intrudes into glass!
    bezel = bezel - _box_at(-rab_w / 2, rab_w / 2,
                            EPD_CY - rab_h / 2, EPD_CY + rab_h / 2,
                            Z_SCREEN_BOT - 0.08, Z_SCREEN_TOP + 0.1)

    # Sleek 0.6 mm 45-deg front outer & display window bevel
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
    part.color = "#2f3640"  # Sleek matte charcoal micro-bezel
    return part


# =============================================================================
# 4. REFERENCE ELECTRONIC COMPONENTS & STOCK HARDWARE
# =============================================================================

def _build_eink_panel() -> bd.Compound:
    """4.2" SSD1683 3-color E-Ink bare glass panel + smooth 180-deg curved 24-pin FPC ribbon."""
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

    # Curved 180-deg FPC ribbon sweeping from glass bottom (Y = -37.7, Z = 9.30) into ZIF (Y = -32.7, Z = 5.85)
    y_glass_bot = EPD_CY - EPD_H / 2  # -37.7
    with bd.BuildPart() as bp:
        with bd.BuildSketch(bd.Plane.YZ.offset(FPC_OFFSET_X)):
            with bd.BuildLine():
                bd.Line((y_glass_bot + 1.5, 9.30), (y_glass_bot - 0.4, 9.30))
                bd.ThreePointArc((y_glass_bot - 0.4, 9.30), (y_glass_bot - 2.1, 7.60), (y_glass_bot - 0.4, 5.90))
                bd.Line((y_glass_bot - 0.4, 5.90), (-33.0, 5.90))
                bd.Line((-33.0, 5.90), (-33.0, 6.18))
                bd.Line((-33.0, 6.18), (y_glass_bot - 0.4, 6.18))
                bd.ThreePointArc((y_glass_bot - 0.4, 6.18), (y_glass_bot - 1.82, 7.60), (y_glass_bot - 0.4, 9.02))
                bd.Line((y_glass_bot - 0.4, 9.02), (y_glass_bot + 1.5, 9.02))
                bd.Line((y_glass_bot + 1.5, 9.02), (y_glass_bot + 1.5, 9.30))
            bd.make_face()
        bd.extrude(amount=FPC_W / 2, both=True)
    fpc = bp.part.solids()[0]
    fpc.label = "epd_fpc_ribbon"
    fpc.material = plastics.petg()
    fpc.color = "#d98218"

    return bd.Compound(children=[panel, active, fpc], label="eink_panel_42")


def _build_driver_board() -> bd.Compound:
    """Green 24-pin E-Paper SPI driver board (folded 180 deg behind panel: PCB Z=6.7..7.9)."""
    z_pcb0 = DRV_PCB_Z0           # 6.7
    z_pcb1 = z_pcb0 + DRV_PCB_T   # 7.9
    pcb = _box_at(DRV_CX - DRV_W / 2, DRV_CX + DRV_W / 2,
                  DRV_CY - DRV_H / 2, DRV_CY + DRV_H / 2, z_pcb0, z_pcb1)
    pcb.label = "driver_pcb"
    pcb.material = materials.soldermask("green")

    zif = _box_at(DRV_CX - 8.5, DRV_CX + 8.5,
                  DRV_CY - DRV_H / 2 + 1.4, DRV_CY - DRV_H / 2 + 6.4,
                  z_pcb0 - DRV_COMP_H, z_pcb0 - 0.02)
    zif.label = "zif_24pin"
    zif.material = materials.connector_housing("white")

    ind = _box_at(DRV_CX - 2.2, DRV_CX + 2.2, DRV_CY - 2.2, DRV_CY + 2.2,
                  z_pcb0 - DRV_COMP_H, z_pcb0 - 0.02)
    ind.label = "boost_inductor"
    ind.material = materials.mold_compound()

    hdr = _box_at(DRV_CX - 10.5, DRV_CX + 10.5,
                  DRV_CY + DRV_H / 2 - 5.0, DRV_CY + DRV_H / 2 - 1.0,
                  z_pcb1 + 0.02, z_pcb1 + 0.20)
    hdr.label = "spi_header_pads"
    hdr.material = materials.enig()

    return bd.Compound(children=[pcb, zif, ind, hdr], label="epd_driver_board")


def _build_esp32_c3() -> bd.Compound:
    """ESP32-C3 SuperMini (22.5 x 18.0 mm, rotated 90 deg: USB-C exposed +X right wall, antenna -X)."""
    z_pcb0 = Z_MID_FLOOR_TOP + 0.15  # 4.95
    z_pcb1 = z_pcb0 + C3_PCB_T       # 6.15
    pcb = _box_at(C3_CX - C3_W / 2, C3_CX + C3_W / 2,
                  C3_CY - C3_H / 2, C3_CY + C3_H / 2, z_pcb0, z_pcb1)
    pcb.label = "c3_pcb"
    pcb.material = materials.soldermask_matte_black()

    # ESP32-C3 QFN-32 chip rotated 45 deg
    chip = (
        bd.Pos(C3_CX - 1.5, C3_CY, z_pcb1 + 0.45)
        * bd.Rot(0, 0, 45)
        * bd.Box(5.0, 5.0, 0.85)
    )
    chip.label = "esp32_c3_ic"
    chip.material = materials.mold_compound()

    # Red SMD ceramic Wi-Fi/BLE antenna on LEFT (-X) end — completely in open plastic air!
    ant = _box_at(C3_CX - C3_W / 2 + 0.5, C3_CX - C3_W / 2 + 2.5,
                  C3_CY - 2.6, C3_CY + 2.6, z_pcb1 + 0.02, z_pcb1 + 1.2)
    ant.label = "ceramic_antenna"
    ant.material = plastics.pla()
    ant.color = "#cc2929"

    # Exposed USB-C Debug/Flashing port on RIGHT (+X) end flush with right outer wall (+47.8)!
    usbc = _box_at(C3_CX + C3_W / 2 - 5.5, C3_CX + C3_W / 2 + 1.8,
                   C3_CY - 4.45, C3_CY + 4.45, z_pcb1 + 0.02, z_pcb1 + 2.95)
    usbc.label = "c3_usbc_debug"
    usbc.material = metals.stainless()

    # Two tiny tactile buttons (BOOT / RST)
    for dy in (-2.2, 2.2):
        pass
    btn1 = _box_at(C3_CX + 2.2, C3_CX + 4.8, C3_CY - 3.6, C3_CY - 1.0, z_pcb1 + 0.02, z_pcb1 + 1.2)
    btn1.label = "c3_btn_boot"
    btn1.material = metals.stainless()
    btn2 = _box_at(C3_CX + 2.2, C3_CX + 4.8, C3_CY + 1.0, C3_CY + 3.6, z_pcb1 + 0.02, z_pcb1 + 1.2)
    btn2.label = "c3_btn_rst"
    btn2.material = metals.stainless()

    return bd.Compound(children=[pcb, chip, ant, usbc, btn1, btn2], label="esp32_c3_supermini")


def _build_charger_board() -> bd.Compound:
    """4.2V 1S Mini Type-C Charger Module (16.0 x 14.0 mm, USB-C exposed on RIGHT +X wall)."""
    z_pcb0 = Z_MID_FLOOR_TOP + 0.15  # 4.95
    z_pcb1 = z_pcb0 + CHG_PCB_T      # 6.15
    pcb = _box_at(CHG_CX - CHG_W / 2, CHG_CX + CHG_W / 2,
                  CHG_CY - CHG_H / 2, CHG_CY + CHG_H / 2, z_pcb0, z_pcb1)
    pcb.label = "charger_pcb"
    pcb.material = materials.soldermask("blue")  # Distinct dark navy-blue PCB to tell apart from black C3!
    pcb.color = "#1e3a5f"

    usbc = _box_at(CHG_CX + CHG_W / 2 - 5.5, CHG_CX + CHG_W / 2 + 1.8,
                   CHG_CY - 4.45, CHG_CY + 4.45, z_pcb1 + 0.02, z_pcb1 + 2.95)
    usbc.label = "charger_usbc"
    usbc.material = metals.stainless()

    ic = _box_at(CHG_CX - 4.5, CHG_CX - 0.5, CHG_CY - 2.4, CHG_CY + 2.4,
                 z_pcb1 + 0.02, z_pcb1 + 1.1)
    ic.label = "charger_ic"
    ic.material = materials.mold_compound()

    return bd.Compound(children=[pcb, usbc, ic], label="charger_4v2_usbc")


def _build_slide_switch() -> bd.Compound:
    """SS12D00 Micro Slide Power Switch (bottom-right wall, knob protrudes +X)."""
    z0 = Z_MID_FLOOR_TOP + 0.15  # 4.95
    body = _box_at(SW_CX - SW_W / 2, SW_CX + SW_W / 2,
                   SW_CY - SW_H / 2, SW_CY + SW_H / 2, z0, z0 + SW_T)
    body.label = "switch_body"
    body.material = metals.stainless()

    knob = _box_at(SW_CX + SW_W / 2 + 0.02, OUTER_W / 2 + 0.8,
                   SW_CY - 1.3, SW_CY + 1.3, z0 + 0.7, z0 + SW_T - 0.7)
    knob.label = "switch_knob"
    knob.material = materials.mold_compound()

    return bd.Compound(children=[body, knob], label="power_switch_ss12d00")


def _build_sht40() -> bd.Compound:
    """GY-SHT40 Purple I2C Temp/Humidity Sensor Module (top-left thermally isolated chamber)."""
    z_pcb0 = Z_MID_FLOOR_TOP + 0.15  # 4.95
    z_pcb1 = z_pcb0 + SHT_PCB_T      # 6.15
    pcb = _box_at(SHT_CX - SHT_W / 2, SHT_CX + SHT_W / 2,
                  SHT_CY - SHT_H / 2, SHT_CY + SHT_H / 2, z_pcb0, z_pcb1)
    pcb.label = "sht40_pcb"
    pcb.material = materials.soldermask("purple")

    ic = _box_at(SHT_CX - 1.2, SHT_CX + 1.2, SHT_CY - 1.2, SHT_CY + 1.2,
                 z_pcb0 - 0.9, z_pcb0 - 0.02)
    ic.label = "sht40_ic"
    ic.material = materials.mold_compound()

    return bd.Compound(children=[pcb, ic], label="sensor_sht40")


def _build_battery() -> bd.Compound:
    """305060 3.7V 1200mAh LiPo Soft-Pack Battery (60.0 x 50.0 x 3.0 mm)."""
    z0 = Z_BAT_FLOOR + 0.05  # 0.85
    z1 = z0 + BAT_T - 0.05   # 3.80 (cleanly inside 0.8..4.0 bay)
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
    """4x N38 Neodymium Disc Magnets (Dia 12.0 x 3.0 mm)."""
    mags = []
    for idx, (mx, my) in enumerate(MAG_POSITIONS, 1):
        m = _cyl_at(mx, my, Z_MAG_FLOOR + 0.05, Z_MAG_FLOOR + 0.05 + MAG_T, MAG_D)
        m.label = f"magnet_n38_{idx}"
        m.material = metals.stainless()
        m.color = "#b8c2ce"
        mags.append(m)
    return bd.Compound(children=mags, label="magnets_n38")


def _build_screws() -> bd.Compound:
    """4x M2 x 5 mm Machine Screws seated from rear counterbores into hidden front_bezel corner bosses."""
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
# 5. COLOR-CODED 28AWG WIRE HARNESS (Planar, zero-crossing, open U-channels!)
# =============================================================================

WIRE_SPECS = [
    # --- 8-Wire E-Paper SPI + Power Planar Bus (Driver top header Y=-2.5, Z=8.70 -> C3 bottom pin row Y=+5.0!) ---
    # Notice how rotating C3 90 deg makes its bottom pin row (X=26..40, Y=+4.2) directly face the SPI bus!
    # Driver pins X = +6.5, +4.0, +1.5, -1.0, -3.5, -6.0, -8.5, -11.0
    # Drop down to Z=5.65 right at X=+13.0 (clear of driver board X=+9.1 and rib X=+10.3), then sweep into C3 bottom!
    ("spi_gnd",   "#222222", [( 6.5, -2.5, 8.70), ( 6.5, -1.2, 8.70), (13.0, -1.2, 8.70), (13.0, -1.2, 5.65), (39.5, -1.2, 5.65), (39.5, 4.2, 5.65)]),
    ("spi_3v3",   "#dc2626", [( 4.0, -2.5, 8.70), ( 4.0,  0.3, 8.70), (13.0,  0.3, 8.70), (13.0,  0.3, 5.65), (37.5,  0.3, 5.65), (37.5, 4.2, 5.65)]),
    ("spi_sck",   "#eab308", [( 1.5, -2.5, 8.70), ( 1.5,  1.8, 8.70), (13.0,  1.8, 8.70), (13.0,  1.8, 5.65), (35.5,  1.8, 5.65), (35.5, 4.2, 5.65)]),
    ("spi_sda",   "#16a34a", [(-1.0, -2.5, 8.70), (-1.0,  3.3, 8.70), (13.0,  3.3, 8.70), (13.0,  3.3, 5.65), (33.5,  3.3, 5.65), (33.5, 4.2, 5.65)]),
    ("spi_rst",   "#f3f4f6", [(-3.5, -2.5, 8.70), (-3.5,  4.8, 8.70), (13.0,  4.8, 8.70), (13.0,  4.8, 5.65), (20.2,  4.8, 5.65), (20.2, 10.5, 5.65), (21.6, 10.5, 5.65)]),
    ("spi_dc",    "#f97316", [(-6.0, -2.5, 8.70), (-6.0,  6.3, 8.70), (13.0,  6.3, 8.70), (13.0,  6.3, 5.65), (18.6,  6.3, 5.65), (18.6, 12.2, 5.65), (21.6, 12.2, 5.65)]),
    ("spi_cs",    "#2563eb", [(-8.5, -2.5, 8.70), (-8.5,  7.8, 8.70), (13.0,  7.8, 8.70), (13.0,  7.8, 5.65), (17.0,  7.8, 5.65), (17.0, 13.9, 5.65), (21.6, 13.9, 5.65)]),
    ("spi_busy",  "#9333ea", [(-11.0,-2.5, 8.70), (-11.0, 9.3, 8.70), (13.0,  9.3, 8.70), (13.0,  9.3, 5.65), (15.4,  9.3, 5.65), (15.4, 15.6, 5.65), (21.6, 15.6, 5.65)]),

    # --- 4-Wire I2C Sensor Planar Bus (Straight rightward out of SHT40 right edge -> Top U-Channel -> C3 Top Row!) ---
    ("i2c_3v3",   "#ef4444", [(-24.4, 30.1, 5.65), (38.0, 30.1, 5.65), (38.0, 24.8, 5.65)]),
    ("i2c_gnd",   "#1f2937", [(-24.4, 28.6, 5.65), (35.8, 28.6, 5.65), (35.8, 24.8, 5.65)]),
    ("i2c_sda",   "#06b6d4", [(-24.4, 27.1, 5.65), (33.6, 27.1, 5.65), (33.6, 24.8, 5.65)]),
    ("i2c_scl",   "#facc15", [(-24.4, 25.6, 5.65), (31.4, 25.6, 5.65), (31.4, 24.8, 5.65)]),

    # --- 5-Wire Power & Battery Bundle (305060 LiPo -> 4.2V Charger -> SS12D00 Switch -> ESP32-C3 5V & GND) ---
    ("bat_pos",   "#dc2626", [(16.8, -11.0, 2.5), (19.6, -11.0, 2.5), (19.6, -11.0, 5.65), (28.2, -11.0, 5.65)]),
    ("bat_neg",   "#111827", [(16.8, -14.2, 2.5), (21.6, -14.2, 2.5), (21.6, -14.2, 5.65), (28.2, -14.2, 5.65)]),
    # Charger OUT+ -> SS12D00 Slide Switch (starts at Y=-15.5 cleanly clear of charger bottom-left stop!)
    ("pwr_sw",    "#ea580c", [(28.2, -15.5, 5.65), (26.0, -15.5, 5.65), (26.0, -26.4, 5.65), (39.0, -26.4, 5.65)]),
    # Switch output -> ESP32-C3 5V pin (stays LEFT of pwr_gnd, turns right at Y=+1.8 -> NEVER crosses pwr_gnd!)
    ("pwr_5v",    "#f43f5e", [(39.0, -24.0, 7.3), (24.6, -24.0, 7.3), (24.6,   1.8, 7.3), (29.0,  1.8, 7.3), (29.0, 4.2, 7.3)]),
    # Charger OUT- -> ESP32-C3 GND pin (stays RIGHT of pwr_5v, turns right at Y=-2.4 -> NEVER crosses pwr_5v!)
    ("pwr_gnd",   "#1f2937", [(28.2,  -7.5, 7.3), (26.8,  -7.5, 7.3), (26.8,  -2.4, 7.3), (31.2, -2.4, 7.3), (31.2, 4.2, 7.3)]),
]


def _build_wire_harness() -> tuple[bd.Compound, dict[str, float]]:
    wires = []
    lengths: dict[str, float] = {}
    for name, hex_color, pts in WIRE_SPECS:
        w_solid, w_len = _sweep_wire(pts, WIRE_R)
        w_solid.label = f"wire_{name}"
        w_solid.material = plastics.tpu()
        w_solid.color = hex_color
        wires.append(w_solid)
        lengths[name] = round(w_len, 1)
    return bd.Compound(children=wires, label="wire_harness_28awg"), lengths


# =============================================================================
# 6. @model DEFINITIONS (Printable Parts + Assembled + Exploded)
# =============================================================================

@model
def rear_base_print():
    """Rear magnetic & battery base shell in print orientation (flat on Z=0, 0 support)."""
    return _build_rear_base_assembled()


@model
def mid_tray_print():
    """Mid 0.8 mm insulating electronics tray in print orientation (flat on Z=0, 0 support)."""
    part = _build_mid_tray_assembled()
    placed = bd.Pos(0, 0, -Z_MID_BOT) * part
    placed.label = "mid_tray_print"
    return placed


@model
def front_bezel_print():
    """Ultra-slim front bezel in print orientation (display face flat on Z=0 Textured PEI)."""
    part = _build_front_bezel_assembled()
    placed = bd.Pos(0, 0, Z_FRONT_OUTER) * bd.Rot(180, 0, 0) * part
    placed.label = "front_bezel_print"
    return placed


@model
def eink_dashboard_assembly():
    """Full assembled 4.2-inch E-Ink HA Dashboard (v2 — Ultra-Slim 95.6x83x11.8mm + Dual USB-C)."""
    rear = _build_rear_base_assembled()
    mags = _build_magnets()
    bat = _build_battery()
    mid = _build_mid_tray_assembled()
    drv = _build_driver_board()
    c3 = _build_esp32_c3()
    chg = _build_charger_board()
    sw = _build_slide_switch()
    sht = _build_sht40()
    wires, _ = _build_wire_harness()
    epd = _build_eink_panel()
    front = _build_front_bezel_assembled()
    screws = _build_screws()

    asm = bd.Compound(
        children=[rear, mags, bat, mid, drv, c3, chg, sw, sht, wires, epd, front, screws],
        label="eink_dashboard_scheme_a",
    )

    exp = animation(asm, "explode", duration=4.0)
    exp.translation("screws_m2x5",           by=(0, 0, -34), start=0.2, end=3.2)
    exp.translation("rear_base",             by=(0, 0, -18), start=0.2, end=3.2)
    exp.translation("magnets_n38",           by=(0, 0,   4), start=0.2, end=3.2)
    exp.translation("battery_305060_1200mah", by=(0, 0,  6), start=0.2, end=3.2)
    exp.translation("mid_tray",              by=(0, 0,  28), start=0.2, end=3.2)
    exp.translation("epd_driver_board",      by=(0, 0,  46), start=0.2, end=3.2)
    exp.translation("esp32_c3_supermini",    by=(0, 0,  46), start=0.2, end=3.2)
    exp.translation("charger_4v2_usbc",      by=(0, 0,  46), start=0.2, end=3.2)
    exp.translation("power_switch_ss12d00",  by=(0, 0,  46), start=0.2, end=3.2)
    exp.translation("sensor_sht40",          by=(0, 0,  46), start=0.2, end=3.2)
    exp.translation("wire_harness_28awg",    by=(0, 0,  58), start=0.2, end=3.2)
    exp.translation("eink_panel_42",         by=(0, 0,  78), start=0.2, end=3.2)
    exp.translation("front_bezel",           by=(0, 0,  96), start=0.2, end=3.2)

    return asm


@model
def eink_dashboard_exploded():
    """Static Z-exploded assembly view with generous visual daylight between all internal layers."""
    def mv(shape, dz):
        s = bd.Pos(0, 0, dz) * shape
        s.label = shape.label
        return s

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
        mv(_build_sht40(),                 48.0),
        mv(wires,                          60.0),
        mv(_build_eink_panel(),            80.0),
        mv(_build_front_bezel_assembled(), 98.0),
    ]
    return bd.Compound(children=children, label="eink_dashboard_exploded")


if __name__ == "__main__":
    rear_base_print()
    mid_tray_print()
    front_bezel_print()
    eink_dashboard_assembly()
    eink_dashboard_exploded()
    _, wire_lengths = _build_wire_harness()
    print("\n--- v2 Estimated 28AWG Wire Cut Lengths (add +10 mm solder strip/slack) ---")
    for k, v in wire_lengths.items():
        print(f"  {k:10s}: routed {v:5.1f} mm  -> cut ~{round(v + 10):3d} mm")
