"""Presence honesty: online only from a real, recent heartbeat.

No heartbeat, a future heartbeat, or a stale heartbeat never renders as
online. Stale is labelled stale with its age; unknown stays unknown.
Engine only until wired into the room surface; device UNVERIFIED.
"""
import math

ONLINE_WINDOW_SECONDS = 90
STALE_WINDOW_SECONDS = 15 * 60


def presence(last_heartbeat, now):
    """Return {state, label, age_seconds} from a heartbeat epoch or None."""
    def _valid_epoch(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool) \
            and math.isfinite(value)
    if not _valid_epoch(last_heartbeat) or not _valid_epoch(now):
        return {"state": "unknown", "label": "Presence unknown", "age_seconds": None}
    age = now - last_heartbeat
    if age < 0:
        # A future heartbeat is a clock problem, not proof of presence.
        return {"state": "unknown", "label": "Presence unknown", "age_seconds": None}
    if age <= ONLINE_WINDOW_SECONDS:
        return {"state": "online", "label": "Online", "age_seconds": int(age)}
    if age <= STALE_WINDOW_SECONDS:
        return {"state": "stale", "label": f"Last seen {int(age // 60)} min ago (stale)",
                "age_seconds": int(age)}
    return {"state": "offline", "label": f"Last seen {int(age // 60)} min ago",
            "age_seconds": int(age)}
