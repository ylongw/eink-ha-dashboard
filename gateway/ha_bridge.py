"""
Home Assistant Telemetry & Command Bridge (Bidirectional MQTT Auto-Discovery + optional REST Push).

When MQTT_HOST is configured (recommended — mirrors Xiaomi Central Hub / Zigbee2MQTT architecture):
  - Publishes HA MQTT Discovery configs (`retain=True`) so every ESP32-C3 board automatically
    appears as a native Home Assistant Device Card ("客厅 墨水屏看板") with grouped entities:
      * sensor.eink_<id>_temperature  (°C, device_class=temperature)
      * sensor.eink_<id>_humidity     (%,  device_class=humidity)
      * sensor.eink_<id>_co2          (ppm, device_class=carbon_dioxide)
      * sensor.eink_<id>_battery      (%,  device_class=battery)
      * sensor.eink_<id>_rssi         (dBm, device_class=signal_strength)
      * button.eink_<id>_refresh      (press in HA UI -> immediate BLE GATT push)
  - Subscribes to:
      * `eink_dashboard/+/display/set`  (HA calls `mqtt.publish` with DisplayRequest JSON)
      * `eink_dashboard/+/command`      ("refresh" -> immediate BLE GATT push)
  - Publishes gateway LWT availability on `eink_dashboard/gateway/status` ("online"/"offline").
"""

from __future__ import annotations

import json
import logging
import os
import urllib.request
from typing import Any, Callable

from .models import TelemetryData

log = logging.getLogger("eink_gateway.ha")

AVAIL_TOPIC = "eink_dashboard/gateway/status"


