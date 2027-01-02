from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry, async_capture_events, async_mock_service)
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.military_air_tracker import coordinator as co
from custom_components.military_air_tracker.countries import RANGES, country_for
from custom_components.military_air_tracker.model import HourBucket

DOMAIN = "military_air_tracker"

MIL = [
    {"hex": "ae1234", "flight": "RCH123  ", "t": "C17", "dbFlags": 1, "alt_baro": 30000, "squawk": "1200"},
    {"hex": "ae5678", "flight": "TEST1", "t": "K35R", "dbFlags": 1, "alt_baro": 25000},
    {"hex": "7cf000", "flight": "ASY1", "t": "C17", "dbFlags": 1, "alt_baro": 20000},
    {"hex": "43c000", "t": "A400", "dbFlags": 1, "alt_baro": "ground"},
    {"hex": "43c001", "t": "A400", "dbFlags": 1, "alt_baro": 10000, "seen": 500},
]
HIJACK = [{"hex": "400001", "flight": "BAW1", "t": "B772", "squawk": "7500", "alt_baro": 35000, "lat": 51.5, "lon": -0.1}]


class Source:
    def __init__(self):
        self.data = {"mil": MIL, "sqk/7500": HIJACK}
        self.fail = set()

    async def __call__(self, hass, provider, key, path):
        if path in self.fail:
            raise co.ApiError(f"HTTP 429 from {path}")
        return self.data.get(path, [])


@pytest.fixture
def source(recorder_mock, enable_custom_integrations):
    src = Source()
    with patch.object(co, "fetch", src), patch(
        "custom_components.military_air_tracker.config_flow.fetch", src
    ), patch.object(co, "REQUEST_SPACING", 0):
        yield src


def test_countries():
    assert [country_for(h) for h in ("ae1234", "7cf000", "43c000", "c2b000", "~abc", "f00000")] == [
        "US", "AU", "GB", "CA", "ZZ", "ZZ"]
    assert all(a[1] < b[0] for a, b in zip(RANGES, RANGES[1:]))  # no overlaps


def test_bucket_zero_fills():
    now = dt_util.utcnow()
    bucket = HourBucket()
    bucket.add(now, {"a": 4}, set())
    bucket.add(now, {"b": 2}, {"a"})
    assert bucket.rows() == {"a": {"mean": 2, "min": 0, "max": 4}, "b": {"mean": 1, "min": 0, "max": 2}}


async def test_end_to_end(source, hass: HomeAssistant):
    events = async_capture_events(hass, f"{DOMAIN}_alert")
    calls = async_mock_service(hass, "notify", "phone")
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {
        "provider": "adsbfi", "interval_minutes": 5, "squawks": "7500, 7600, 7700",
        "callsigns": "rch*", "notify_action": "notify.phone"})
    await hass.async_block_till_done()
    assert result["type"] == "create_entry"

    air = hass.states.get("sensor.military_air_tracker_airborne")
    assert air.state == "3"  # ground and stale aircraft excluded
    assert air.attributes["on_ground"] == 1
    assert {c["code"]: c["count"] for c in air.attributes["by_country"]} == {"US": 2, "AU": 1}
    assert {t["code"]: t["count"] for t in air.attributes["by_type"]} == {"C17": 2, "K35R": 1}
    assert hass.states.get("binary_sensor.military_air_tracker_hijack_squawk").state == "on"
    assert hass.states.get("binary_sensor.military_air_tracker_emergency_squawk").state == "off"
    assert hass.states.get("binary_sensor.military_air_tracker_watched_callsign").state == "on"
    assert sorted(e.data["kind"] for e in events) == ["callsign", "hijack"]
    assert len(calls) == 2

    markers = hass.states.async_all("geo_location")
    assert [(m.attributes["source"], m.attributes["latitude"]) for m in markers] == [(DOMAIN, 51.5)]

    await async_wait_recording_done(hass)
    stats = await hass.async_add_executor_job(
        statistics_during_period, hass, dt_util.utcnow().replace(minute=0, second=0, microsecond=0),
        None, {f"{DOMAIN}:total", f"{DOMAIN}:country_us", f"{DOMAIN}:type_c17"}, "hour", None, {"mean"})
    assert stats[f"{DOMAIN}:total"][0]["mean"] == 3
    assert stats[f"{DOMAIN}:country_us"][0]["mean"] == 2
    assert stats[f"{DOMAIN}:type_c17"][0]["mean"] == 2

    # A failed squawk query keeps the alert and does not notify again.
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    source.fail = {"sqk/7500"}
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.military_air_tracker_hijack_squawk").state == "on"
    assert len(events) == 2

    # Survives a reload without re-alerting.
    source.fail = set()
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert len(events) == 2

    # Main feed failing marks entities unavailable, not zero.
    source.fail = {"mil"}
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.military_air_tracker_airborne").state == "unavailable"

    # Markers disappear once the squawk clears.
    source.data["sqk/7500"] = []
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.async_all("geo_location") == []

    # Clearing callsigns in options sticks.
    source.fail = set()
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(
        flow["flow_id"], {"provider": "adsbfi", "interval_minutes": 10, "squawks": "7700"})
    await hass.async_block_till_done()
    assert entry.runtime_data.callsigns == [] and entry.runtime_data.paths == ["mil", "sqk/7700"]


