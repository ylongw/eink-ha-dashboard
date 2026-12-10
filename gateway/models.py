"""
Declarative Display Slot Contract (v1) for 4.2" 400x300 @ 120 DPI BWR E-Ink.

Design principles:
  - Gateway owns ONLY canvas zoning, hard typography floors (>=16px CJK),
    deterministic rendering, compression, throttling, and BLE transport.
  - Caller (Home Assistant / scripts) owns ALL displayed time & Zone C content.
  - Device telemetry (Zone B) comes from 60s sensor uplinks, with optional caller override.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

VALID_MODES = ("split", "full", "raw")
VALID_ITEM_TYPES = ("alert", "todo", "done", "info", "kv")
VALID_COLORS = ("black", "red")
VALID_PRIORITIES = ("normal", "urgent")

# Hard character & count budgets calibrated for 400x300 @ 120 DPI (>=16px CJK bold)
MAX_ROOM_CHARS = 8
MAX_TIME_CHARS = 20
MAX_TITLE_CHARS = 8
MAX_BADGE_CHARS = 6
MAX_ITEMS = 10
MAX_ITEM_TEXT_CHARS = 48
MAX_ITEM_TAG_CHARS = 18
MAX_WRAP_LINES = 2


class ValidationError(ValueError):
    """Raised when an incoming display or uplink payload violates the v1 contract."""


def _str_field(obj: dict[str, Any], key: str, default: str = "", max_len: int = 64) -> str:
    val = obj.get(key, default)
    if val is None:
        return default
    if not isinstance(val, str):
        raise ValidationError(f"Field '{key}' must be a string")
    val = val.strip()
    if len(val) > max_len:
        val = val[:max_len]
    return val


@dataclass(frozen=True)
class BadgeSpec:
    text: str
    color: str = "red"

    @classmethod
    def from_dict(cls, data: Any) -> "BadgeSpec | None":
        if data is None:
            return None
        if isinstance(data, str):
            text = data.strip()[:MAX_BADGE_CHARS]
            return cls(text=text, color="red") if text else None
        if not isinstance(data, dict):
            raise ValidationError("panel.badge must be an object or string")
        text = _str_field(data, "text", "", MAX_BADGE_CHARS)
        if not text:
            return None
        color = _str_field(data, "color", "red", 16).lower()
        if color not in VALID_COLORS:
            raise ValidationError(f"panel.badge.color must be one of {VALID_COLORS}")
        return cls(text=text, color=color)

    def to_dict(self) -> dict[str, str]:
        return {"text": self.text, "color": self.color}


@dataclass(frozen=True)
class PanelItem:
    type: str = "info"
    text: str = ""
    tag: str = ""
    color: str = "black"
    wrap: int = 1

    @classmethod
    def from_dict(cls, data: Any, idx: int) -> "PanelItem":
        if not isinstance(data, dict):
            raise ValidationError(f"panel.items[{idx}] must be an object")
        item_type = _str_field(data, "type", "info", 16).lower()
        if item_type not in VALID_ITEM_TYPES:
            raise ValidationError(f"panel.items[{idx}].type must be one of {VALID_ITEM_TYPES}")
        text = _str_field(data, "text", "", MAX_ITEM_TEXT_CHARS)
        if not text:
            raise ValidationError(f"panel.items[{idx}].text must not be empty")
        tag = _str_field(data, "tag", "", MAX_ITEM_TAG_CHARS)
        default_color = "red" if item_type == "alert" else "black"
        color = _str_field(data, "color", default_color, 16).lower()
        if color not in VALID_COLORS:
            raise ValidationError(f"panel.items[{idx}].color must be one of {VALID_COLORS}")
        wrap_raw = data.get("wrap", 1)
        if not isinstance(wrap_raw, int) or wrap_raw < 1 or wrap_raw > MAX_WRAP_LINES:
            raise ValidationError(f"panel.items[{idx}].wrap must be an integer 1..{MAX_WRAP_LINES}")
        return cls(type=item_type, text=text, tag=tag, color=color, wrap=wrap_raw)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"type": self.type, "text": self.text, "color": self.color, "wrap": self.wrap}
        if self.tag:
            d["tag"] = self.tag
        return d


@dataclass(frozen=True)
class PanelSpec:
    title: str = "信息看板"
    badge: BadgeSpec | None = None
    items: tuple[PanelItem, ...] = ()
    empty_text: str = "暂无提醒事项"

    @classmethod
    def from_dict(cls, data: Any) -> "PanelSpec":
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise ValidationError("panel must be an object")
        title = _str_field(data, "title", "信息看板", MAX_TITLE_CHARS)
        badge = BadgeSpec.from_dict(data.get("badge"))
        raw_items = data.get("items", [])
        if not isinstance(raw_items, list):
            raise ValidationError("panel.items must be a list")
        if len(raw_items) > MAX_ITEMS:
            raise ValidationError(f"panel.items supports at most {MAX_ITEMS} entries")
        items = tuple(PanelItem.from_dict(it, i) for i, it in enumerate(raw_items))
        empty_text = _str_field(data, "empty_text", "暂无提醒事项", 16)
        return cls(title=title, badge=badge, items=items, empty_text=empty_text)

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "badge": self.badge.to_dict() if self.badge else None,
            "items": [i.to_dict() for i in self.items],
            "empty_text": self.empty_text,
        }


@dataclass(frozen=True)
class TelemetryData:
    temperature_c: float | None = None
    humidity_pct: float | None = None
    co2_ppm: int | None = None
    battery_pct: int | None = None
    battery_mv: int | None = None
    rssi_dbm: int | None = None
    sensor_source: str = ""

    @classmethod
    def from_dict(cls, data: Any) -> "TelemetryData":
        if not data:
            return cls()
        if not isinstance(data, dict):
            raise ValidationError("telemetry must be an object")

        def opt_float(k: str) -> float | None:
            v = data.get(k)
            if v is None:
                return None
            if not isinstance(v, (int, float)):
                raise ValidationError(f"telemetry.{k} must be a number")
            return float(v)

        def opt_int(k: str) -> int | None:
            v = data.get(k)
            if v is None:
                return None
            if not isinstance(v, (int, float)):
                raise ValidationError(f"telemetry.{k} must be an integer")
            return int(round(v))

        bat = opt_int("battery_pct")
        if bat is not None:
            bat = max(0, min(100, bat))

        return cls(
            temperature_c=opt_float("temperature_c"),
            humidity_pct=opt_float("humidity_pct"),
            co2_ppm=opt_int("co2_ppm"),
            battery_pct=bat,
            battery_mv=opt_int("battery_mv"),
            rssi_dbm=opt_int("rssi_dbm"),
            sensor_source=_str_field(data, "sensor_source", "", 16),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "temperature_c": self.temperature_c,
            "humidity_pct": self.humidity_pct,
            "co2_ppm": self.co2_ppm,
            "battery_pct": self.battery_pct,
            "battery_mv": self.battery_mv,
            "rssi_dbm": self.rssi_dbm,
            "sensor_source": self.sensor_source,
        }


@dataclass(frozen=True)
class RefreshPolicy:
    priority: str = "normal"

    @classmethod
    def from_dict(cls, data: Any) -> "RefreshPolicy":
        if not data:
            return cls()
        if not isinstance(data, dict):
            raise ValidationError("policy must be an object")
        priority = _str_field(data, "priority", "normal", 16).lower()
        if priority not in VALID_PRIORITIES:
            raise ValidationError(f"policy.priority must be one of {VALID_PRIORITIES}")
        return cls(priority=priority)

    def to_dict(self) -> dict[str, Any]:
        return {"priority": self.priority}


@dataclass(frozen=True)
class DisplayRequest:
    """
    Canonical caller request pushed by Home Assistant (or any caller).
    Note: `time_text` is owned strictly by caller — gateway never injects wall-clock time.
    """

    mode: str = "split"
    room: str = ""
    time_text: str = ""
    panel: PanelSpec = field(default_factory=PanelSpec)
    telemetry_override: TelemetryData | None = None
    raw_png_base64: str | None = None
    policy: RefreshPolicy = field(default_factory=RefreshPolicy)

    @classmethod
    def from_dict(cls, data: Any) -> "DisplayRequest":
        if not isinstance(data, dict):
            raise ValidationError("Request body must be a JSON object")
        mode = _str_field(data, "mode", "split", 16).lower()
        if mode not in VALID_MODES:
            raise ValidationError(f"mode must be one of {VALID_MODES}")

        room = _str_field(data, "room", "", MAX_ROOM_CHARS)
        time_text = _str_field(data, "time_text", "", MAX_TIME_CHARS)
        panel = PanelSpec.from_dict(data.get("panel"))
        policy = RefreshPolicy.from_dict(data.get("policy"))

        telem_raw = data.get("telemetry")
        telem_override = TelemetryData.from_dict(telem_raw) if telem_raw is not None else None

        raw_png_b64 = data.get("raw_png_base64")
        if mode == "raw":
            if not isinstance(raw_png_b64, str) or not raw_png_b64.strip():
                raise ValidationError("mode='raw' requires non-empty 'raw_png_base64'")
        elif raw_png_b64 is not None and not isinstance(raw_png_b64, str):
            raise ValidationError("raw_png_base64 must be a base64 string")

        return cls(
            mode=mode,
            room=room,
            time_text=time_text,
            panel=panel,
            telemetry_override=telem_override,
            raw_png_base64=raw_png_b64,
            policy=policy,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "room": self.room,
            "time_text": self.time_text,
            "panel": self.panel.to_dict(),
            "telemetry": self.telemetry_override.to_dict() if self.telemetry_override else None,
            "policy": self.policy.to_dict(),
        }


@dataclass(frozen=True)
class UplinkPacket:
    """Device 60s periodic wakeup report (from BLE adv or HTTP test injector)."""

    telemetry: TelemetryData
    current_frame_hash: str = ""
    uptime_sec: int | None = None

    @classmethod
    def from_dict(cls, data: Any) -> "UplinkPacket":
        if not isinstance(data, dict):
            raise ValidationError("Uplink body must be a JSON object")
        telem = TelemetryData.from_dict(data)
        frame_hash = _str_field(data, "current_frame_hash", "", 16).lower()
        uptime = data.get("uptime_sec")
        if uptime is not None and not isinstance(uptime, int):
            raise ValidationError("uptime_sec must be an integer")
        return cls(telemetry=telem, current_frame_hash=frame_hash, uptime_sec=uptime)
