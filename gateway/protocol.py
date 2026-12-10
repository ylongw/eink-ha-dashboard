"""
Binary Wire Protocol (v1) shared between FnOS BLE Gateway and ESP32-C3 Firmware.

Frame Packet Format (little-endian):
  Offset  Size  Field
  ------  ----  ----------------------------------------------------------
  0       4     magic          : b"EINK"
  4       1     version        : 0x01
  5       1     codec          : 0x00 = raw (30,000B), 0x01 = zlib
  6       1     flags          : bit0 = fast_refresh (0=standard OTP, 1=fast)
  7       1     reserved       : 0x00
  8       2     width          : 400 (uint16 LE)
  10      2     height         : 300 (uint16 LE)
  12      4     frame_hash     : uint32 CRC32 of uncompressed (bw || red)
  16      4     payload_len    : uint32 byte length of payload
  20      4     payload_crc32  : uint32 CRC32 of compressed payload bytes
  24      N     payload        : raw or zlib(bw[15000] + red[15000])

Total header = 24 bytes. Typical 400x300 dashboard compresses from 30,000 B -> ~2.0-4.5 KB,
taking < 0.3 s over BLE 5.0 2M PHY (247-byte MTU).
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass

FRAME_MAGIC = b"EINK"
PROTOCOL_VERSION = 1
CODEC_RAW = 0
CODEC_ZLIB = 1
FLAG_FAST_REFRESH = 1 << 0

HEADER_FMT = "<4sBBBBHHIII"
HEADER_SIZE = struct.calcsize(HEADER_FMT)  # 24 bytes

PANEL_WIDTH = 400
PANEL_HEIGHT = 300
PLANE_BYTES = (PANEL_WIDTH // 8) * PANEL_HEIGHT  # 15,000 bytes
RAW_FRAME_BYTES = PLANE_BYTES * 2                # 30,000 bytes


@dataclass(frozen=True)
class EncodedFrame:
    packet: bytes
    frame_hash_u32: int
    frame_hash_hex: str
    codec: int
    raw_bytes: int
    payload_bytes: int

    @property
    def compression_ratio(self) -> float:
        return self.payload_bytes / self.raw_bytes if self.raw_bytes else 1.0


def compute_frame_hash(bw: bytes, red: bytes) -> int:
    if len(bw) != PLANE_BYTES or len(red) != PLANE_BYTES:
        raise ValueError(f"Expected {PLANE_BYTES}-byte planes, got {len(bw)} and {len(red)}")
    return zlib.crc32(red, zlib.crc32(bw)) & 0xFFFFFFFF


def encode_frame_packet(
    bw: bytes,
    red: bytes,
    *,
    compress: bool = True,
    fast_refresh: bool = False,
) -> EncodedFrame:
    """Pack SSD1683 BW + RED planes into wire packet with CRC32 integrity checks."""
    raw = bytes(bw) + bytes(red)
    if len(raw) != RAW_FRAME_BYTES:
        raise ValueError(f"Expected {RAW_FRAME_BYTES} raw bytes, got {len(raw)}")

    frame_hash = zlib.crc32(raw) & 0xFFFFFFFF

    if compress:
        compressed = zlib.compress(raw, level=9)
        if len(compressed) < len(raw):
            codec = CODEC_ZLIB
            payload = compressed
        else:
            codec = CODEC_RAW
            payload = raw
    else:
        codec = CODEC_RAW
        payload = raw

    flags = FLAG_FAST_REFRESH if fast_refresh else 0
    payload_crc = zlib.crc32(payload) & 0xFFFFFFFF

    header = struct.pack(
        HEADER_FMT,
        FRAME_MAGIC,
        PROTOCOL_VERSION,
        codec,
        flags,
        0,
        PANEL_WIDTH,
        PANEL_HEIGHT,
        frame_hash,
        len(payload),
        payload_crc,
    )
    return EncodedFrame(
        packet=header + payload,
        frame_hash_u32=frame_hash,
        frame_hash_hex=f"{frame_hash:08x}",
        codec=codec,
        raw_bytes=len(raw),
        payload_bytes=len(payload),
    )


def decode_frame_packet(packet: bytes) -> tuple[bytes, bytes, int, bool]:
    """Decode & verify wire packet -> (bw_bytes, red_bytes, frame_hash_u32, fast_refresh)."""
    if len(packet) < HEADER_SIZE:
        raise ValueError(f"Packet too short: {len(packet)} < {HEADER_SIZE}")

    (
        magic,
        version,
        codec,
        flags,
        _reserved,
        width,
        height,
        frame_hash,
        payload_len,
        payload_crc,
    ) = struct.unpack(HEADER_FMT, packet[:HEADER_SIZE])

    if magic != FRAME_MAGIC:
        raise ValueError(f"Invalid magic: {magic!r}")
    if version != PROTOCOL_VERSION:
        raise ValueError(f"Unsupported protocol version: {version}")
    if width != PANEL_WIDTH or height != PANEL_HEIGHT:
        raise ValueError(f"Unexpected dimensions: {width}x{height}")

    payload = packet[HEADER_SIZE:]
    if len(payload) != payload_len:
        raise ValueError(f"Payload length mismatch: got {len(payload)}, header says {payload_len}")
    actual_payload_crc = zlib.crc32(payload) & 0xFFFFFFFF
    if actual_payload_crc != payload_crc:
        raise ValueError(f"Payload CRC32 mismatch: {actual_payload_crc:08x} != {payload_crc:08x}")

    if codec == CODEC_ZLIB:
        raw = zlib.decompress(payload)
    elif codec == CODEC_RAW:
        raw = payload
    else:
        raise ValueError(f"Unknown codec: {codec}")

    if len(raw) != RAW_FRAME_BYTES:
        raise ValueError(f"Decompressed size mismatch: {len(raw)} != {RAW_FRAME_BYTES}")

    actual_hash = zlib.crc32(raw) & 0xFFFFFFFF
    if actual_hash != frame_hash:
        raise ValueError(f"Frame CRC32 mismatch: {actual_hash:08x} != {frame_hash:08x}")

    return raw[:PLANE_BYTES], raw[PLANE_BYTES:], frame_hash, bool(flags & FLAG_FAST_REFRESH)
