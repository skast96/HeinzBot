import json
import logging
from datetime import UTC, datetime, timedelta
from urllib.parse import quote
from zoneinfo import ZoneInfo

from telegram import Update
from telegram.constants import ChatAction, ParseMode
from telegram.ext import CallbackContext

from modules.abstract_module import AbstractModule
from utils.decorators import register_module, register_command, send_action, log_errors
from utils.http import fetch

OEAMTC_TRAFFIC_URL = "https://www.oeamtc.at/verkehrsservice/proxy.php"
OEAMTC_SEARCH = "current/search?count=500&includeCameras=false&maxPoints=0"
LIFE_RADIO_TRAFFIC_URL = "https://www.liferadio.at/wp-json/radio/v1/verkehr"
VIENNA_TZ = ZoneInfo("Europe/Vienna")
STALE_AFTER = timedelta(hours=24)
MAX_LIFE_RADIO_ENTRIES = 10
MAX_SECTION_ESCAPED_CHARS = 1800

REGION_ALIASES = {
    "nö": "Niederösterreich",
    "noe": "Niederösterreich",
    "niederösterreich": "Niederösterreich",
    "niederoesterreich": "Niederösterreich",
    "s": "Salzburg",
    "salzburg": "Salzburg",
    "k": "Kärnten",
    "kärnten": "Kärnten",
    "kaernten": "Kärnten",
    "t": "Tirol",
    "tirol": "Tirol",
    "w": "Wien",
    "wien": "Wien",
    "b": "Burgenland",
    "burgenland": "Burgenland",
    "st": "Steiermark",
    "stmk": "Steiermark",
    "steiermark": "Steiermark",
    "v": "Vorarlberg",
    "vorarlberg": "Vorarlberg",
    "oö": "Oberösterreich",
    "ooe": "Oberösterreich",
    "oberösterreich": "Oberösterreich",
    "oberoesterreich": "Oberösterreich",
}

OEAMTC_ICONS = {
    "Baustelle": "👷🏼 ",
    "Verkehr": "⚠️ ",
    "Verkehrsbehinderung": "⚠️ ",
    "Stau": "⚠️ ",
    "Sperre": "⛔️ ",
    "Durchfahrtssperre": "⛔️ ",
    "Wintersperre": "⛔️ ",
    "Schneekette": "❄️ ",
    "Schneeketten": "❄️ ",
}


def _parse_iso_utc(value: str | None) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _format_stale_warning(timestamp: datetime | None, now: datetime) -> str:
    if timestamp is None:
        return ""
    if now - timestamp <= STALE_AFTER:
        return ""
    stamp = timestamp.astimezone(VIENNA_TZ).strftime("%d.%m.%Y %H:%M")
    return f"⚠️ Achtung: Daten könnten veraltet sein (Stand {stamp}).\n"


def _escape_with_limit(escape_fn, text: str, limit: int = MAX_SECTION_ESCAPED_CHARS) -> str:
    escaped = escape_fn(text)
    if len(escaped) <= limit:
        return escaped
    # Shrink plain text before escaping so MarkdownV2 backslash escapes are never split
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if len(escape_fn(text[:mid].rstrip() + "…")) <= limit:
            lo = mid
        else:
            hi = mid - 1
    return escape_fn(text[:lo].rstrip() + "…")


def _format_life_radio_entry(entry) -> str:
    if entry is None:
        return ""
    if isinstance(entry, str):
        return entry.strip()
    if isinstance(entry, dict):
        prefix = next((str(entry[k]).strip() for k in ("strasse", "road", "titel", "title") if entry.get(k)), "")
        body = next(
            (str(entry[k]).strip() for k in ("text", "meldung", "beschreibung", "description", "summary") if entry.get(k)),
            "",
        )
        if prefix and body:
            return body if body.startswith(prefix) else f"{prefix}: {body}"
        if body or prefix:
            return body or prefix
        return " ".join(v.strip() for v in entry.values() if isinstance(v, str) and v.strip())
    return str(entry).strip()


