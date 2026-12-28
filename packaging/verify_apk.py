"""Verify an Android APK actually carries the room host + static UI.

Chaquopy packs Python sources and data files into a nested archive
(assets/chaquopy/app.imy, itself a zip; .py files become .pyc), so
listing only the outer APK never sees roomhost or kevoroom/static.
Inspect both layers and require the real entry points, by exact path
or .pyc twin. Exit 1 naming everything missing.
"""
import io
import sys
import zipfile

REQUIRED = (
    ("roomhost.py", "roomhost.pyc"),
    ("kevoroom/server.py", "kevoroom/server.pyc"),
    ("kevoroom/static/index.html",),
    ("kevoroom/static/app.js",),
    ("kevoroom/static/update.js",),
)


def _names(archive):
    names = set(archive.namelist())
    for name in list(names):
        if name.endswith(".imy"):
            nested = zipfile.ZipFile(io.BytesIO(archive.read(name)))
            names.update(nested.namelist())
    return names


def missing(apk_path):
    with zipfile.ZipFile(apk_path) as archive:
        names = _names(archive)
    absent = []
    for options in REQUIRED:
        if not any(found == option or found.endswith("/" + option)
                   for option in options for found in names):
            absent.append("/".join(options))
    return absent


def main(argv):
    if len(argv) != 2:
        print("usage: verify_apk.py <apk>", file=sys.stderr)
        return 2
    absent = missing(argv[1])
    if absent:
        print("APK contents missing: " + ", ".join(absent),
              file=sys.stderr)
        return 1
    print("APK contents ok: roomhost + kevoroom server + static UI")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
