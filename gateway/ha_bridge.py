"""
Home Assistant Telemetry Bridge (REST State Push + optional MQTT Auto-Discovery).

Pushes 60s Temp/RH & 5-min CO2 readings directly into Home Assistant entities:
  - sensor.eink_<device_id>_temperature  (°C, device_class=temperature)
  - sensor.eink_<device_id>_humidity     (%,  device_class=humidity)
  - sensor.eink_<device_id>_co2          (ppm, device_class=carbon_dioxide)
  - sensor.eink_<device_id>_battery      (%,  device_class=battery)
  - sensor.eink_<device_id>_rssi         (dBm, device_class=signal_strength)

Zero extra broker required when HA_URL + HA_TOKEN are set; if MQTT_HOST is also
configured, publishes standard HA MQTT Discovery + state JSON as well.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request
from typing import Any

from .models import TelemetryData

log = logging.getLogger("eink_gateway.ha")


class HomeAssistantBridge:
    """Forwards device telemetry uplinks to Home Assistant (REST API and/or MQTT)."""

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
    ) -> None:
        self.ha_url = ha_url.rstrip("/")
        self.ha_token = ha_token.strip()
        self.mqtt_host = mqtt_host.strip()
        self.mqtt_port = mqtt_port
        self.mqtt_user = mqtt_user
        self.mqtt_pass = mqtt_pass
        self.room_names = room_names or {}
        self._mqtt_client: Any = None
        self._mqtt_discovered: set[str] = set()

        if self.ha_url and self.ha_token:
            log.info("HA REST Telemetry Push enabled -> %s", self.ha_url)
        else:
            log.info("HA REST Telemetry Push inactive (set HA_URL & HA_TOKEN to push states directly; HA can still poll /api/v1/devices/{id}/status)")

        if self.mqtt_host:
            self._init_mqtt()

    @classmethod
    def from_env(cls, room_names: dict[str, str] | None = None) -> "HomeAssistantBridge":
        return cls(
            ha_url=os.environ.get("HA_URL", ""),
            ha_token=os.environ.get("HA_TOKEN", ""),
            mqtt_host=os.environ.get("MQTT_HOST", ""),
            mqtt_port=int(os.environ.get("MQTT_PORT", "1883")),
            mqtt_user=os.environ.get("MQTT_USER", ""),
            mqtt_pass=os.environ.get("MQTT_PASS", ""),
            room_names=room_names,
        )

    def _init_mqtt(self) -> None:
        try:
            import paho.mqtt.client as mqtt  # type: ignore

            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="eink-ha-gateway")
            if self.mqtt_user:
                client.username_pw_set(self.mqtt_user, self.mqtt_pass)
            client.connect_async(self.mqtt_host, self.mqtt_port, keepalive=60)
            client.loop_start()
            self._mqtt_client = client
            log.info("HA MQTT Auto-Discovery enabled -> %s:%d", self.mqtt_host, self.mqtt_port)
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
        safe_id = "".join(c if c.isalnum() or c == "_" else "_" for c in device_id.lower())
        room_label = self.room_names.get(device_id, device_id)

        if self.ha_url and self.ha_token:
            self._push_ha_rest(safe_id, room_label, telemetry, extra_attrs or {})
        if self._mqtt_client is not None:
            self._push_mqtt(safe_id, room_label, telemetry)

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

    def _push_mqtt(self, safe_id: str, room_label: str, t: TelemetryData) -> None:
        state_topic = f"eink_dashboard/{safe_id}/state"
        if safe_id not in self._mqtt_discovered:
            device_block = {
                "identifiers": [f"eink_dashboard_{safe_id}"],
                "name": f"{room_label} 墨水屏看板",
                "manufacturer": "DIY ESP32-C3 + SCD41",
                "model": "4.2\" SSD1683 BWR Dashboard",
            }
            sensors = [
                ("temperature", "温度", "temperature", "°C", "{{ value_json.temperature_c }}"),
                ("humidity", "湿度", "humidity", "%", "{{ value_json.humidity_pct }}"),
                ("co2", "CO2", "carbon_dioxide", "ppm", "{{ value_json.co2_ppm }}"),
                ("battery", "电量", "battery", "%", "{{ value_json.battery_pct }}"),
                ("rssi", "蓝牙信号", "signal_strength", "dBm", "{{ value_json.rssi_dbm }}"),
            ]
            for key, cname, dclass, unit, tmpl in sensors:
                cfg_topic = f"homeassistant/sensor/eink_{safe_id}/{key}/config"
                cfg = {
                    "name": cname,
                    "unique_id": f"eink_{safe_id}_{key}",
                    "state_topic": state_topic,
                    "value_template": tmpl,
                    "device_class": dclass,
                    "unit_of_measurement": unit,
                    "state_class": "measurement",
                    "device": device_block,
                }
                self._mqtt_client.publish(cfg_topic, json.dumps(cfg, ensure_ascii=False), retain=True)
            self._mqtt_discovered.add(safe_id)

        self._mqtt_client.publish(state_topic, json.dumps(t.to_dict()), retain=True)

    def close(self) -> None:
        if self._mqtt_client is not None:
            try:
                self._mqtt_client.loop_stop()
                self._mqtt_client.disconnect()
            except Exception:
                pass
