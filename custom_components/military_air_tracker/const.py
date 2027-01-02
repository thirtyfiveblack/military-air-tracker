"""Constants for Military Air Tracker."""

DOMAIN = "military_air_tracker"
VERSION = "0.4.0"
EVENT_ALERT = f"{DOMAIN}_alert"

CONF_PROVIDER = "provider"
CONF_API_KEY = "api_key"
CONF_INTERVAL = "interval_minutes"
CONF_CALLSIGNS = "callsigns"
CONF_REGISTRATIONS = "registrations"
CONF_SQUAWKS = "squawks"
CONF_DAILY_LIMIT = "daily_request_limit"
CONF_NOTIFY = "notify_action"
CONF_DISCORD = "discord_channel"

# daily_limit 0 means the provider states no daily cap.
PROVIDERS = {
    "adsbfi": {"name": "adsb.fi (free)", "base": "https://opendata.adsb.fi/api/v2", "reg": "registration",
               "squawk": "sqk", "daily_limit": 0, "map": "https://globe.adsb.fi/?icao="},
    "adsblol": {"name": "adsb.lol (free, 500/day without key)", "base": "https://api.adsb.lol/v2", "reg": "registration",
                "squawk": "sqk", "daily_limit": 500, "map": "https://adsb.lol/?icao="},
    "airplaneslive": {"name": "airplanes.live (free)", "base": "https://api.airplanes.live/v2", "reg": "reg",
                      "squawk": "squawk", "daily_limit": 0, "map": "https://globe.airplanes.live/?icao="},
    # Community API: 10,000 requests a month, about 320 a day.
    "adsbx": {"name": "ADS-B Exchange (RapidAPI key)",
              "base": "https://adsbexchange-com1.p.rapidapi.com/v2", "reg": "registration",
              "squawk": "sqk", "daily_limit": 320, "map": "https://globe.adsbexchange.com/?icao="},
}

SQUAWK_KINDS = {"7500": "hijack", "7600": "radio_failure", "7700": "emergency"}
DEFAULT_SQUAWKS = "7500, 7600, 7700"
DEFAULT_INTERVAL = 5
ALERT_EXPIRY_SECONDS = 1800
WATCH_KINDS = ("callsign", "registration")
TRACKED_SOURCE = f"{DOMAIN}_tracked"
