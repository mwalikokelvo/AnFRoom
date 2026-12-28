"""Backup verification receipts: manifest hash checks, a synthetic restore
drill, exact-duplicate reporting and honest 3-2-1 status.

Original, local-only code. Nothing here uploads, syncs or deletes anything,
and no copy on another device or service is ever claimed as seen: a copy
counts toward 3-2-1 only when the user declares it AND its manifest root
was verified recently. Checking an encrypted backup proves it decrypts with
the given passphrase in memory; it writes no plaintext anywhere.

CLI (passphrase via KEVOROOM_BACKUP_PASSPHRASE or a prompt, never argv):
    python -m kevoroom backup-verify manifest DIR [--out FILE]
    python -m kevoroom backup-verify verify MANIFEST DIR
    python -m kevoroom backup-verify dedupe DIR
    python -m kevoroom backup-verify drill
    python -m kevoroom backup-verify check-encrypted FILE
    python -m kevoroom backup-verify status COPIES_JSON [--root HEX]
Exit code 0 means the check passed; 1 means it ran and did not pass;
2 means the input was refused.
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

FORMAT = "KevoRoom backup manifest"
MAX_FILES = 100000
MAX_NAME = 512
_HEX = set("0123456789abcdef")


def _is_hex64(value):
    return isinstance(value, str) and len(value) == 64 and set(value) <= _HEX


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def valid_name(name):
    if not isinstance(name, str) or not name or len(name) > MAX_NAME:
        return False
    if "\0" in name or "\\" in name or name.startswith("/"):
        return False
    if len(name) >= 2 and name[1] == ":" and name[0].isalpha():
        return False
    return all(part not in ("", ".", "..") for part in name.split("/"))


def _check_name(name):
    if not valid_name(name):
        raise ValueError(f"unsafe or empty file name: {str(name)[:80]!r}")
    return name


def _root_of(files):
    lines = "".join(f"{f['sha256']}  {f['size']}  {f['name']}\n" for f in files)
    return hashlib.sha256(lines.encode()).hexdigest()


def _normalize(entries):
    if not isinstance(entries, list):
        raise ValueError("a list of files is needed")
    if len(entries) > MAX_FILES:
        raise ValueError(f"too many files (over {MAX_FILES}); split the set")
    seen, out = set(), []
    for entry in entries:
        name = _check_name(entry.get("name") if isinstance(entry, dict) else None)
        if name in seen:
            raise ValueError(f"two files share the name {name}; rename one")
        seen.add(name)
        size, digest = entry.get("size"), entry.get("sha256")
        if not isinstance(size, int) or isinstance(size, bool) or size < 0 \
                or not _is_hex64(digest):
            raise ValueError(
                f"entry {name} needs a valid size and SHA-256 fingerprint")
        out.append({"name": name, "size": size, "sha256": digest})
    return sorted(out, key=lambda f: f["name"])


def scan_dir(root):
    """Fingerprint every regular file under root. Symlinks are refused, not
    followed: a backup manifest must describe bytes, not pointers."""
    root = Path(root)
    if not root.is_dir():
        raise ValueError(f"not a directory: {root}")
    entries = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"refusing symlink in backup set: {path}")
        if path.is_dir():
            continue
        if not path.is_file():
            raise ValueError(f"refusing non-regular file in backup set: {path}")
        entries.append({
            "name": path.relative_to(root).as_posix(),
            "size": path.stat().st_size,
            "sha256": sha256_file(path),
        })
    return _normalize(entries)


def manifest_for_dir(root, created=None):
    files = scan_dir(root)
    return {
        "format": FORMAT,
        "version": 1,
        "created": created or datetime.now(timezone.utc).isoformat(),
        "files": files,
        "totalBytes": sum(f["size"] for f in files),
        "root": _root_of(files),
    }


def parse_manifest(value):
    """Untrusted manifest in, (manifest, root_ok, computed_root) out.
    Structural damage raises; a root that does not match its own file list
    is reported, not hidden, so tampering still yields a readable receipt."""
    if isinstance(value, (str, bytes)):
        try:
            value = json.loads(value)
        except Exception as exc:
            raise ValueError("that manifest is not readable JSON") from exc
    if not isinstance(value, dict) or value.get("format") != FORMAT:
        raise ValueError("that is not a KevoRoom backup manifest")
    version = value.get("version")
    if not isinstance(version, int) or isinstance(version, bool):
        raise ValueError("that manifest has no readable version")
    if version > 1:
        raise ValueError(
            "that manifest was made by a newer KevoRoom; update, then verify")
    if version != 1 or not isinstance(value.get("files"), list):
        raise ValueError("that manifest file list is damaged")
    files = _normalize(value["files"])
    total = sum(f["size"] for f in files)
    if value.get("totalBytes") != total:
        raise ValueError(
            "that manifest total does not match its file list; treat as damaged")
    computed = _root_of(files)
    manifest = {
        "format": FORMAT, "version": 1,
        "created": value.get("created") if isinstance(value.get("created"), str) else "",
        "files": files, "totalBytes": total, "root": value.get("root"),
    }
    return manifest, _is_hex64(value.get("root")) and value["root"] == computed, computed


def verify_manifest(value, entries):
    manifest, root_ok, computed = parse_manifest(value)
    actual = _normalize(entries)
    want = {f["name"]: f for f in manifest["files"]}
    have = {f["name"]: f for f in actual}
    missing, changed, matched = [], [], 0
    for name, entry in want.items():
        got = have.get(name)
        if got is None:
            missing.append(name)
        elif got["sha256"] != entry["sha256"] or got["size"] != entry["size"]:
            changed.append(name)
        else:
            matched += 1
    extra = [name for name in have if name not in want]
    return {
        "ok": root_ok and not missing and not changed and not extra,
        "rootOk": root_ok, "root": manifest["root"], "computedRoot": computed,
        "matched": matched, "total": len(want),
        "missing": sorted(missing), "changed": sorted(changed),
        "extra": sorted(extra), "totalBytes": manifest["totalBytes"],
    }


def verify_dir(manifest_value, root):
    return verify_manifest(manifest_value, scan_dir(root))


def dedupe_report(entries):
    """Exact duplicates only (same SHA-256); similar files are never
    guessed to be the same."""
    files = _normalize(entries)
    by_hash = {}
    for entry in files:
        by_hash.setdefault(entry["sha256"], []).append(entry)
    groups = [{
        "sha256": digest, "size": group[0]["size"], "copies": len(group),
        "names": sorted(f["name"] for f in group),
        "wastedBytes": group[0]["size"] * (len(group) - 1),
    } for digest, group in by_hash.items() if len(group) > 1]
    groups.sort(key=lambda g: -g["wastedBytes"])
    return {
        "files": len(files), "uniqueFiles": len(by_hash),
        "duplicateFiles": len(files) - len(by_hash),
        "wastedBytes": sum(g["wastedBytes"] for g in groups),
        "groups": groups, "exactOnly": True,
    }


def three_two_one(copies, root=None, now=None, max_age_days=90):
    """Honest 3-2-1 over user-declared copies. A copy counts only with a
    matching manifest root and a fresh verification date."""
    if not isinstance(copies, list):
        raise ValueError("a list of declared copies is needed")
    now = now or datetime.now(timezone.utc)
    counted, excluded = [], []
    for copy in copies:
        if not isinstance(copy, dict):
            excluded.append({"label": "unnamed copy", "reason": "not an object"})
            continue
        label = str(copy.get("label") or "unnamed copy")[:80]
        medium = str(copy.get("medium") or "").strip().lower()
        if not medium:
            excluded.append({"label": label, "reason":
                             "no medium named (this device, external drive, cloud…)"})
            continue
        if root is not None and copy.get("root") != root:
            excluded.append({"label": label, "reason":
                             "manifest root does not match the current manifest"})
            continue
        if root is None and not _is_hex64(copy.get("root")):
            excluded.append({"label": label, "reason":
                             "no verified manifest root recorded"})
            continue
        verified = None
        if isinstance(copy.get("verifiedAt"), str):
            try:
                verified = datetime.fromisoformat(
                    copy["verifiedAt"].replace("Z", "+00:00"))
                if verified.tzinfo is None:
                    verified = verified.replace(tzinfo=timezone.utc)
            except ValueError:
                verified = None
        if verified is None:
            excluded.append({"label": label, "reason":
                             "never verified against a manifest"})
            continue
        age = now - verified
        if age < timedelta(days=-1):
            excluded.append({"label": label, "reason":
                             "verification date is in the future"})
            continue
        if age > timedelta(days=max_age_days):
            excluded.append({"label": label, "reason":
                             f"last verified {age.days} days ago "
                             f"(over {max_age_days}); verify again"})
            continue
        counted.append({"label": label, "medium": medium,
                        "offsite": copy.get("offsite") is True,
                        "verifiedAt": verified.isoformat()})
    media = len({c["medium"] for c in counted})
    offsite = sum(1 for c in counted if c["offsite"])

    def rule(have, need):
        return {"have": have, "need": need, "met": have >= need}

    rules = {"copies": rule(len(counted), 3), "media": rule(media, 2),
             "offsite": rule(offsite, 1)}
    return {
        "counted": counted, "excluded": excluded, "rules": rules,
        "metAll": all(r["met"] for r in rules.values()),
        "honest": "Counts only copies you declared with a matching manifest "
                  f"root verified within {max_age_days} days. This app cannot "
                  "see external drives or cloud copies, so it never claims "
                  "they exist.",
    }


def restore_drill():
    """Synthetic end-to-end drill in a temp dir: make files, manifest them,
    copy as a 'backup', verify the copy, restore elsewhere, compare bytes,
    and prove a flipped byte is caught. Touches no real data."""
    with tempfile.TemporaryDirectory(prefix="kevoroom-restore-drill-") as tmp:
        base = Path(tmp)
        source, backup, restored = base / "source", base / "backup", base / "restored"
        (source / "photos").mkdir(parents=True)
        payloads = {
            "notes.txt": "Restore drill — synthetic data only.\n".encode(),
            "photos/drill-pattern.bin": bytes((i * 31 + 7) & 0xFF for i in range(5000)),
            "empty.txt": b"",
        }
        for name, data in payloads.items():
            (source / name).write_bytes(data)
        manifest = manifest_for_dir(source)
        shutil.copytree(source, backup)
        copy_check = verify_dir(manifest, backup)
        shutil.copytree(backup, restored)
        byte_exact = all((restored / name).read_bytes() == data
                         for name, data in payloads.items())
        victim = backup / "photos" / "drill-pattern.bin"
        damaged = bytearray(victim.read_bytes())
        damaged[123] ^= 0xFF
        victim.write_bytes(bytes(damaged))
        tamper_check = verify_dir(manifest, backup)
        forged = dict(manifest, root="0" * 64)
        forged_check = verify_dir(forged, restored)
        ok = (copy_check["ok"] and byte_exact and not tamper_check["ok"]
              and tamper_check["changed"] == ["photos/drill-pattern.bin"]
              and not forged_check["rootOk"])
        return {
            "ok": ok, "synthetic": True, "files": len(payloads),
            "totalBytes": manifest["totalBytes"], "root": manifest["root"],
            "restoredByteExact": byte_exact,
            "tamperDetected": not tamper_check["ok"]
            and tamper_check["changed"] == ["photos/drill-pattern.bin"],
            "forgedRootDetected": not forged_check["rootOk"],
            "label": "Synthetic drill: made-up files in a temp folder only. "
                     "No real backup was touched, and this does not prove any "
                     "real backup restores — only a real restore proves that.",
        }


def check_encrypted_backup(path, passphrase):
    """Receipt for an encrypted backup: decrypts in memory only, writes no
    plaintext. Imported lazily so the stdlib-only checks above never need
    the cryptography package."""
    from .encrypted_backup import verify_backup
    return verify_backup(path, passphrase)


def _passphrase():
    value = os.environ.get("KEVOROOM_BACKUP_PASSPHRASE")
    if value:
        return value
    import getpass
    return getpass.getpass("Backup passphrase (not echoed): ")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="kevoroom backup-verify")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("manifest"); p.add_argument("dir"); p.add_argument("--out")
    p = sub.add_parser("verify"); p.add_argument("manifest"); p.add_argument("dir")
    p = sub.add_parser("dedupe"); p.add_argument("dir")
    sub.add_parser("drill")
    p = sub.add_parser("check-encrypted"); p.add_argument("file")
    p = sub.add_parser("status"); p.add_argument("copies"); p.add_argument("--root")
    args = parser.parse_args(argv)
    try:
        if args.command == "manifest":
            result = manifest_for_dir(args.dir)
            if args.out:
                out = Path(args.out)
                if out.resolve().is_relative_to(Path(args.dir).resolve()):
                    raise ValueError("manifest destination is inside the scanned "
                                     "directory; it would list itself as extra")
                if out.exists() or out.is_symlink():
                    raise ValueError("manifest destination already exists; refusing overwrite")
                out.write_text(json.dumps(result, indent=2) + "\n")
                result = {"written": str(out), "files": len(result["files"]),
                          "totalBytes": result["totalBytes"], "root": result["root"]}
            passed = True
        elif args.command == "verify":
            result = verify_dir(Path(args.manifest).read_text(), args.dir)
            passed = result["ok"]
        elif args.command == "dedupe":
            result = dedupe_report(scan_dir(args.dir))
            passed = True
        elif args.command == "drill":
            result = restore_drill()
            passed = result["ok"]
        elif args.command == "check-encrypted":
            result = check_encrypted_backup(args.file, _passphrase())
            passed = result["ok"]
        else:  # status
            copies = json.loads(Path(args.copies).read_text())
            result = three_two_one(copies, root=args.root)
            passed = result["metAll"]
    except ImportError as exc:
        print(json.dumps({"ok": False, "error":
                          f"missing dependency for this check: {exc.name}"}))
        return 2
    except (ValueError, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