class HomeAssistantBridge:
    """Forwards telemetry to Home Assistant and receives MQTT display/refresh commands."""

    def __init__(
        self,
        *,
        ha_url: str = "",
        ha_token: str = "",
        mqtt_host: str = "",
        mqtt_port: int = 1883,
        mqtt_user: str = "",
        mqtt_pass: str = "",
        room_names: dict[str, str] | None = None,
        mac_map: dict[str, str] | None = None,
        on_mqtt_display: Callable[[str, dict[str, Any]], None] | None = None,
        on_mqtt_command: Callable[[str, str], None] | None = None,
    ) -> None:
        self.ha_url = ha_url.rstrip("/")
        self.ha_token = ha_token.strip()
        self.mqtt_host = mqtt_host.strip()
        self.mqtt_port = mqtt_port
        self.mqtt_user = mqtt_user
        self.mqtt_pass = mqtt_pass
        self.room_names = room_names or {}
        self.mac_map = mac_map or {}
        self._on_mqtt_display = on_mqtt_display
        self._on_mqtt_command = on_mqtt_command
        self._mqtt_client: Any = None
        self._mqtt_connected = False
        self._mqtt_discovered: set[str] = set()
        self._last_telemetry: dict[str, TelemetryData] = {}

        if self.ha_url and self.ha_token:
            log.info("HA REST Telemetry Push enabled -> %s", self.ha_url)

        if self.mqtt_host:
            self._init_mqtt()
        elif not (self.ha_url and self.ha_token):
            log.info("HA Bridge passive mode (set MQTT_HOST for MQTT Auto-Discovery or HA_TOKEN for REST push)")

    @classmethod
    def from_env(
        cls,
        room_names: dict[str, str] | None = None,
        mac_map: dict[str, str] | None = None,
        on_mqtt_display: Callable[[str, dict[str, Any]], None] | None = None,
        on_mqtt_command: Callable[[str, str], None] | None = None,
    ) -> "HomeAssistantBridge":
        return cls(
            ha_url=os.environ.get("HA_URL", ""),
            ha_token=os.environ.get("HA_TOKEN", ""),
            mqtt_host=os.environ.get("MQTT_HOST", ""),
            mqtt_port=int(os.environ.get("MQTT_PORT", "1883")),
            mqtt_user=os.environ.get("MQTT_USER", ""),
            mqtt_pass=os.environ.get("MQTT_PASS", ""),
            room_names=room_names,
            mac_map=mac_map,
            on_mqtt_display=on_mqtt_display,
            on_mqtt_command=on_mqtt_command,
        )

    def set_command_callbacks(
        self,
        *,
        on_mqtt_display: Callable[[str, dict[str, Any]], None] | None = None,
        on_mqtt_command: Callable[[str, str], None] | None = None,
    ) -> None:
        self._on_mqtt_display = on_mqtt_display
        self._on_mqtt_command = on_mqtt_command

    def status_summary(self) -> dict[str, Any]:
        return {
            "mqtt_enabled": bool(self.mqtt_host),
            "mqtt_broker": f"{self.mqtt_host}:{self.mqtt_port}" if self.mqtt_host else "",
            "mqtt_connected": self._mqtt_connected,
            "discovered_devices": sorted(self._mqtt_discovered),
            "ha_rest_push_enabled": bool(self.ha_url and self.ha_token),
        }

    def _init_mqtt(self) -> None:
        try:
            import paho.mqtt.client as mqtt  # type: ignore

            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="eink-ha-gateway")
            if self.mqtt_user:
                client.username_pw_set(self.mqtt_user, self.mqtt_pass)
            client.will_set(AVAIL_TOPIC, payload="offline", qos=1, retain=True)
            client.reconnect_delay_set(min_delay=1, max_delay=30)

            def on_connect(cli: Any, _userdata: Any, _flags: Any, reason_code: Any, _props: Any) -> None:
                if reason_code == 0:
                    self._mqtt_connected = True
                    self._mqtt_discovered.clear()
                    cli.publish(AVAIL_TOPIC, payload="online", qos=1, retain=True)
                    cli.subscribe("eink_dashboard/+/display/set", qos=1)
                    cli.subscribe("eink_dashboard/+/command", qos=1)
                    log.info("Connected to MQTT broker %s:%d (subscribed to display/set & command)",
                             self.mqtt_host, self.mqtt_port)
                    # Immediately republish discovery & last known states on reconnect
                    for dev_id, telem in list(self._last_telemetry.items()):
                        self._push_mqtt(dev_id, telem)
                else:
                    log.warning("MQTT connect returned reason_code=%s", reason_code)

            def on_disconnect(_cli: Any, _userdata: Any, _flags: Any, reason_code: Any, _props: Any) -> None:
                self._mqtt_connected = False
                log.warning("Disconnected from MQTT broker (rc=%s)", reason_code)

            def on_message(_cli: Any, _userdata: Any, msg: Any) -> None:
                topic = str(msg.topic)
                parts = topic.split("/")
                if len(parts) < 3 or parts[0] != "eink_dashboard":
                    return
                device_id = parts[1]
                payload_text = msg.payload.decode("utf-8", errors="replace").strip()
                if len(parts) == 4 and parts[2] == "display" and parts[3] == "set":
                    if not self._on_mqtt_display:
                        return
                    try:
                        data = json.loads(payload_text)
                        if isinstance(data, dict):
                            self._on_mqtt_display(device_id, data)
                    except Exception as exc:
                        log.warning("Invalid MQTT display/set JSON for %s: %s", device_id, exc)
                elif len(parts) == 3 and parts[2] == "command":
                    if self._on_mqtt_command:
                        self._on_mqtt_command(device_id, payload_text)

            client.on_connect = on_connect
            client.on_disconnect = on_disconnect
            client.on_message = on_message
            client.connect_async(self.mqtt_host, self.mqtt_port, keepalive=60)
            client.loop_start()
            self._mqtt_client = client
        except Exception as exc:
            log.warning("MQTT bridge disabled (%s)", exc)
            self._mqtt_client = None

    def publish_telemetry(
        self,
        device_id: str,
        telemetry: TelemetryData,
        *,
        extra_attrs: dict[str, Any] | None = None,
    ) -> None:
        self._last_telemetry[device_id] = telemetry
        if self.ha_url and self.ha_token:
            safe_id = self._safe_id(device_id)
            room_label = self.room_names.get(device_id, device_id)
            self._push_ha_rest(safe_id, room_label, telemetry, extra_attrs or {})
        if self._mqtt_client is not None:
            self._push_mqtt(device_id, telemetry)

    @staticmethod
    def _safe_id(device_id: str) -> str:
        return "".join(c if c.isalnum() or c == "_" else "_" for c in device_id.lower())

    def _post_state(self, entity_id: str, state: Any, attributes: dict[str, Any]) -> None:
        url = f"{self.ha_url}/api/states/{entity_id}"
        body = json.dumps({"state": str(state), "attributes": attributes}, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {self.ha_token}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=4.0) as resp:
                resp.read()
        except Exception as exc:
            log.warning("HA REST state push failed for %s: %s", entity_id, exc)

    def _push_ha_rest(
        self,
        safe_id: str,
        room_label: str,
        t: TelemetryData,
        extra: dict[str, Any],
    ) -> None:
        if t.temperature_c is not None:
            self._post_state(
                f"sensor.eink_{safe_id}_temperature",
                f"{t.temperature_c:.2f}",
                {
                    "friendly_name": f"{room_label}墨水屏 温度",
                    "unit_of_measurement": "°C",
                    "device_class": "temperature",
                    "state_class": "measurement",
                    **extra,
                },
            )
        if t.humidity_pct is not None:
            self._post_state(
                f"sensor.eink_{safe_id}_humidity",
                f"{t.humidity_pct:.1f}",
                {
                    "friendly_name": f"{room_label}墨水屏 湿度",
                    "unit_of_measurement": "%",
                    "device_class": "humidity",
                    "state_class": "measurement",
                    **extra,
                },
            )
        if t.co2_ppm is not None:
            self._post_state(
                f"sensor.eink_{safe_id}_co2",
                int(t.co2_ppm),
                {
                    "friendly_name": f"{room_label}墨水屏 CO2",
                    "unit_of_measurement": "ppm",
                    "device_class": "carbon_dioxide",
                    "state_class": "measurement",
                    **extra,
                },
            )
        if t.battery_pct is not None:
            self._post_state(
                f"sensor.eink_{safe_id}_battery",
                int(t.battery_pct),
                {
                    "friendly_name": f"{room_label}墨水屏 电量",
                    "unit_of_measurement": "%",
                    "device_class": "battery",
                    "state_class": "measurement",
                    **extra,
                },
            )
        if t.rssi_dbm is not None:
            self._post_state(
                f"sensor.eink_{safe_id}_rssi",
                int(t.rssi_dbm),
                {
                    "friendly_name": f"{room_label}墨水屏 蓝牙信号",
                    "unit_of_measurement": "dBm",
                    "device_class": "signal_strength",
                    "state_class": "measurement",
                },
            )

    def _push_mqtt(self, device_id: str, t: TelemetryData) -> None:
        safe_id = self._safe_id(device_id)
        room_label = self.room_names.get(device_id, device_id)
        state_topic = f"eink_dashboard/{device_id}/state"
        cmd_topic = f"eink_dashboard/{device_id}/command"

        if device_id not in self._mqtt_discovered:
            device_block: dict[str, Any] = {
                "identifiers": [f"eink_dashboard_{safe_id}"],
                "name": f"{room_label} 墨水屏看板",
                "manufacturer": "DIY ESP32-C3 + SCD41",
                "model": "4.2\" SSD1683 BWR Dashboard",
                "sw_version": "2.0",
            }
            mac = self.mac_map.get(device_id, "")
            if mac:
                device_block["connections"] = [["mac", mac.lower()]]

            sensors = [
                ("temperature", "温度", "temperature", "°C", "{{ value_json.temperature_c }}", 1, None),
                ("humidity", "湿度", "humidity", "%", "{{ value_json.humidity_pct }}", 1, None),
                ("co2", "CO2", "carbon_dioxide", "ppm", "{{ value_json.co2_ppm }}", 0, None),
                ("battery", "电量", "battery", "%", "{{ value_json.battery_pct }}", 0, None),
                ("rssi", "蓝牙信号", "signal_strength", "dBm", "{{ value_json.rssi_dbm }}", 0, "diagnostic"),
            ]
            for key, cname, dclass, unit, tmpl, prec, ent_cat in sensors:
                cfg_topic = f"homeassistant/sensor/eink_{safe_id}/{key}/config"
                cfg: dict[str, Any] = {
                    "name": cname,
                    "object_id": f"eink_{safe_id}_{key}",
                    "unique_id": f"eink_{safe_id}_{key}",
                    "state_topic": state_topic,
                    "availability_topic": AVAIL_TOPIC,
                    "value_template": tmpl,
                    "device_class": dclass,
                    "unit_of_measurement": unit,
                    "state_class": "measurement",
                    "suggested_display_precision": prec,
                    "expire_after": 600,
                    "device": device_block,
                }
                if ent_cat:
                    cfg["entity_category"] = ent_cat
                self._mqtt_client.publish(cfg_topic, json.dumps(cfg, ensure_ascii=False), qos=1, retain=True)

            # Action Button: press in HA UI to trigger immediate BLE GATT refresh!
            btn_topic = f"homeassistant/button/eink_{safe_id}/refresh/config"
            btn_cfg = {
                "name": "立即刷新墨水屏",
                "object_id": f"eink_{safe_id}_refresh",
                "unique_id": f"eink_{safe_id}_refresh",
                "command_topic": cmd_topic,
                "payload_press": "refresh",
                "availability_topic": AVAIL_TOPIC,
                "icon": "mdi:refresh",
                "device": device_block,
            }
            self._mqtt_client.publish(btn_topic, json.dumps(btn_cfg, ensure_ascii=False), qos=1, retain=True)

            self._mqtt_discovered.add(device_id)
            log.info("Published HA MQTT Auto-Discovery for device '%s' (%s 墨水屏看板)", device_id, room_label)

        payload = {k: v for k, v in t.to_dict().items() if v is not None}
        self._mqtt_client.publish(state_topic, json.dumps(payload, ensure_ascii=False), qos=1, retain=True)

    def close(self) -> None:
        if self._mqtt_client is not None:
            try:
                self._mqtt_client.publish(AVAIL_TOPIC, payload="offline", qos=1, retain=True)
                self._mqtt_client.loop_stop()
                self._mqtt_client.disconnect()
            except Exception:
                pass