async def test_limits_and_unchecked_squawk(source, hass: HomeAssistant):
    source.fail = {"sqk/7500"}
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {"provider": "adsbx"})
    assert result["errors"] == {"base": "key_required"}
    await hass.config_entries.flow.async_configure(flow["flow_id"], {
        "provider": "adsbx", "api_key": "k", "interval_minutes": 5, "squawks": "7500,7600,7700"})
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.runtime_data.interval_minutes == 18
    assert hass.states.get("binary_sensor.military_air_tracker_hijack_squawk").state == "unknown"


async def test_requests_are_spaced(hass: HomeAssistant):
    start = hass.loop.time()
    with patch.object(co, "REQUEST_SPACING", 0.2):
        await co._throttle(hass)
        await co._throttle(hass)
    assert hass.loop.time() - start >= 0.19


CIVIL = {"hex": "7c0001", "flight": "QFA1", "r": "VH-OQA", "t": "A388", "alt_baro": 37000,
         "gs": 480, "lat": -30.0, "lon": 140.0}


async def test_tracked_registration(source, hass: HomeAssistant):
    calls = async_mock_service(hass, "notify", "phone")
    events = async_capture_events(hass, f"{DOMAIN}_alert")
    source.data["sqk/7500"] = []
    source.data["registration/VH-OQA"] = [CIVIL]
    source.data["callsign/QFA1"] = [CIVIL]
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    await hass.config_entries.flow.async_configure(flow["flow_id"], {
        "provider": "adsbfi", "interval_minutes": 5, "callsigns": "qfa1",
        "registrations": "vh-oqa, VH-ZZZ", "notify_action": "notify.phone"})
    await hass.async_block_till_done()

    # Civil aircraft never count as military.
    assert hass.states.get("sensor.military_air_tracker_airborne").state == "3"
    tracked = hass.states.get("sensor.military_air_tracker_tracked_aircraft")
    assert tracked.state == "1"
    assert [(e["pattern"], e["status"]) for e in tracked.attributes["entries"]] == [
        ("QFA1", "airborne"), ("VH-OQA", "airborne"), ("VH-ZZZ", "not_seen")]
    assert hass.states.get("binary_sensor.military_air_tracker_watched_registration").state == "on"
    assert len(calls) == 1 and len(events) == 1  # matched twice, told once
    markers = hass.states.async_all("geo_location")
    assert [m.attributes["source"] for m in markers] == [f"{DOMAIN}_tracked"]

    # Landed out of coverage: keeps the last sighting and removes the marker.
    source.data["registration/VH-OQA"] = []
    source.data["callsign/QFA1"] = []
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    rows = hass.states.get("sensor.military_air_tracker_tracked_aircraft").attributes["entries"]
    assert rows[1]["status"] == "not_seen" and rows[1]["type"] == "A388" and rows[1]["last_seen"]
    assert hass.states.async_all("geo_location") == []


async def test_discord_alerts(source, hass: HomeAssistant):
    MockConfigEntry(domain="discord", title="Test-Bot").add_to_hass(hass)
    phone = async_mock_service(hass, "notify", "phone")
    discord = async_mock_service(hass, "notify", "test_bot")
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    data = {"provider": "adsbfi", "interval_minutes": 5, "squawks": "7500",
            "notify_action": "notify.phone", "discord_channel": "general"}
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], data)
    assert result["errors"] == {"base": "bad_channel"}
    await hass.config_entries.flow.async_configure(
        flow["flow_id"], data | {"discord_channel": "123456789012345678"})
    await hass.async_block_till_done()
    assert len(phone) == 1 and len(discord) == 1
    sent = discord[0].data
    assert sent["target"] == ["123456789012345678"]
    assert sent["data"]["embed"]["title"] == "Hijack: BAW1"
    assert {"name": "Altitude", "value": "35,000 ft", "inline": True} in sent["data"]["embed"]["fields"]


@pytest.mark.parametrize(("statuses", "ok"), [((429, 200), True), ((429, 429), False)])
async def test_retries_429_once(hass: HomeAssistant, aioclient_mock, statuses, ok):
    from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

    replies = iter(statuses)

    async def reply(method, url, data):
        return AiohttpClientMockResponse(
            method, url, status=next(replies), json={"ac": []}, headers={"Retry-After": "0"})

    url = "https://opendata.adsb.fi/api/v2/mil"
    aioclient_mock.get(url, side_effect=reply)
    with patch.object(co, "REQUEST_SPACING", 0):
        if ok:
            assert await co.fetch(hass, "adsbfi", "", "mil") == []
        else:
            with pytest.raises(co.ApiError):
                await co.fetch(hass, "adsbfi", "", "mil")
    assert aioclient_mock.call_count == 2
