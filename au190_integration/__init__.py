from __future__ import annotations

from typing import Any
import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_ENTITY_ID, Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN

PLATFORMS = [Platform.SWITCH, Platform.LIGHT]

AU190_SERVICE_SCHEMA = cv.make_entity_service_schema(
    {
        vol.Required("fc"): vol.Coerce(int),
        vol.Optional("au190"): dict,
    }
)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Integráció betöltése."""
    hass.data.setdefault(DOMAIN, set())

    if not hass.services.has_service(DOMAIN, "au190"):
        async def handle_au190(call: ServiceCall) -> None:
            entity_ids = call.data.get(ATTR_ENTITY_ID, [])
            if isinstance(entity_ids, str):
                entity_ids = [entity_ids]

            service_kwargs: dict[str, Any] = {"fc": call.data["fc"]}
            if "au190" in call.data:
                service_kwargs["au190"] = call.data["au190"]

            for entity in list(hass.data.get(DOMAIN, set())):
                if entity.entity_id in entity_ids:
                    await entity.async_au190(**service_kwargs)

        hass.services.async_register(
            DOMAIN,
            "au190",
            handle_au190,
            schema=AU190_SERVICE_SCHEMA,
        )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Integráció eltávolítása."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok and not hass.data.get(DOMAIN):
        hass.services.async_remove(DOMAIN, "au190")
    return unload_ok