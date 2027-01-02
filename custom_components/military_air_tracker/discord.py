"""Send alerts through Home Assistant's Discord integration."""

from __future__ import annotations

import logging

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import slugify

_LOGGER = logging.getLogger(__name__)

RED, BLUE = 0xD32F2F, 0x1976D2


def discord_actions(hass: HomeAssistant) -> list[str]:
    """notify actions that belong to Discord bots (named after each bot)."""
    names = [slugify(e.title) for e in hass.config_entries.async_entries("discord")]
    return [n for n in names if hass.services.has_service("notify", n)]


async def async_send(hass: HomeAssistant, channels: list[str], alert: dict, country: str) -> None:
    actions = discord_actions(hass)
    if not actions:
        _LOGGER.warning("Discord alert not sent: the Discord integration is not available")
        return
    kind = alert["kind"].replace("_", " ")
    who = alert["callsign"] or alert["registration"] or alert["hex"]
    values = {
        "Registration": alert["registration"],
        "Type": alert.get("description") or alert["type"],
        "Country": country,
        "Squawk": alert["squawk"],
        "Altitude": f"{alert['altitude']:,} ft" if isinstance(alert["altitude"], int) else alert["altitude"],
    }
    embed = {
        "title": f"{kind.capitalize()}: {who}",
        "url": alert["url"],
        "color": BLUE if alert["kind"] in ("callsign", "registration") else RED,
        "fields": [{"name": k, "value": str(v), "inline": True} for k, v in values.items() if v],
    }
    if alert["country"] != "ZZ":
        embed["thumbnail"] = {"url": f"https://flagcdn.com/w80/{alert['country'].lower()}.png"}
    try:
        await hass.services.async_call("notify", actions[0], {
            "message": f"Aircraft alert: {kind} {who}", "target": channels,
            "data": {"embed": embed},
        }, blocking=True)
    except HomeAssistantError as err:
        _LOGGER.warning("Discord alert not sent: %s", err)
