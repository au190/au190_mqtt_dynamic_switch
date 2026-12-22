from __future__ import annotations

import json
from typing import Any

from homeassistant import config_entries
from homeassistant.const import CONF_NAME, CONF_UNIQUE_ID
from homeassistant.helpers.service_info.mqtt import MqttServiceInfo

from .const import DOMAIN


class Au190IntegrationConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle config flow for AU190 MQTT Integration (Discovery and YAML import)."""

    VERSION = 1

    def __init__(self) -> None:
        self._discovery_data: dict[str, Any] = {}
        self._title: str = "AU190 MQTT Integration"

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Handle manual setup from UI (not supported, use YAML or MQTT discovery)."""
        return self.async_abort(reason="yaml_or_discovery_only")

    async def async_step_mqtt(
        self, discovery_info: MqttServiceInfo
    ) -> config_entries.ConfigFlowResult:
        """Handle a flow initialized by MQTT discovery."""
        if not discovery_info.payload:
            return self.async_abort(reason="invalid_discovery_info")

        try:
            payload = json.loads(discovery_info.payload)
        except json.JSONDecodeError:
            return self.async_abort(reason="invalid_discovery_info")

        if not isinstance(payload, dict) or "command_topic" not in payload:
            return self.async_abort(reason="invalid_discovery_info")

        # Detect entity_type from discovery topic or payload if not explicitly set
        if "entity_type" not in payload:
            if (
                discovery_info.topic.startswith("au190/light/")
                or "brightness_command_topic" in payload
            ):
                payload["entity_type"] = "light"
            else:
                payload["entity_type"] = "switch"

        unique_id = payload.get(CONF_UNIQUE_ID) or payload["command_topic"]
        await self.async_set_unique_id(str(unique_id))
        self._abort_if_unique_id_configured(updates=payload)

        self._title = payload.get(CONF_NAME) or str(unique_id)
        self._discovery_data = payload

        self.context["title_placeholders"] = {"name": self._title}

        return await self.async_step_mqtt_confirm()

    async def async_step_mqtt_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Confirm MQTT discovery with one click (no input fields)."""
        if user_input is not None:
            return self.async_create_entry(
                title=self._title,
                data=self._discovery_data,
            )

        return self.async_show_form(
            step_id="mqtt_confirm",
            description_placeholders={"name": self._title},
        )

    async def async_step_import(
        self, import_data: dict[str, Any]
    ) -> config_entries.ConfigFlowResult:
        """Handle import from configuration.yaml."""
        if "command_topic" not in import_data:
            return self.async_abort(reason="invalid_discovery_info")

        unique_id = import_data.get(CONF_UNIQUE_ID) or import_data["command_topic"]
        await self.async_set_unique_id(str(unique_id))
        self._abort_if_unique_id_configured(updates=import_data)

        title = import_data.get(CONF_NAME) or str(unique_id)
        return self.async_create_entry(
            title=title,
            data=import_data,
        )