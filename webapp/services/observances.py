"""Resolve the 2027 calendar against precomputed evenings and dated announcements."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np

ROOT = Path(__file__).resolve().parents[1] / "data" / "observances"
DAY = timedelta(days=1)
FIRST = date(2027, 1, 1)
END = date(2028, 1, 1)
SCHOLARS = {"sistani": "Sīstānī", "khamenei": "Khāmeneʾī", "fadlallah": "Faḍlallāh"}
MODELS = ("Odeh", "Yallop", "Shaukat")
LIMITS = (3, 4, 4)
BASE_STAMP = "20261130T000000Z"
TORONTO_CELL = 133 * 360 + 100


def cell_index(lat, lon):
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Coordinates are outside the world grid.")
    return min(179, int(lat + 90)) * 360 + int(lon + 180) % 360


def hijri_month(index):
    years, month = divmod(index + 5, 12)
    return 1448 + years, month + 1


def revision_stamp(value):
    if not isinstance(value, str) or not value.endswith("Z"):
        raise ValueError("Use an announcement timestamp in UTC ending in Z.")
    return datetime.fromisoformat(value).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


@lru_cache(maxsize=1)
def load_inputs():
    with np.load(ROOT / "windows.npz", allow_pickle=False) as contents:
        windows = dict(contents)
    months = json.loads((ROOT / "months.json").read_text(encoding="utf-8"))
    events = json.loads((ROOT / "events.json").read_text(encoding="utf-8"))
    return windows, months, events


def evening_windows(windows, cell):
    profiles = windows["phase_bases"] + windows["cell_profiles"][:, cell]
    flags = windows["table"][profiles]
    return {
        "base": windows["base"], "offsets": windows["offsets"],
        "local": np.stack([(flags >> (3 * model)) & 7 for model in range(3)], axis=-1),
        "shared": np.stack([(flags >> (9 + 2 * model)) & 3 for model in range(3)], axis=-1),
        "sunset": (flags & (1 << 15)) != 0, "night": (flags & (1 << 16)) != 0,
        "estimated": (flags & (1 << 17)) != 0,
    }


def read_confirmations(path):
    records = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(records, list):
        raise ValueError("Confirmations must be a list.")
    revisions = set()
    valid_months = {hijri_month(i) for i in range(16)}
    for record in records:
        if record["scholar"] not in SCHOLARS or (record["year"], record["month"]) not in valid_months:
            raise ValueError("Confirmation is outside the supported calendar.")
        if type(record["revision"]) is not int or record["revision"] <= 0 or record["revision"] in revisions:
            raise ValueError("Each announcement needs a unique positive revision.")
        revisions.add(record["revision"])
        revision_stamp(record["announcedAt"])
        source = urlsplit(record["source"])
        if source.scheme != "https" or not source.hostname:
            raise ValueError("An announcement must have an HTTPS source.")
        cells = record["cells"]
        if not cells or any(type(cell) is not int or not 0 <= cell < 64800 for cell in cells):
            raise ValueError("An announcement needs explicit grid cells.")
        date.fromisoformat(record["start"])
    return records


def model_votes(scholar, codes):
    if scholar == "sistani":
        return [value == 1 for value in codes]
    if scholar == "khamenei":
        return [0 < value <= limit for value, limit in zip(codes, LIMITS)]
    return [value > 0 for value in codes]


def evidence_rows(scholar, codes, votes):
    result = []
    for name, code, vote in zip(MODELS, codes, votes):
        remote = {"category": "A" if code == 1 else "B"} if code and scholar == "fadlallah" else None
        category = "ABCDEF"[code - 1] if 0 < code <= 6 and scholar != "fadlallah" else None
        result.append({"model": name, "qualifies": vote, "category": category, "remote": remote,
                       "description": "No qualifying visibility" if not code else ""})
    return result


def constrain_previous(starts, anchors, confirmed):
    """Adjust an earlier projection when a confirmed date would imply 28 or 31 days."""
    upcoming = confirmed
    for index in range(len(starts) - 1, -1, -1):
        previous = starts[index]
        if previous is None or (upcoming - previous).days in (29, 30):
            break
        if index in anchors:
            raise ValueError("Confirmed month starts cannot be reconciled into 29- or 30-day months.")
        starts[index] = max(upcoming - 30 * DAY, min(upcoming - 29 * DAY, previous))
        upcoming = starts[index]


def plan_track(windows, scholar, seed, announcements, prefer_yallop):
    base = date.fromisoformat(str(windows["base"]))
    shared = scholar == "fadlallah"
    model_data = windows["shared" if shared else "local"]
    available = windows["night" if shared else "sunset"]
    offsets = windows["offsets"]
    phase_count = len(offsets)
    def early_start(votes):
        return votes[1] if prefer_yallop else all(votes)

    anchors = {}
    for index in range(phase_count):
        item = announcements.get(hijri_month(index))
        if item:
            anchors[index] = (date.fromisoformat(item["start"]), item)
    if seed and 0 not in anchors:
        anchors[0] = (date.fromisoformat(seed["start"]), {"source": seed["url"]} if seed["url"] else None)
    confirmed_indices = {index for index, (_, announcement) in anchors.items() if announcement}
    fixed = [(index, anchors[index][0]) for index in sorted(confirmed_indices)]
    for (before, first), (after, second) in zip(fixed, fixed[1:]):
        if not 29 * (after - before) <= (second - first).days <= 30 * (after - before):
            raise ValueError("Confirmed month starts cannot be reconciled into 29- or 30-day months.")

    def read(index, slot):
        if not 0 <= slot < len(available[index]) or not available[index, slot]:
            return None
        codes = tuple(int(value) for value in model_data[index, slot])
        return codes, model_votes(scholar, codes)

    starts = []
    for index in range(phase_count):
        offset = int(offsets[index])
        previous = starts[-1] if starts else None
        if index in anchors:
            confirmed, _ = anchors[index]
            constrain_previous(starts, confirmed_indices, confirmed)
            starts.append(confirmed)
        elif previous:
            result = read(index, (previous - base).days + 28 - offset)
            starts.append(previous + (29 if early_start(result[1]) else 30) * DAY if result else None)
        else:
            start = None
            for slot in range(len(available[index])):
                result = read(index, slot)
                if result and early_start(result[1]):
                    start = base + (offset + slot + 1) * DAY
                    break
            starts.append(start)

    entries = []
    for index, start in enumerate(starts):
        year, month = hijri_month(index)
        previous = starts[index - 1] if index else None
        evening = previous + 28 * DAY if previous else None
        slot = (evening - base).days - int(offsets[index]) if evening else -1
        result = read(index, slot)
        codes, votes = result or ((0, 0, 0), (False, False, False))
        announcement = anchors[index][1] if index in anchors else None
        potential = any(votes) or (scholar == "sistani" and 2 in codes)
        earlier = evening + DAY if not announcement and start and evening and start == evening + 2 * DAY and potential else None
        later = evening + 2 * DAY if (
            prefer_yallop and not announcement and start and evening and start == evening + DAY
            and votes[1] and not all(votes)
        ) else None
        entries.append({
            "year": year, "month": month, "start": start.isoformat() if start else None,
            "evening": evening.isoformat() if evening else None,
            "earlier": earlier.isoformat() if earlier else None,
            "later": later.isoformat() if later else None,
            "models": evidence_rows(scholar, codes, votes),
            "estimatedDawn": shared and result is not None and bool(windows["estimated"][index, slot]),
            "confirmed": bool(announcement),
            "confirmationSource": announcement["source"] if announcement else None,
        })
    return entries


def schedule(cell, records):
    packed, months, events = load_inputs()
    windows = evening_windows(packed, cell)
    yallop = bool(packed["yallop"][cell])
    seeds = months["seeds"] if cell == TORONTO_CELL else {
        scholar: {"note": "Calculated from the November crescent using the preview’s visibility rules."}
        for scholar in SCHOLARS
    }
    forecasts, occurrences, versions = {}, {}, {}
    applicable = sorted((record for record in records if cell in record["cells"]), key=lambda record: record["revision"])
    for scholar in SCHOLARS:
        amendments = {(row["year"], row["month"]): row for row in applicable if row["scholar"] == scholar}
        latest = max(amendments.values(), key=lambda row: row["revision"], default=None)
        versions[scholar] = {"revision": latest["revision"], "stamp": revision_stamp(latest["announcedAt"])} if latest else {
            "revision": 0, "stamp": BASE_STAMP,
        }
        use_yallop = scholar == "sistani" and yallop
        entries = plan_track(windows, scholar, seeds[scholar] if cell == TORONTO_CELL else None, amendments, use_yallop)
        forecasts[scholar] = entries
        occurrences[scholar] = event_dates(events, entries, months["hijriMonths"])
    return {"hijriMonths": months["hijriMonths"], "forecasts": forecasts, "seeds": seeds,
            "occurrences": occurrences, "versions": versions,
            "yallop": yallop}


def event_dates(events, entries, names):
    result = []
    for row, following in zip(entries, entries[1:]):
        if not row["start"]:
            continue
        beginning = date.fromisoformat(row["start"])
        length = (date.fromisoformat(following["start"]) - beginning).days if following["start"] else 29
        for event in events:
            if event["month"] != row["month"]:
                continue
            if event["day"] == "last" and not following["start"]:
                continue
            day = length if event["day"] == "last" else event["day"]
            if day > length:
                continue
            nominal = beginning + (day - 1) * DAY
            start = nominal - DAY if event.get("evening") else nominal
            final_day = length if event.get("end") == "last" else event.get("end")
            last = beginning + (final_day - 1) * DAY if final_day else start
            label = ("Eve of " if event.get("eveLabel") else "Night of " if event.get("evening") and not final_day else "")
            label += str(day) + (f"–{final_day}" if final_day else "") + " " + names[row["month"] - 1]
            confirmed = row["confirmed"] and (event["day"] != "last" and event.get("end") != "last" or following["confirmed"])
            result.append({
                **event, "hijriYear": row["year"], "hijriDay": day, "hijriLabel": label,
                "start": start.isoformat(), "last": last.isoformat(), "nominal": nominal.isoformat(),
                "confirmed": confirmed, "confirmationSource": row["confirmationSource"] if confirmed else None,
            })
    return sorted(result, key=lambda item: item["start"])


def ics_text(value):
    return (value.replace("\\", "\\\\").replace("\r\n", "\n").replace("\r", "\n")
            .replace("\n", "\\n").replace(";", "\\;").replace(",", "\\,"))


def fold_ics(line):
    parts = []
    current = bytearray()
    for char in line:
        chunk = char.encode("utf-8")
        if len(current) + len(chunk) > 75:
            parts.append(bytes(current))
            current = bytearray(b" ")
        current.extend(chunk)
    parts.append(bytes(current))
    return b"\r\n".join(parts)


def month_starts(scholar, calendar):
    """Publish one marker per known month, independent of that month's observances."""
    for row in calendar["forecasts"][scholar]:
        if not row["start"]:
            continue
        month = row["month"]
        name = calendar["hijriMonths"][month - 1]
        yield {
            "id": f"month-start-{month}", "hijriYear": row["year"],
            "title": f"1 {name} {row['year']} AH",
            "start": row["start"], "last": row["start"],
            "confirmed": row["confirmed"], "confirmationSource": row["confirmationSource"],
        }


