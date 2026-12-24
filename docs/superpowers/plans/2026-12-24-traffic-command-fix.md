# Traffic Command Fix Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix `/traffic` (Issue #2) by switching ÖAMTC and Life Radio to their live keyless JSON endpoints, formatting timestamps in Vienna time, and warning users when traffic data is stale.

**Architecture:** Replace the frozen ÖAMTC RSS feed with ÖAMTC's live `/verkehrsservice/proxy.php` JSON search endpoint (POST filtered by Austrian state) and replace Life Radio's redirect-looping `/api/traffic` with its live WordPress JSON endpoint `/wp-json/radio/v1/verkehr`. Keep all HTTP calls non-blocking via `utils.http.fetch`, centralize ISO-8601 UTC parsing + Vienna timezone display + 24-hour staleness detection in small module helpers in `modules/traffic_bot.py`, and remove the now-unused `feedparser` dependency.

**Tech Stack:** Python 3.14, `python-telegram-bot` v22 (`ParseMode.MARKDOWN_V2`), `requests` via `utils.http.fetch`, `zoneinfo.ZoneInfo("Europe/Vienna")`, `pytest` + `pytest-asyncio`.

**Spec:** GitHub Issue #2 (`skast96/HeinzBot#2`: `/traffic: Life Radio is unreachable and the ÖAMTC feed looks stale`) and `docs/superpowers/specs/2026-12-24-heinzbot-revival-design.md`.

> **Correction after the review:** the ÖAMTC proxy caches by its `url` parameter and ignores the POST body. The
> requests below return the data of any other state. `modules/traffic_bot.py` therefore also adds the region to `url`,
> rejects data of another state, skips entries that are not valid now, and still sends Life Radio when ÖAMTC fails.

## Global Constraints

- Python >= 3.14; all outbound HTTP calls must run non-blocking with timeout via `utils.http.fetch`.
- Keep `/traffic` command name, optional state parameter (defaults to Upper Austria), Life Radio shown only for Upper Austria, and Life Radio failure fallback (`"grod ned erreichbar"` while ÖAMTC still sends).
- Escape all dynamic text for Telegram `ParseMode.MARKDOWN_V2` via `self.escape_markdown_characters(...)`.
- Display timestamps in `Europe/Vienna` local time (`ZoneInfo("Europe/Vienna")`).
- Warn the user explicitly when traffic data is stale (older than `STALE_AFTER = timedelta(hours=24)`).
- Remove unused `feedparser` dependency from `pyproject.toml` and `uv.lock` once no module imports it.

## Review Focus

- ÖAMTC proxy returns HTTP 200 with a non-200 inner `status.http_code` (e.g. `405` or `500`) — must raise a clear error instead of crashing with `TypeError` on `contents["data"]`.
- ÖAMTC returns an empty `data: []` list for a state — must reply `"keine Meldungen"` cleanly without crashing on sorting or staleness checks.
- ÖAMTC newest item `header.lastUpdated` (or `header.lastImported` when empty) or Life Radio `stand` is older than 24 hours — must include a visible staleness warning (`"Daten könnten veraltet sein"`).
- Life Radio returns non-empty `meldungen` (as plain strings or dicts with keys like `text`/`meldung`/`beschreibung` and optional `strasse`/`titel`) and/or a non-empty `geisterfahrer` alert — must show the Geisterfahrer alert prominently and format entries defensively without `KeyError`.
- State parameter uses mixed case or whitespace (e.g. `" wien "`, `"STMK"`, `"Kärnten"`) and traffic descriptions contain Telegram MarkdownV2 reserved characters (`.`, `-`, `(`, `)`, `!`, `_`, `*`) — must map states case-insensitively and escape all reserved characters.

---

### Task 1: ÖAMTC live JSON fetcher, state mapping, and staleness warning

**Files:**
- Modify: `modules/traffic_bot.py`
- Create: `tests/test_traffic.py`

**Interfaces:**
- Consumes: `utils.http.fetch(url, method="GET", timeout=TIMEOUT_SECONDS, **kwargs)`
- Produces:
  - `OEAMTC_TRAFFIC_URL: str`
  - `VIENNA_TZ = ZoneInfo("Europe/Vienna")`
  - `STALE_AFTER = timedelta(hours=24)`
  - `_parse_iso_utc(value: str | None) -> datetime | None`
  - `_format_stale_warning(timestamp: datetime | None, now: datetime) -> str`
  - `TrafficBot.resolve_region(location: str | None) -> str` (returns canonical German state name, e.g. `"Oberösterreich"`, `"Salzburg"`, `"Wien"`)
  - `TrafficBot.gatherOeamtcData(self, text: str | None, *, now: datetime | None = None) -> str`

