# Military Air Tracker

Home Assistant integration: military aircraft counts by country and type over time, watched callsigns, and 7500/7600/7700 squawks, worldwide.

## Install

**Marketplace (Home Assistant 2026.11+)**
1. Create a public GitHub repository and push the contents of this folder to its root.
2. In `custom_components/military_air_tracker/manifest.json`, replace `YOUR_GITHUB_USER`.
3. Settings → Marketplace → add the repository by link, then Install.

**Manual:** copy `custom_components/military_air_tracker` into `/config/custom_components/` and restart Home Assistant.

Then Settings → Devices & services → Add integration → **Military Air Tracker**.
On a dashboard, Add card → **Military Air Tracker** (refresh the browser once after setup).

## Tracked aircraft

Enter callsigns or registrations under Configure, then add the **Tracked Aircraft** card. These can be military or civil. Exact values are searched worldwide (one request each per poll); patterns with * only match military and watched-squawk aircraft.

## Discord alerts

Set up Home Assistant's Discord integration, then enter a channel ID under Configure. The bot needs permission to post and embed links in that channel. Discord alerts are sent as well as the notify action.

## Data sources

| Source | Key | Notes |
|---|---|---|
| adsb.fi (default) | none | 1 request/second, personal use, attribution required: https://adsb.fi |
| adsb.lol | optional | 500 requests/day without a key, more with one. ODbL |
| airplanes.live | none | non-commercial |
| ADS-B Exchange | RapidAPI key | US$10/month for 10,000 requests. A website premium account is a separate thing |

Each poll uses 1 request, plus 1 per watched squawk, plus 1 per exact callsign.
The interval is stretched automatically to fit a daily limit.

## What you get

- Dashboard card with country flags (from flagcdn.com), Wikipedia lookups for aircraft types, and a map of flagged aircraft

- `sensor.military_air_tracker_airborne` and `..._unique_today`, with per-country and per-type lists
- Safety binary sensors for each watched squawk and for watched callsigns
- Event `military_air_tracker_alert` once per new match (kind, hex, callsign, type, country, squawk, position, url)
- Hourly long-term statistics `military_air_tracker:total`, `:country_us`, `:type_c17`, usable in the Statistics graph card

## SQL (MariaDB recorder)

```sql
SELECT FROM_UNIXTIME(s.start_ts) AS hour, m.name, s.mean, s.min, s.max
FROM statistics s JOIN statistics_meta m ON m.id = s.metadata_id
WHERE m.source = 'military_air_tracker' AND m.statistic_id LIKE '%:country_%'
ORDER BY s.start_ts DESC, s.mean DESC;
```

## Limits

- "Military" is the data source's aircraft database flag. Aircraft that are not transmitting, or not flagged, are missed.
- Coverage depends on volunteer receivers, so oceans and some regions are thin.
- Country is where the ICAO address is allocated, not necessarily the operator.
- 7500/7700 are often set by mistake. Treat an alert as something to check, not as confirmed.
- Hours when Home Assistant or the source is down are gaps.
