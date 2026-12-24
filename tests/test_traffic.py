import datetime
import io
import json

import pytest
import requests

import heinz_bot
from modules.traffic_bot import LIFE_RADIO_TRAFFIC_URL, TrafficBot
from tests.conftest import command_update, texts


def _json_response(url, payload, status_code=200):
    response = requests.Response()
    response.url = url
    response.status_code = status_code
    response.headers["Content-Type"] = "application/json"
    response.raw = io.BytesIO(json.dumps(payload).encode())
    return response


@pytest.mark.parametrize("raw, expected", [
    (None, "Oberösterreich"),
    ("", "Oberösterreich"),
    ("oö", "Oberösterreich"),
    (" wien ", "Wien"),
    ("STMK", "Steiermark"),
    ("Kärnten", "Kärnten"),
    ("noe", "Niederösterreich"),
    ("s", "Salzburg"),
    ("t", "Tirol"),
    ("b", "Burgenland"),
    ("v", "Vorarlberg"),
    ("unknown", "Oberösterreich"),
])
def test_resolve_region_maps_states_case_insensitively(raw, expected):
    assert TrafficBot.resolve_region(raw) == expected


async def test_oeamtc_fetches_sorts_formats_in_vienna_time_and_limits_to_4(monkeypatch):
    seen = {}
    items = [
        {
            "header": {"lastUpdated": f"2026-12-24T1{i}:00:00Z"},
            "categorization": {"type": kind},
            "road": {"routeId": f"A{i}"},
            "description": {
                "shortDescription": f"A{i} Strecke ({i})",
                "longDescription": f"Meldung #{i} - Test!",
            },
        }
        for i, kind in enumerate(["Baustelle", "Sperre", "Stau", "Schneeketten", "Verkehr"])
    ]
    payload = {
        "status": {"http_code": 200},
        "contents": {
            "header": {"lastImported": "2026-12-24T15:30:00Z"},
            "data": items,
        },
    }

    def fake_request(method, url, **kwargs):
        seen["method"] = method
        seen["url"] = url
        seen["params"] = kwargs["params"]
        seen["data"] = json.loads(kwargs["data"])
        return _json_response(url, payload)

    monkeypatch.setattr("utils.http.requests.request", fake_request)
    now = datetime.datetime(2026, 12, 24, 16, 0, tzinfo=datetime.UTC)
    result = await TrafficBot().gatherOeamtcData("nö", now=now)

    assert seen["method"] == "POST"
    assert "oeamtc.at/verkehrsservice/proxy.php" in seen["url"]
    assert seen["data"] == {"region": {"values": ["Niederösterreich"]}}
    # The proxy caches by this URL only, and rejects umlauts that are not encoded
    assert seen["params"]["url"].endswith("&region=Nieder%C3%B6sterreich")
    assert "16:30" in result  # 15:30Z -> 16:30 Europe/Vienna
    assert "A4" in result and "A1" in result
    assert "A0" not in result  # oldest 5th entry excluded
    assert "❄️ " in result  # Schneeketten icon
    assert "veraltet" not in result
    assert r"\(4\)" in result and r"Test\!" in result  # MarkdownV2 escaped


async def test_oeamtc_warns_when_newest_entry_is_stale(monkeypatch):
    payload = {
        "status": {"http_code": 200},
        "contents": {
            "header": {"lastImported": "2026-12-24T15:00:00Z"},
            "data": [{
                "header": {"lastUpdated": "2026-10-29T09:59:00Z"},
                "categorization": {"type": "Sperre"},
                "road": {"routeId": "A1"},
                "description": {"shortDescription": "A1", "longDescription": "Alt"},
            }],
        },
    }
    monkeypatch.setattr("utils.http.requests.request", lambda m, u, **kw: _json_response(u, payload))
    now = datetime.datetime(2026, 12, 24, 16, 0, tzinfo=datetime.UTC)
    result = await TrafficBot().gatherOeamtcData("oö", now=now)
    assert "veraltet" in result