- [ ] **Step 1: Write failing tests for ÖAMTC JSON parsing, state resolution, sorting, icons, empty results, proxy errors, and staleness warning in `tests/test_traffic.py`**

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/pytest tests/test_traffic.py -v`
Expected: FAIL (`AttributeError: type object 'TrafficBot' has no attribute 'resolve_region'` and other failures).

- [ ] **Step 3: Implement ÖAMTC live JSON fetcher, helpers, and `resolve_region` in `modules/traffic_bot.py`**

Implement in `modules/traffic_bot.py`:
- Constants:
  - `OEAMTC_TRAFFIC_URL = "https://www.oeamtc.at/verkehrsservice/proxy.php?url=current%2Fsearch%3Fcount%3D500%26includeCameras%3Dfalse%26maxPoints%3D0"`
  - `VIENNA_TZ = ZoneInfo("Europe/Vienna")`
  - `STALE_AFTER = timedelta(hours=24)`
  - `REGION_ALIASES` mapping normalized aliases (`nö`, `noe`, `niederösterreich`, `niederoesterreich`, `s`, `salzburg`, `k`, `kärnten`, `kaernten`, `t`, `tirol`, `w`, `wien`, `b`, `burgenland`, `st`, `stmk`, `steiermark`, `v`, `vorarlberg`, `oö`, `ooe`, `oberösterreich`, `oberoesterreich`) to canonical German state names, defaulting to `"Oberösterreich"`.
  - `OEAMTC_ICONS` mapping `"Baustelle" -> "👷🏼 "`, `"Verkehr"` / `"Verkehrsbehinderung"` / `"Stau"` -> `"⚠️ "`, `"Sperre"` / `"Durchfahrtssperre"` / `"Wintersperre"` -> `"⛔️ "`, `"Schneekette"` / `"Schneeketten"` -> `"❄️ "`, default `"❗️ "`.
- Helpers:
  - `_parse_iso_utc(value: str | None) -> datetime | None` parsing ISO-8601 strings (handling `Z` via `datetime.fromisoformat`), normalizing naive datetimes to UTC, returning `None` for empty/invalid input.
  - `_format_stale_warning(timestamp: datetime | None, now: datetime) -> str` returning `""` if fresh or `None`, else `"⚠️ Achtung: Daten könnten veraltet sein (Stand <dd.mm.YYYY HH:MM>).\n"` (in `VIENNA_TZ`).
- `TrafficBot.resolve_region(location: str | None) -> str` (`@staticmethod`).
- `TrafficBot.gatherOeamtcData(self, text, *, now: datetime | None = None)`:
  - Calls `await fetch(OEAMTC_TRAFFIC_URL, method="POST", data=json.dumps({"region": {"values": [region]}}))`.
  - Validates `payload.get("status", {}).get("http_code") == 200` and `isinstance(payload.get("contents"), dict)`; raises `RuntimeError` otherwise.
  - Extracts `lastImported` and `data` list, sorts entries by parsed `header.lastUpdated` descending (missing dates last), checks staleness against newest entry timestamp (falling back to `lastImported` when `data` is empty), formats top 4 entries in `VIENNA_TZ` (time only if same Vienna calendar date as `now`, else `%d. %b, %H:%M`), or `"keine Meldungen"` when empty, and escapes all dynamic text with `self.escape_markdown_characters`.
- Remove unused `feedparser` and `time` imports from `modules/traffic_bot.py`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/pytest tests/test_traffic.py -v`
Expected: PASS (all Task 1 tests pass).

- [ ] **Step 5: Commit Task 1**

```bash
git add modules/traffic_bot.py tests/test_traffic.py
git commit -m "fix(traffic): use live OEAMTC JSON API with Vienna time and staleness warning"
```

---

### Task 2: Life Radio live WP-JSON fetcher, defensive formatting, and staleness warning

**Files:**
- Modify: `modules/traffic_bot.py`
- Modify: `tests/test_traffic.py`

**Interfaces:**
- Consumes: `utils.http.fetch`, `VIENNA_TZ`, `STALE_AFTER`, `_parse_iso_utc`, `_format_stale_warning` from Task 1.
- Produces:
  - `LIFE_RADIO_TRAFFIC_URL = "https://www.liferadio.at/wp-json/radio/v1/verkehr"`
  - `_format_life_radio_entry(entry) -> str`
  - `TrafficBot.gatherLifeRadioData(self, *, now: datetime | None = None) -> str`

- [ ] **Step 1: Write failing tests for Life Radio WP-JSON parsing, empty reports, Geisterfahrer alert, dict/string entries, and staleness warning in `tests/test_traffic.py`**

```python
async def test_life_radio_no_reports(monkeypatch):
    payload = {
        "quelle": "radiotraffic",
        "geisterfahrer": None,
        "stand": "2026-12-24T16:36:01.381Z",
        "anzahl": 0,
        "meldungen": [],
    }
    monkeypatch.setattr("utils.http.requests.request", lambda m, u, **kw: _json_response(u, payload))
    now = datetime.datetime(2026, 12, 24, 16, 40, tzinfo=datetime.UTC)
    result = await TrafficBot().gatherLifeRadioData(now=now)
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
```

- [ ] **Step 2: Run new tests to verify they fail**

Run: `.venv/bin/pytest tests/test_traffic.py -k life_radio -v`
Expected: FAIL (`KeyError: 'createdAt'` or wrong URL/signature).