@register_module()
class TrafficBot(AbstractModule):
    @register_command(command="traffic", short_desc="Gets the current traffic information 👷🏼⚠️",
                      long_desc="Fetches current traffic information from ÖAMTC and Life Radio. "
                                "Standard location is Upper Austria, optionally pass a state.",
                      usage=["/traffic\n/traffic [oö]\n/traffic Salzburg"])
    @send_action(action=ChatAction.TYPING)
    @log_errors()
    async def traffic(self, update: Update, context: CallbackContext):
        chat_id = update.message.chat_id
        text = self.get_command_parameter("/traffic", update)

        ## begin ÖAMTC

        headline1 = "*ÖAMTC*\n"
        try:
            oeamtc = await self.gatherOeamtcData(text)
        except Exception as err:
            # The other source is still useful
            self.log(text=f"ÖAMTC failed: {err}", logging_type=logging.ERROR)
            oeamtc = "grod ned erreichbar\n"
        oeamtc = headline1 + oeamtc

        ## end ÖAMTC

        ## begin LifeRadio
        liferadio = ""
        if self.resolve_region(text) == "Oberösterreich":
            headline2 = "\n*Life Radio*\n"
            try:
                liferadio = await self.gatherLifeRadioData()
            except Exception as err:
                # The other source is still useful
                self.log(text=f"Life Radio failed: {err}", logging_type=logging.ERROR)
                liferadio = "grod ned erreichbar"
            liferadio = headline2 + liferadio

        ## end LifeRadio

        message = oeamtc + liferadio
        self.log(text="Final message: " + message, logging_type=logging.DEBUG)
        await context.bot.send_message(chat_id=chat_id, text=message, parse_mode=ParseMode.MARKDOWN_V2)

    async def gatherOeamtcData(self, text: str | None, *, now: datetime | None = None) -> str:
        self.log(text="Getting items from OEAMTC traffic API..", logging_type=logging.INFO)
        current_now = now or datetime.now(UTC)
        region = self.resolve_region(text)
        response = await fetch(
            OEAMTC_TRAFFIC_URL,
            method="POST",
            # The proxy caches by this URL and ignores the body, without the region it returns any other state
            params={"url": f"{OEAMTC_SEARCH}&region={quote(region)}"},
            data=json.dumps({"region": {"values": [region]}}),
        )
        payload = response.json()
        inner_status = (payload.get("status") or {}).get("http_code")
        contents = payload.get("contents")
        if inner_status != 200 or not isinstance(contents, dict):
            raise RuntimeError(f"OEAMTC proxy returned HTTP {inner_status}")

        feed_updated = _parse_iso_utc((contents.get("header") or {}).get("lastImported"))
        if feed_updated is not None:
            update_label = self.escape_markdown_characters(feed_updated.astimezone(VIENNA_TZ).strftime("%a, %d. %b %H:%M"))
        else:
            update_label = "?"
        header = f"Verkehrsupdate von _{update_label}_\n"

        items = contents.get("data") or []
        regions = [(item.get("location") or {}).get("regions") for item in items]
        if any(regions) and not any(region in (names or []) for names in regions):
            raise RuntimeError(f"OEAMTC returned another state instead of {region}")

        entries = []
        for item in items:
            validity = item.get("validity") or {}
            start, stop = _parse_iso_utc(validity.get("startTime")), _parse_iso_utc(validity.get("stopTime"))
            if (start and start > current_now) or (stop and stop < current_now):
                continue
            updated = _parse_iso_utc((item.get("header") or {}).get("lastUpdated"))
            category = (item.get("categorization") or {}).get("type") or ""
            route_id = (item.get("road") or {}).get("routeId") or ""
            desc = item.get("description") or {}
            short_desc = desc.get("shortDescription") or ""
            long_desc = desc.get("longDescription") or ""
            if route_id and route_id not in short_desc:
                short_desc = f"{route_id} {short_desc}".strip()
            entries.append((updated, category, short_desc, long_desc))

        entries.sort(key=lambda e: e[0] or datetime.min.replace(tzinfo=UTC), reverse=True)
        newest_timestamp = entries[0][0] if entries and entries[0][0] is not None else feed_updated
        stale_warning = self.escape_markdown_characters(_format_stale_warning(newest_timestamp, current_now))

        if not entries:
            return header + stale_warning + self.escape_markdown_characters("keine Meldungen")

        today_vienna = current_now.astimezone(VIENNA_TZ).date()
        body = ""
        for updated, category, short_desc, long_desc in entries[:4]:
            icon = OEAMTC_ICONS.get(category, "❗️ ")
            raw_dt = updated or feed_updated
            if raw_dt is None:
                time_str = "?"
            else:
                entry_dt = raw_dt.astimezone(VIENNA_TZ)
                time_str = entry_dt.strftime("%H:%M") if entry_dt.date() == today_vienna else entry_dt.strftime("%d. %b, %H:%M")
            details = "; ".join(part for part in (short_desc, long_desc) if part)
            body += f"{icon}{time_str}\n{details}\n\n"

        return header + stale_warning + _escape_with_limit(self.escape_markdown_characters, body)

    async def gatherLifeRadioData(self, *, now: datetime | None = None) -> str:
        self.log(text="Getting items from Life Radio traffic API..", logging_type=logging.INFO)
        current_now = now or datetime.now(UTC)
        traffic_data = (await fetch(LIFE_RADIO_TRAFFIC_URL)).json()

        stand = _parse_iso_utc(traffic_data.get("stand"))
        if stand is not None:
            stand_label = self.escape_markdown_characters(stand.astimezone(VIENNA_TZ).strftime("%a, %d. %b, %H:%M"))
        else:
            stand_label = "?"
        stale_warning = self.escape_markdown_characters(_format_stale_warning(stand, current_now))

        lines = []
        geisterfahrer = traffic_data.get("geisterfahrer")
        alerts = geisterfahrer if isinstance(geisterfahrer, list) else ([geisterfahrer] if geisterfahrer else [])
        for alert in alerts:
            formatted = _format_life_radio_entry(alert)
            if formatted:
                lines.append(f"🚨 GEISTERFAHRER: {formatted}")

        for entry in (traffic_data.get("meldungen") or [])[:MAX_LIFE_RADIO_ENTRIES]:
            formatted = _format_life_radio_entry(entry)
            if formatted:
                lines.append(formatted)

        body = "\n".join(lines) if lines else "keine Meldungen"
        return f"Verkehrsupdate von _{stand_label}_\n" + stale_warning + _escape_with_limit(self.escape_markdown_characters, body)

    @staticmethod
    def resolve_region(location: str | None) -> str:
        if not location:
            return "Oberösterreich"
        return REGION_ALIASES.get(location.strip().casefold(), "Oberösterreich")
