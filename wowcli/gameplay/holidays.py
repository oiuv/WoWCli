"""Realm calendar holidays and optional names from the extracted client tables."""

from wowcli.gameplay import calendar_packets as wire


def parse(args):
    query = None
    limit = None
    for token in args:
        if token.startswith("limit=") and limit is None:
            limit = int(token[6:])
            if limit <= 0:
                raise ValueError("limit must be positive")
        elif query is None and "=" not in token and token.strip():
            query = token.strip()
            if query.isdecimal():
                query = int(query)
                if not 0 < query <= 0xFFFFFFFF:
                    raise ValueError("holiday ID must be positive and fit in 32 bits")
        else:
            raise ValueError("usage: calendar-holidays [ID|TEXT] [limit=N]")
    return query, limit or 10


def _schedule(holiday, now, detailed):
    # Weekly fishing and battleground weekends can use wildcard or looping
    # client dates. Do not extrapolate those into this year's calendar.
    starts = set()
    weekly = []
    unresolved = []
    for packed in holiday["packed_dates"]:
        if not packed:
            continue
        if holiday["filter_type"] == 0 and (packed >> 14) & 0x3FF == 0x3FF:
            weekday, hour, minute = (packed >> 11) & 7, (packed >> 6) & 31, packed & 63
            if weekday < 7 and hour < 24 and minute < 60:
                weekly.append({"weekday": ("sun", "mon", "tue", "wed", "thu", "fri", "sat")[weekday],
                               "time": f"{hour:02}:{minute:02}"})
                continue
        if packed >> 29:
            # Preserve out-of-range years instead of wrapping them into the past.
            unresolved.append(packed)
            continue
        try:
            starts.add(wire.decode_time(packed))
        except ValueError:
            unresolved.append(packed)
    starts = sorted(starts)
    result = {"filter_type": holiday["filter_type"], "looping": holiday["looping"],
              "duration_hours": holiday["durations"][0] or None,
              "weekly": weekly, "date_count": len(starts), "unresolved_date_count": len(unresolved),
              "next_listed_start": next((date for date in starts if now and date > now), None)}
    if detailed:
        result.update(listed_starts=starts, unresolved_packed_dates=unresolved,
                      durations_hours=holiday["durations"])
    return result


def search(catalog, calendar, query, limit):
    now = calendar["realm_time"]
    matches = []
    for holiday in calendar["holidays"]:
        key = holiday["holiday_id"]
        if isinstance(query, int) and key != query:
            continue
        labels = catalog.holiday_text(key)
        if isinstance(query, str) and query.casefold() not in (labels["name"] or "").casefold():
            continue
        row = {"holiday_id": key, "name": labels["name"], "texture": holiday["texture"]}
        if query is not None:
            row["description"] = labels["description"]
        row.update(_schedule(holiday, now, query is not None))
        matches.append(row)
    matches.sort(key=lambda row: (row["next_listed_start"] or "z", row["holiday_id"]))
    return {"status": "ok", "realm_time": now, "matched": len(matches), "holidays": matches[:limit]}