def calendar_feed(cell, scholar, calendar):
    version = calendar["versions"][scholar]
    name = "Islamic Calendar 2027 · " + SCHOLARS[scholar]
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Islamic Times//Hijri Observances 2027//EN",
             "CALSCALE:GREGORIAN", "X-WR-CALNAME:" + ics_text(name)]
    events = [*month_starts(scholar, calendar), *calendar["occurrences"][scholar]]
    for event in sorted(events, key=lambda item: item["start"]):
        start, last = date.fromisoformat(event["start"]), date.fromisoformat(event["last"])
        if not (start < END and last >= FIRST):
            continue
        status = "CONFIRMED" if event["confirmed"] else "TENTATIVE"
        title = event["title"] + (" (after sunset)" if event.get("evening") else "")
        description = []
        if "hijriLabel" in event:
            description.append(f"{event['hijriLabel']} {event['hijriYear']} AH.")
        if event.get("evening"):
            description.append("Begins after local sunset.")
        if not event["confirmed"]:
            description.append("Projected date. A later announcement may change it.")
        if event.get("note"):
            description.append(event["note"])
        if event["confirmationSource"]:
            description.append("Month-start announcement: " + event["confirmationSource"])
        lines.extend([
            "BEGIN:VEVENT",
            f"UID:{event['id']}-{event['hijriYear']}-{scholar}-{cell}-2027@islamictimes.org",
            f"DTSTAMP:{version['stamp']}", f"LAST-MODIFIED:{version['stamp']}", f"SEQUENCE:{version['revision']}",
            f"DTSTART;VALUE=DATE:{start:%Y%m%d}", f"DTEND;VALUE=DATE:{last + DAY:%Y%m%d}",
            "SUMMARY:" + ics_text(title), "DESCRIPTION:" + ics_text("\n".join(description)),
            f"STATUS:{status}", "TRANSP:TRANSPARENT",
        ])
        if event.get("url"):
            lines.append("URL:" + event["url"])
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return b"\r\n".join(fold_ics(line) for line in lines) + b"\r\n"
