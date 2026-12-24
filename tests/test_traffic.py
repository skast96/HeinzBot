import datetime
import io
import json

import pytest
import requests

from modules.traffic_bot import TrafficBot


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
        seen["data"] = json.loads(kwargs["data"])
        return _json_response(url, payload)

    monkeypatch.setattr("utils.http.requests.request", fake_request)
    now = datetime.datetime(2026, 12, 24, 16, 0, tzinfo=datetime.UTC)
    result = await TrafficBot().gatherOeamtcData("Salzburg", now=now)

    assert seen["method"] == "POST"
    assert "oeamtc.at/verkehrsservice/proxy.php" in seen["url"]
    assert seen["data"] == {"region": {"values": ["Salzburg"]}}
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