async def test_oeamtc_empty_data_returns_keine_meldungen(monkeypatch):
    payload = {
        "status": {"http_code": 200},
        "contents": {"header": {"lastImported": "2026-12-24T15:30:00Z"}, "data": []},
    }
    monkeypatch.setattr("utils.http.requests.request", lambda m, u, **kw: _json_response(u, payload))
    now = datetime.datetime(2026, 12, 24, 16, 0, tzinfo=datetime.UTC)
    result = await TrafficBot().gatherOeamtcData("wien", now=now)
    assert "keine Meldungen" in result


async def test_oeamtc_raises_on_inner_proxy_error(monkeypatch):
    payload = {"status": {"http_code": 500}, "contents": "backend fault"}
    monkeypatch.setattr("utils.http.requests.request", lambda m, u, **kw: _json_response(u, payload))
    with pytest.raises(RuntimeError, match="500"):
        await TrafficBot().gatherOeamtcData("oö")


async def test_life_radio_no_reports(monkeypatch):
    seen = {}
    payload = {
        "quelle": "radiotraffic",
        "geisterfahrer": None,
        "stand": "2026-12-24T16:36:01.381Z",
        "anzahl": 0,
        "meldungen": [],
    }

    def fake_request(method, url, **kwargs):
        seen["method"] = method
        seen["url"] = url
        return _json_response(url, payload)

    monkeypatch.setattr("utils.http.requests.request", fake_request)
    now = datetime.datetime(2026, 12, 24, 16, 40, tzinfo=datetime.UTC)
    result = await TrafficBot().gatherLifeRadioData(now=now)
    assert seen["url"] == "https://www.liferadio.at/wp-json/radio/v1/verkehr"
    assert "17:36" in result  # 16:36Z -> 17:36 Europe/Vienna
    assert "keine Meldungen" in result
    assert "veraltet" not in result


async def test_life_radio_renders_geisterfahrer_and_mixed_entries(monkeypatch):
    payload = {
        "geisterfahrer": {"strasse": "A1", "text": "Geisterfahrer bei Linz!"},
        "stand": "2026-12-24T16:30:00Z",
        "meldungen": [
            {"strasse": "A7", "text": "Stau Richtung Freistadt (3 km)"},
            {"titel": "B139", "beschreibung": "Unfall bei Traun"},
            "Freitext-Meldung",
        ],
    }
    monkeypatch.setattr("utils.http.requests.request", lambda m, u, **kw: _json_response(u, payload))
    now = datetime.datetime(2026, 12, 24, 16, 40, tzinfo=datetime.UTC)
    result = await TrafficBot().gatherLifeRadioData(now=now)
    assert "Geisterfahrer" in result
    assert "A7" in result and r"\(3 km\)" in result
    assert "B139" in result and "Unfall bei Traun" in result
    assert r"Freitext\-Meldung" in result


async def test_life_radio_warns_when_stand_is_stale(monkeypatch):
    payload = {
        "geisterfahrer": None,
        "stand": "2026-12-20T10:00:00Z",
        "meldungen": [],
    }
    monkeypatch.setattr("utils.http.requests.request", lambda m, u, **kw: _json_response(u, payload))
    now = datetime.datetime(2026, 12, 24, 16, 40, tzinfo=datetime.UTC)
    result = await TrafficBot().gatherLifeRadioData(now=now)
    assert "veraltet" in result


@pytest.fixture
async def app(telegram):
    application = heinz_bot.build_application("1:test")
    await application.initialize()
    yield application
    await application.shutdown()


def _fresh_iso():
    return datetime.datetime.now(datetime.UTC).isoformat().replace("+00:00", "Z")


