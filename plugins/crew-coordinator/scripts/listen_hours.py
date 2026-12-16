"""listen_hours (0.27.7): the operator's window for /listen. operator.json:
"listen": {"hours": {"days": "Mon-Fri", "start": "08:00", "end": "17:00", "tz": "America/Los_Angeles"}}
Interface: refusal(listen_settings, now) -> None inside the window or with no window set, else the reason arm and rearm refuse.
A window whose end is before its start runs overnight and belongs to the day it starts on. end may be "24:00".
Depends on: stdlib (datetime, zoneinfo)."""
import datetime, re

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
KEYS = ("days", "start", "end", "tz")
_TIME = re.compile(r"^(\d{1,2}):(\d{2})$")


def _days(text):
    out = set()
    for part in text.split(","):
        ends = [x.strip().lower() for x in part.split("-")]
        if len(ends) > 2 or any(x not in DAYS for x in ends):
            raise ValueError('days must look like "Mon-Fri" or "Mon,Wed,Fri"')
        a, b = DAYS.index(ends[0]), DAYS.index(ends[-1])
        out.update((a + i) % 7 for i in range((b - a) % 7 + 1))
    return out


def _minute(text, key, last):
    m = _TIME.match(text)
    v = int(m.group(1)) * 60 + int(m.group(2)) if m and int(m.group(2)) < 60 else None
    if v is None or v > last:
        raise ValueError('%s must be "HH:MM"' % key)
    return v


def parse(hours):
    """-> (days, start minute, end minute, tzinfo); ValueError with the reason."""
    if not isinstance(hours, dict) or sorted(hours) != sorted(KEYS) or not all(isinstance(hours[k], str) for k in KEYS):
        raise ValueError("needs exactly the text keys days, start, end, tz")
    days = _days(hours["days"])
    start, end = _minute(hours["start"], "start", 1439), _minute(hours["end"], "end", 1440)
    if start == end:
        raise ValueError("start and end are the same")
    try:
        from zoneinfo import ZoneInfo
        zone = ZoneInfo(hours["tz"])
    except Exception:
        raise ValueError("unknown timezone in tz")
    return days, start, end, zone


def refusal(settings, now):
    if not isinstance(settings, dict) or settings.get("hours") in (None, {}):      # null or {} is no window
        return None
    try:
        days, start, end, zone = parse(settings["hours"])
    except ValueError as e:
        return "operator.json listen.hours is invalid: %s" % e
    lt = datetime.datetime.fromtimestamp(now, zone)
    minute, day = lt.hour * 60 + lt.minute, lt.weekday()
    if start < end:
        inside = day in days and start <= minute < end
    else:
        inside = (day in days and minute >= start) or ((day - 1) % 7 in days and minute < end)
    if inside:
        return None
    h = settings["hours"]
    return "outside listen hours (%s %s-%s %s)" % (h["days"], h["start"], h["end"], h["tz"])
