"""Notifications: must they wait now?"""
import loader


def quiet(now):
    """An end before the start goes over midnight. Equal hours: never quiet."""
    a, b = loader.setting("notify.quiet_from"), loader.setting("notify.quiet_to")
    return a <= now.hour < b if a < b else a != b and (now.hour >= a or now.hour < b)