def _oeamtc_sample_payload():
    now_iso = _fresh_iso()
    return {
        "status": {"http_code": 200},
        "contents": {
            "header": {"lastImported": now_iso},
            "data": [{
                "header": {"lastUpdated": now_iso},
                "categorization": {"type": "Stau"},
                "road": {"routeId": "A1"},
                "description": {"shortDescription": "West Autobahn", "longDescription": "Stau bei Linz (2 km)"},
            }],
        },
    }


def _life_radio_sample_payload():
    return {"geisterfahrer": None, "stand": _fresh_iso(), "meldungen": []}


@pytest.mark.parametrize("command", ["/traffic", "/traffic oö", "/traffic  OÖ "])
async def test_traffic_command_upper_austria_includes_both_sources(app, telegram, monkeypatch, command):
    def fake_request(method, url, **kwargs):
        if url == LIFE_RADIO_TRAFFIC_URL:
            return _json_response(url, _life_radio_sample_payload())
        return _json_response(url, _oeamtc_sample_payload())

    monkeypatch.setattr("utils.http.requests.request", fake_request)
    await app.process_update(command_update(app.bot, command))
    method, params, _ = telegram[-1]
    assert method == "sendMessage"
    assert params["parse_mode"] == "MarkdownV2"
    assert "*ÖAMTC*" in params["text"]
    assert "*Life Radio*" in params["text"]
    assert r"\(2 km\)" in params["text"]


async def test_traffic_command_other_state_omits_life_radio(app, telegram, monkeypatch):
    called_urls = []

    def fake_request(method, url, **kwargs):
        called_urls.append(url)
        return _json_response(url, _oeamtc_sample_payload())

    monkeypatch.setattr("utils.http.requests.request", fake_request)
    await app.process_update(command_update(app.bot, "/traffic Salzburg"))
    assert "*ÖAMTC*" in texts(telegram)[-1]
    assert "*Life Radio*" not in texts(telegram)[-1]
    assert LIFE_RADIO_TRAFFIC_URL not in called_urls


async def test_traffic_command_falls_back_when_life_radio_fails(app, telegram, monkeypatch):
    def fake_request(method, url, **kwargs):
        if url == LIFE_RADIO_TRAFFIC_URL:
            raise requests.ConnectionError("unreachable")
        return _json_response(url, _oeamtc_sample_payload())

    monkeypatch.setattr("utils.http.requests.request", fake_request)
    await app.process_update(command_update(app.bot, "/traffic"))
    reply = texts(telegram)[-1]
    assert "*ÖAMTC*" in reply
    assert "West Autobahn" in reply
    assert "*Life Radio*" in reply
    assert "grod ned erreichbar" in reply


async def test_traffic_command_description_does_not_claim_rss(app, telegram):
    await app.process_update(command_update(app.bot, "/help traffic"))
    help_text = texts(telegram)[-1]
    assert "ÖAMTC" in help_text and "Life Radio" in help_text
    assert "RSS" not in help_text


async def test_oeamtc_missing_last_imported_shows_question_mark(monkeypatch):
    payload = {
        "status": {"http_code": 200},
        "contents": {"header": {}, "data": []},
    }
    monkeypatch.setattr("utils.http.requests.request", lambda m, u, **kw: _json_response(u, payload))
    now = datetime.datetime(2026, 12, 24, 16, 0, tzinfo=datetime.UTC)
    result = await TrafficBot().gatherOeamtcData("oö", now=now)
    assert "Verkehrsupdate von _?_" in result
    assert "17:00" not in result


async def test_life_radio_handles_geisterfahrer_list_and_none_entries(monkeypatch):
    payload = {
        "geisterfahrer": [
            {"strasse": "A1", "text": "Richtung Wien"},
            {"strasse": "A7", "text": "Richtung Linz"},
        ],
        "stand": "2026-12-24T16:30:00Z",
        "meldungen": [None, {"strasse": "B1", "text": "Stau"}],
    }
    monkeypatch.setattr("utils.http.requests.request", lambda m, u, **kw: _json_response(u, payload))
    now = datetime.datetime(2026, 12, 24, 16, 40, tzinfo=datetime.UTC)
    result = await TrafficBot().gatherLifeRadioData(now=now)
    assert "🚨 GEISTERFAHRER: A1: Richtung Wien" in result
    assert "🚨 GEISTERFAHRER: A7: Richtung Linz" in result
    assert "[{" not in result
    assert "None" not in result


