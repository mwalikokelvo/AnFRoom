"""Small, content-free production signal. No collection or transmission."""
import re
import sys

from . import __version__

UNKNOWN = "UNVERIFIED"


def receipt(probe_ok):
    """Only the authenticated DB probe is evidenced here, never a soak.

    Inputs are the running app version, coarse host platform and one boolean
    from the host's actual probe. Do not accept user data or query room records.
    """
    version = __version__
    return {
        "schema": 1,
        "app": "kevoroom",
        "version": version if isinstance(version, str) and re.fullmatch(
            r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", version) else UNKNOWN,
        "platform": {"win32": "windows", "linux": "linux", "darwin": "macos",
                     "android": "android"}.get(sys.platform, UNKNOWN),
        "platform_scope": "room_host",
        "self_test": "PASS" if probe_ok is True else "FAIL" if probe_ok is False else UNKNOWN,
        "self_test_scope": "owner_authenticated_database_probe",
        "uptime_seconds": UNKNOWN,
        "soak": UNKNOWN,
        "drops": UNKNOWN,
        "reconnects": UNKNOWN,
        "live_partner": UNKNOWN,
        "queue_round_trip": UNKNOWN,
        "core_journey": UNKNOWN,
        "crash": UNKNOWN,
        "log_tail": UNKNOWN,
    }
