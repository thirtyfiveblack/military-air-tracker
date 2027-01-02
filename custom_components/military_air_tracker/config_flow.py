"""UI setup and options."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector

from .const import (
    CONF_API_KEY, CONF_CALLSIGNS, CONF_DAILY_LIMIT, CONF_DISCORD, CONF_INTERVAL, CONF_NOTIFY, CONF_PROVIDER,
    CONF_REGISTRATIONS, CONF_SQUAWKS, DEFAULT_INTERVAL, DEFAULT_SQUAWKS, DOMAIN, PROVIDERS,
)
from .coordinator import ApiError, fetch
from .discord import discord_actions
from .model import split_list


def _schema(hass: HomeAssistant, current: dict[str, Any]) -> vol.Schema:
    def suggested(key: str, default: Any = "") -> dict:
        return {"suggested_value": current.get(key, default)}

    notify = [f"notify.{name}" for name in sorted(hass.services.async_services().get("notify", {}))
              if name != "send_message" and name not in discord_actions(hass)]
    return vol.Schema({
        vol.Required(CONF_PROVIDER, default=current.get(CONF_PROVIDER, "adsbfi")):
            selector.SelectSelector(selector.SelectSelectorConfig(options=[
                selector.SelectOptionDict(value=k, label=v["name"]) for k, v in PROVIDERS.items()])),
        vol.Optional(CONF_API_KEY, description=suggested(CONF_API_KEY)):
            selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
        vol.Required(CONF_INTERVAL, default=current.get(CONF_INTERVAL, DEFAULT_INTERVAL)):
            vol.All(vol.Coerce(int), vol.Range(min=1, max=60)),
        vol.Optional(CONF_SQUAWKS, description=suggested(CONF_SQUAWKS, DEFAULT_SQUAWKS)): str,
        vol.Optional(CONF_CALLSIGNS, description=suggested(CONF_CALLSIGNS)): str,
        vol.Optional(CONF_REGISTRATIONS, description=suggested(CONF_REGISTRATIONS)): str,
        vol.Optional(CONF_DAILY_LIMIT, description=suggested(CONF_DAILY_LIMIT, None)):
            vol.All(vol.Coerce(int), vol.Range(min=0)),
        vol.Optional(CONF_NOTIFY, description=suggested(CONF_NOTIFY)):
            selector.SelectSelector(selector.SelectSelectorConfig(options=notify, custom_value=True)),
        vol.Optional(CONF_DISCORD, description=suggested(CONF_DISCORD)): str,
    })


async def _validate(hass: HomeAssistant, data: dict[str, Any]) -> str | None:
    if data[CONF_PROVIDER] == "adsbx" and not data.get(CONF_API_KEY):
        return "key_required"
    if channels := split_list(data.get(CONF_DISCORD)):
        if not all(c.isdigit() and len(c) >= 15 for c in channels):
            return "bad_channel"
        if not discord_actions(hass):
            return "no_discord"
    try:
        await fetch(hass, data[CONF_PROVIDER], data.get(CONF_API_KEY, ""), "mil")
    except ApiError:
        return "cannot_connect"
    return None


class TrackerConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors = {}
        if user_input is not None:
            if error := await _validate(self.hass, user_input):
                errors["base"] = error
            else:
                return self.async_create_entry(title="Military Air Tracker", data=user_input)
        return self.async_show_form(
            step_id="user", data_schema=_schema(self.hass, user_input or {}), errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return TrackerOptionsFlow()


class TrackerOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors = {}
        if user_input is not None:
            if error := await _validate(self.hass, user_input):
                errors["base"] = error
            else:
                # Blank fields must override the original setup values.
                blank = {CONF_API_KEY: "", CONF_SQUAWKS: "", CONF_CALLSIGNS: "", CONF_REGISTRATIONS: "", CONF_NOTIFY: "",
                         CONF_DISCORD: ""}
                return self.async_create_entry(data=blank | user_input)
        current = user_input or dict(self.config_entry.options or self.config_entry.data)
        return self.async_show_form(
            step_id="init", data_schema=_schema(self.hass, current), errors=errors)
