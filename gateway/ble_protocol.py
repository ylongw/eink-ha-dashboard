"""
BLE Telemetry & GATT Wire Protocol shared with ESP32-C3 Pure-C NimBLE firmware.

Matches `firmware/main/eink_proto.h` byte-for-byte:
  - Manufacturer Company ID : 0xE14B (little-endian)
  - 16-byte Telemetry Struct: <BBHhHHHI
      version            (uint8)  : 0x01
      flags              (uint8)  : bit0=co2_fresh, bit1=usb_powered, bit2=scd41_ok, bit3=boot_first
      seq                (uint16) : monotonic cycle counter
      temp_c_x100        (int16)  : 0.01 C (-32768 = N/A)
      rh_pct_x100        (uint16) : 0.01 %RH (0xFFFF = N/A)
      co2_ppm            (uint16) : ppm (0 = N/A)
      bat_mv             (uint16) : mV (0 = USB / N/A)
      current_frame_hash (uint32) : CRC32 of active displayed frame
  - GATT Service UUID : e14b0001-5a3c-4f9d-8b1e-2c7d9a0e4200
  - CHAR_CONTROL      : e14b0002-5a3c-4f9d-8b1e-2c7d9a0e4200 (Write + Notify)
  - CHAR_DATA         : e14b0003-5a3c-4f9d-8b1e-2c7d9a0e4200 (Write + Write No Rsp)
  - CHAR_STATUS       : e14b0004-5a3c-4f9d-8b1e-2c7d9a0e4200 (Read)
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

EINK_BLE_COMPANY_ID = 0xE14B
EINK_BLE_ADV_SVC_UUID16 = 0xE140

EINK_GATT_SVC_UUID = "e14b0001-5a3c-4f9d-8b1e-2c7d9a0e4200"
EINK_GATT_CHR_CTRL_UUID = "e14b0002-5a3c-4f9d-8b1e-2c7d9a0e4200"
EINK_GATT_CHR_DATA_UUID = "e14b0003-5a3c-4f9d-8b1e-2c7d9a0e4200"
EINK_GATT_CHR_STATUS_UUID = "e14b0004-5a3c-4f9d-8b1e-2c7d9a0e4200"

ADV_FLAG_CO2_FRESH = 1 << 0
ADV_FLAG_USB_POWERED = 1 << 1
ADV_FLAG_SCD41_OK = 1 << 2
ADV_FLAG_BOOT_FIRST = 1 << 3

CTRL_CMD_BEGIN = 0x01
CTRL_CMD_COMMIT = 0x02
CTRL_CMD_ABORT = 0x03
CTRL_CMD_MEASURE_CO2 = 0x04

CTRL_RSP_READY = 0x81
CTRL_RSP_OK = 0x82
CTRL_RSP_CO2_QUEUED = 0x84
CTRL_RSP_ERR = 0xE0

ADV_STRUCT_FMT = "<BBHhHHHI"
ADV_STRUCT_SIZE = struct.calcsize(ADV_STRUCT_FMT)  # 16 bytes


def lipo_mv_to_pct(mv: int) -> int | None:
    """Approximate 1S 3.7V LiPo (305060) voltage -> state-of-charge %."""
    if mv <= 0:
        return None
    if mv >= 4180:
        return 100
    if mv <= 3350:
        return 0
    # Piecewise linear LiPo discharge curve
    points = [
        (4180, 100),
        (4060, 88),
        (3950, 72),
        (3840, 52),
        (3760, 32),
        (3680, 15),
        (3550, 5),
        (3350, 0),
    ]
    for i in range(len(points) - 1):
        v_hi, p_hi = points[i]
        v_lo, p_lo = points[i + 1]
        if mv >= v_lo:
            frac = (mv - v_lo) / (v_hi - v_lo)
            return int(round(p_lo + frac * (p_hi - p_lo)))
    return 0


@dataclass(frozen=True)
class BleAdvTelemetry:
    version: int
    flags: int
    seq: int
    temperature_c: float | None
    humidity_pct: float | None
    co2_ppm: int | None
    battery_mv: int | None
    battery_pct: int | None
    current_frame_hash_u32: int
    current_frame_hash_hex: str

    @property
    def co2_fresh(self) -> bool:
        return bool(self.flags & ADV_FLAG_CO2_FRESH)

    @property
    def usb_powered(self) -> bool:
        return bool(self.flags & ADV_FLAG_USB_POWERED)

    @property
    def scd41_ok(self) -> bool:
        return bool(self.flags & ADV_FLAG_SCD41_OK)


def decode_adv_telemetry(payload: bytes) -> BleAdvTelemetry:
    """Decode the 16-byte Manufacturer Data value (after Bleak strips the 2-byte Company ID)."""
    if len(payload) < ADV_STRUCT_SIZE:
        raise ValueError(f"BLE telemetry too short: {len(payload)} < {ADV_STRUCT_SIZE}")

    version, flags, seq, temp_x100, rh_x100, co2_ppm, bat_mv, frame_hash = struct.unpack(
        ADV_STRUCT_FMT, payload[:ADV_STRUCT_SIZE]
    )
    if version != 1:
        raise ValueError(f"Unsupported BLE telemetry version: {version}")

    temp_c = None if temp_x100 == -32768 else round(temp_x100 / 100.0, 2)
    rh_pct = None if rh_x100 == 0xFFFF else round(rh_x100 / 100.0, 1)
    co2 = None if co2_ppm == 0 else int(co2_ppm)
    mv = None if bat_mv == 0 else int(bat_mv)
    pct = lipo_mv_to_pct(bat_mv) if bat_mv > 0 else (100 if (flags & ADV_FLAG_USB_POWERED) else None)
    hash_hex = f"{frame_hash:08x}" if frame_hash != 0 else ""

    return BleAdvTelemetry(
        version=version,
        flags=flags,
        seq=seq,
        temperature_c=temp_c,
        humidity_pct=rh_pct,
        co2_ppm=co2,
        battery_mv=mv,
        battery_pct=pct,
        current_frame_hash_u32=frame_hash,
        current_frame_hash_hex=hash_hex,
    )


def encode_ctrl_begin(total_len: int, expected_frame_hash_u32: int) -> bytes:
    return struct.pack("<BII", CTRL_CMD_BEGIN, total_len, expected_frame_hash_u32 & 0xFFFFFFFF)


def encode_ctrl_commit() -> bytes:
    return bytes([CTRL_CMD_COMMIT])


def encode_ctrl_abort() -> bytes:
    return bytes([CTRL_CMD_ABORT])


def encode_ctrl_measure_co2() -> bytes:
    return bytes([CTRL_CMD_MEASURE_CO2])


def decode_ctrl_response(data: bytes) -> tuple[int, int]:
    """Decode CHAR_CONTROL notification -> (opcode, value_or_err_code)."""
    if not data:
        return (0, 0)
    op = data[0]
    if op == CTRL_RSP_OK and len(data) >= 5:
        (frame_hash,) = struct.unpack("<I", data[1:5])
        return (op, frame_hash)
    if len(data) >= 2:
        return (op, data[1])
    return (op, 0)
