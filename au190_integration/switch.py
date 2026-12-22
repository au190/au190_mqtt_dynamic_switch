from __future__ import annotations

from typing import Any
import voluptuous as vol
import logging

from homeassistant.components.mqtt.switch import MqttSwitch, PLATFORM_SCHEMA_MODERN
from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntry
from homeassistant.const import CONF_UNIQUE_ID
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType

from .base import Au190_Base
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

# Allow all standard MQTT switch options from configuration.yaml
PLATFORM_SCHEMA = vol.Schema(
    {vol.Required("command_topic"): cv.string},
    extra=vol.ALLOW_EXTRA,
)

async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    """Import switch configuration from configuration.yaml."""
    import_data = dict(config)
    import_data.pop("platform", None)
    import_data["entity_type"] = "switch"

    hass.async_create_task(
        hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": SOURCE_IMPORT},
            data=import_data,
        )
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up AU190 MQTT Switch from a ConfigEntry (Discovery or YAML import)."""
    raw_config = dict(entry.data)
    if raw_config.pop("entity_type", "switch") != "switch":
        return

    raw_config.setdefault(CONF_UNIQUE_ID, entry.entry_id)

    # Validate and populate all default MQTT switch options
    mqtt_config = PLATFORM_SCHEMA_MODERN(raw_config)

    async_add_entities([
        Au190_MqttSwitch(
            hass=hass,
            config=mqtt_config,
            config_entry=entry,
        )
    ])


class Au190_MqttSwitch(Au190_Base, MqttSwitch):
    """Extend built-in MqttSwitch with AU190 features."""

    def __init__(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        config_entry: ConfigEntry,
    ) -> None:
        super().__init__(hass, config, config_entry, discovery_data=None)
        self._init_au190(config)