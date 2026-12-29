"""Work hours: is it working time now?"""
import datetime

import loader

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _workday(day):
    text = day.isoformat()
    off = any(a <= text <= (b or a) for a, _, b in (x.partition("..") for x in loader.setting("hours.days_off")))
    return DAYS[day.weekday()] in loader.setting("hours.days") and not off


def working(now):
    """A date asks about the whole day, a date with a time about that moment. A night shift belongs to the day it starts."""
    if not isinstance(now, datetime.datetime):
        return _workday(now)
    start, end = loader.setting("hours.from"), loader.setting("hours.to")
    if start < end:
        return start <= now.hour < end and _workday(now.date())
    if start == end:
        return _workday(now.date())
    if now.hour >= start:
        return _workday(now.date())
    return now.hour < end and _workday(now.date() - datetime.timedelta(days=1))


def check():
    return [] if loader.setting("hours.days") else [(False, "no working day is chosen, so nothing is checked by itself")]
