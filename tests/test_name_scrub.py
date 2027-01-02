"""Naming + update-surface gate (user, Dec 31, 2026).

The ban is stated generically: banned variants are built from
character codes so this file never spells one. Zero hits outside
the named functional exceptions: account username in repo URLs /
API paths / CODEOWNERS; install identity and signing; crypto
domain strings, relay address, sync namespace, backup magic;
legacy environment, storage and data names read for migration;
former repo slug in the update allowlist. Signature is AnF only.
"""
import os
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_CODES = [107, 101, 108, 118, 105, 110, 107, 101, 118, 111,
          109, 119, 97, 108, 105, 107, 111, 107, 101, 108, 118, 111,
          109, 119, 97, 109, 98, 117, 114, 105]
_WORDS = ["".join(chr(c) for c in _CODES[a:a + n])
          for a, n in ((0, 6), (6, 4), (10, 7), (17, 5), (22, 8))]
_BANNED = re.compile("|".join(_WORDS), re.I)
_OLD = _WORDS[1]                      # former assistant name
_OLD_ROOM = _OLD + "room"             # former app name, lower
_OLD_ROOM_TITLE = _OLD.capitalize() + "Room"
_USERNAME = _WORDS[2] + _WORDS[3]     # account username

# Exact functional strings allowed anywhere (identity / crypto /
# sync / relay / backup / install identity).
_GLOBAL_EXCEPTIONS = (
    _USERNAME,
    "app." + _OLD_ROOM,
    _OLD_ROOM + "-e2ee-v1",
    _OLD_ROOM + " room-key wrap v1",
    _OLD_ROOM + " recovery wrap v1",
    _OLD_ROOM + " relay typed v2",
    _OLD_ROOM + "-encrypted-backup v1",
    _OLD_ROOM + "-relay.alwaysnforever.workers.dev",
    '"' + _OLD_ROOM + '"',            # sync namespace / prefs name
    "'" + _OLD_ROOM + "'",
    _OLD_ROOM + ":",                  # sync namespace key
    "/api/sync/" + _OLD_ROOM,
    "app/" + _OLD_ROOM + "/",
    _OLD_ROOM + "/identity",
    '["' + _OLD_ROOM + '"]',
)
# Migration dual-read strings, allowed only in the files that
# implement the migration / dual allowlist.
_FILE_EXCEPTIONS = {
    "anfroom/__init__.py": (_OLD_ROOM.upper() + "_",),
    "anfroom/update_check.py": (_OLD_ROOM_TITLE,
                                _OLD_ROOM.upper() + "_"),
    "anfroom/downloads.py": (_OLD_ROOM_TITLE,),
    "anfroom/app_shelf.py": (_OLD_ROOM_TITLE,),
    "anfroom/requests.py": ('"' + _OLD_ROOM + '"',),
    "anfroom/relay_client.py": ("." + _OLD_ROOM + "-relay-seen.json",),
    "anfroom/static/app.js": ('"' + _OLD_ROOM + '-"',),
    "anfroom/static/intake.js": (_OLD + "IntakeShared",),
    "anfroom/static/signal.js": ('"' + _OLD_ROOM + '"',),
    "anfroom/static/update.js": (_OLD_ROOM_TITLE + "Native",),
    "packaging/launcher.py": ('"' + _OLD + '-room"',
                              '"' + _OLD_ROOM_TITLE + '"',
                              '"' + _OLD_ROOM + '"',
                              '"' + _OLD_ROOM + '.db"',
                              _OLD_ROOM.upper() + "_DB"),
    "packaging/android/app/build.gradle": (_OLD_ROOM.upper() + "_",),
    "packaging/android/app/src/main/python/roomhost.py":
        ('"' + _OLD + '-room"', '"' + _OLD_ROOM + '.db"',),
    "tests/test_account_sync.py": (),
    "tests/test_name_scrub.py": (),
    "tests/test_update_check.py": (_OLD_ROOM_TITLE,
                                   _OLD_ROOM.upper() + "_"),
    "tests/test_downloads.py": (_OLD_ROOM_TITLE,),
    "tests/test_app_shelf.py": (_OLD_ROOM_TITLE,),
    ".github/workflows/release-build.yml": (_OLD_ROOM.upper() + "_",),
    "tests/test_packaging_launcher.py": ('"' + _OLD + '-room"',
                                         _OLD_ROOM_TITLE,
                                         _OLD_ROOM + ".db"),
}
_BINARY = re.compile(
    r"\.(mp3|wav|ogg|png|jpe?g|gif|webp|ico|pdf|zip|gz|xz|woff2?|"
    r"ttf|otf|eot|wasm|bin|exe|dll|so|dylib|apk|jar|class|pyc)$", re.I)
# Install-identity path segments that keep the former name.
_PATH_EXCEPTIONS = ("app/" + _OLD_ROOM + "/",)


def _strip(text, rel):
    for item in _GLOBAL_EXCEPTIONS + _FILE_EXCEPTIONS.get(rel, ()):
        text = text.replace(item, "")
    return text


class NameScrubTest(unittest.TestCase):
    def test_zero_hits_outside_named_exceptions(self):
        bad = []
        for dirpath, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d != ".git"]
            for name in files:
                full = Path(dirpath) / name
                rel = full.relative_to(ROOT).as_posix()
                path_probe = rel
                for item in _PATH_EXCEPTIONS:
                    path_probe = path_probe.replace(item, "")
                if _BANNED.search(path_probe):
                    bad.append(rel + " (filename)")
                if _BINARY.search(name) or full.stat().st_size > 2_000_000:
                    continue
                text = full.read_text(encoding="utf-8", errors="replace")
                if _BANNED.search(_strip(text, rel)):
                    bad.append(rel)
        self.assertEqual(bad, [],
                         "name traces remain outside exceptions: "
                         + ", ".join(bad))

    def test_update_surface_labels_and_hooks(self):
        app = (ROOT / "anfroom/static/app.js").read_text("utf-8")
        update = (ROOT / "anfroom/static/update.js").read_text("utf-8")
        index = (ROOT / "anfroom/static/index.html").read_text("utf-8")
        for label in ("Download now", "Remind me later", "Skip version"):
            self.assertIn(label, update)
        self.assertIn("Check for a newer release", index)
        self.assertIn('id="update-check-now"', index)
        self.assertIn("manual: true", update)
        self.assertIn("checkForUpdate({close: true})", app)
        self.assertIn("manualUpdateCheck", app)
        self.assertIn("visibilitychange", app)
        self.assertIn("pagehide", app)
        self.assertIn("anfroom-update-skip", app)
        self.assertIn("anfroom-update-snooze", app)
        self.assertIn("localStorage.setItem(updateSkipKey", update)
        self.assertIn("localStorage.setItem(updateSnoozeKey", update)
        self.assertIn('createElement("progress")', update)
        self.assertIn("— AnF", index)  # signature AnF only
        self.assertIn("<title>AnFRoom</title>", index)


if __name__ == "__main__":
    unittest.main()