- [ ] **Step 3: Implement `LIFE_RADIO_TRAFFIC_URL`, `_format_life_radio_entry`, and updated `gatherLifeRadioData` in `modules/traffic_bot.py`**

Implement in `modules/traffic_bot.py`:
- `LIFE_RADIO_TRAFFIC_URL = "https://www.liferadio.at/wp-json/radio/v1/verkehr"`
- `_format_life_radio_entry(entry) -> str`:
  - If `entry` is a `str`, return `entry.strip()`.
  - If `entry` is a `dict`, extract optional prefix from first truthy key in `("strasse", "road", "titel", "title")` and body from first truthy key in `("text", "meldung", "beschreibung", "description", "summary")`; join non-empty parts with `": "` (avoiding duplicate prefix if body already starts with it); fall back to joining non-empty string values if none of the known keys match.
  - Otherwise return `str(entry).strip()`.
- `TrafficBot.gatherLifeRadioData(self, *, now: datetime | None = None) -> str`:
  - Calls `(await fetch(LIFE_RADIO_TRAFFIC_URL)).json()`.
  - Parses `stand` via `_parse_iso_utc`, formats in `VIENNA_TZ` as `%a, %d. %b, %H:%M` (or `"?"`), computes `_format_stale_warning(stand, current_now)`.
  - If `geisterfahrer` is truthy, prepend `"🚨 GEISTERFAHRER: " + _format_life_radio_entry(geisterfahrer)`.
  - Format all entries in `meldungen` via `_format_life_radio_entry`; if no lines (and no Geisterfahrer), use `"keine Meldungen"`.
  - Escape all dynamic content with `self.escape_markdown_characters`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/pytest tests/test_traffic.py -v`
Expected: PASS (all Task 1 + Task 2 tests pass).

- [ ] **Step 5: Commit Task 2**

```bash
git add modules/traffic_bot.py tests/test_traffic.py
git commit -m "fix(traffic): use Life Radio WP-JSON traffic endpoint"
```

---

### Task 3: Wire `/traffic` end-to-end tests and remove unused `feedparser` dependency

**Files:**
- Modify: `modules/traffic_bot.py`
- Modify: `tests/test_traffic.py`
- Modify: `pyproject.toml`
- Modify: `uv.lock`

**Interfaces:**
- Consumes: `TrafficBot.traffic`, `TrafficBot.gatherOeamtcData`, `TrafficBot.gatherLifeRadioData`, `TrafficBot.resolve_region`.
- Produces: End-to-end tested `/traffic` command with updated `long_desc` and no `feedparser` dependency.

- [ ] **Step 1: Write failing end-to-end `/traffic` tests in `tests/test_traffic.py`**

Add tests using `heinz_bot.build_application("1:test")`, `command_update`, `telegram`, and `texts`:
- `test_traffic_command_upper_austria_includes_both_sources`: `/traffic` (and `/traffic oö`) sends one `MarkdownV2` message containing both `*ÖAMTC*` and `*Life Radio*`.
- `test_traffic_command_other_state_omits_life_radio`: `/traffic Salzburg` sends `*ÖAMTC*` for Salzburg and does not request or include `*Life Radio*`.
- `test_traffic_command_falls_back_when_life_radio_fails`: Life Radio raising `requests.ConnectionError` still sends ÖAMTC data with `"grod ned erreichbar"` under `*Life Radio*`.
- `test_traffic_command_description_does_not_claim_rss`: Verify `/help traffic` reflects the updated description (no stale "RSS feed" wording).

- [ ] **Step 2: Run new tests to verify `test_traffic_command_description_does_not_claim_rss` fails**

Run: `.venv/bin/pytest tests/test_traffic.py -k traffic_command -v`
Expected: FAIL on `test_traffic_command_description_does_not_claim_rss` (`"RSS feed"` still in `long_desc`).

- [ ] **Step 3: Update `long_desc` and Life Radio state check in `modules/traffic_bot.py`, and remove `feedparser`**

- Update `@register_command(..., long_desc=...)` in `modules/traffic_bot.py` to say `"Fetches current traffic information from ÖAMTC and Life Radio. Standard location is Upper Austria, optionally pass a state."`.
- Simplify the Upper Austria check in `traffic()` to `if self.resolve_region(text) == "Oberösterreich":` so any Upper Austria alias (`oö`, `OÖ`, `ooe`, `Oberösterreich`, empty) consistently includes Life Radio.
- Remove `feedparser` via `uv remove feedparser` and confirm `git grep feedparser` returns no matches.

- [ ] **Step 4: Run full test suite and live verification**

Run: `.venv/bin/pytest -v`
Expected: PASS (all tests pass, 0 failures).

Run live check against `oeamtc.at` and `liferadio.at` using `TrafficBot().gatherOeamtcData(None)` and `TrafficBot().gatherLifeRadioData()`.
Expected: Both return non-error formatted messages with current Vienna timestamps.

- [ ] **Step 5: Commit Task 3**

```bash
git add modules/traffic_bot.py tests/test_traffic.py pyproject.toml uv.lock
git commit -m "chore(traffic): add end-to-end tests and drop unused feedparser dependency"
```