async def test_traffic_command_stays_within_telegram_4096_char_limit(app, telegram, monkeypatch):
    now_iso = _fresh_iso()
    long_life_radio = {
        "geisterfahrer": None,
        "stand": now_iso,
        "meldungen": [
            {"strasse": f"B{i}", "text": f"Langer Stau-Text ({i}). " + ("x!-" * 120)}
            for i in range(30)
        ],
    }

    def fake_request(method, url, **kwargs):
        if url == LIFE_RADIO_TRAFFIC_URL:
            return _json_response(url, long_life_radio)
        return _json_response(url, _oeamtc_sample_payload())

    monkeypatch.setattr("utils.http.requests.request", fake_request)
    await app.process_update(command_update(app.bot, "/traffic"))
    reply = texts(telegram)[-1]
    assert "*ÖAMTC*" in reply and "*Life Radio*" in reply
    assert len(reply) <= 4096


def _oeamtc_payload(*items):
    return {"status": {"http_code": 200},
            "contents": {"header": {"lastImported": "2026-12-24T15:30:00Z"}, "data": list(items)}}


def _oeamtc_item(text, regions=("Wien", "Österreich"), start=None, stop=None):
    return {"header": {"lastUpdated": "2026-12-24T15:00:00Z"}, "categorization": {"type": "Sperre"},
            "road": {"routeId": "A23"}, "description": {"shortDescription": text, "longDescription": None},
            "location": {"regions": list(regions)}, "validity": {"startTime": start, "stopTime": stop}}


async def test_oeamtc_never_shows_another_state(monkeypatch):
    payload = _oeamtc_payload(_oeamtc_item("Tauern", regions=("Salzburg", "Österreich")))
    monkeypatch.setattr("utils.http.requests.request", lambda m, u, **kw: _json_response(u, payload))
    with pytest.raises(RuntimeError, match="Wien"):
        await TrafficBot().gatherOeamtcData("wien")


async def test_oeamtc_only_shows_entries_that_are_valid_now(monkeypatch):
    payload = _oeamtc_payload(
        _oeamtc_item("Aktuell", start="2026-12-01T00:00:00Z", stop="2026-12-30T00:00:00Z"),
        _oeamtc_item("Unbefristet"),
        _oeamtc_item("Zukunft", start="2027-02-01T00:00:00Z"),
        _oeamtc_item("Vorbei", stop="2026-12-24T12:00:00Z"),
    )
    monkeypatch.setattr("utils.http.requests.request", lambda m, u, **kw: _json_response(u, payload))
    now = datetime.datetime(2026, 12, 24, 16, 0, tzinfo=datetime.UTC)
    result = await TrafficBot().gatherOeamtcData("wien", now=now)
    assert "Aktuell" in result and "Unbefristet" in result
    assert "Zukunft" not in result and "Vorbei" not in result


async def test_traffic_command_still_sends_life_radio_when_oeamtc_fails(app, telegram, monkeypatch):
    def fake_request(method, url, **kwargs):
        if url == LIFE_RADIO_TRAFFIC_URL:
            return _json_response(url, _life_radio_sample_payload())
        raise requests.ConnectionError("unreachable")

    monkeypatch.setattr("utils.http.requests.request", fake_request)
    await app.process_update(command_update(app.bot, "/traffic"))
    reply = texts(telegram)[-1]
    assert "*ÖAMTC*\ngrod ned erreichbar" in reply
    assert "*Life Radio*" in reply and "keine Meldungen" in reply
