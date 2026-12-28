# Backup verification — functioning honesty

Original local slices: `kevoroom/backup_verify.py` (stdlib-only checks),
`verify_backup` in `kevoroom/encrypted_backup.py`, wired as
`python -m kevoroom backup-verify …`. Nothing uploads, syncs or deletes.

Commands (exit 0 pass, 1 ran-but-did-not-pass, 2 input refused):

- `manifest DIR [--out FILE]` — SHA-256 per regular file under DIR (symlinks
  and non-regular files refused, not followed), sorted list, total bytes and
  a manifest root hash. Refuses to overwrite, and refuses an `--out` inside
  the scanned directory (it would list itself as extra).
- `verify MANIFEST DIR` — re-fingerprints and names matched, missing, changed
  and extra files. A manifest whose root does not match its own file list is
  reported as tampered/damaged. Hostile manifests (traversal names, duplicate
  names, bad fingerprints, wrong totals, newer version) fail closed.
- `dedupe DIR` — exact-fingerprint duplicate groups and extra-copy bytes,
  keeping one copy. Similar files are never guessed to be duplicates.
- `drill` — synthetic restore drill in a temp folder: manifest, copy as a
  backup, verify, restore byte-exact, and proof a flipped byte and a forged
  root are caught. Touches no real data and says so.
- `check-encrypted FILE` — decrypts an encrypted backup in memory only and
  returns a receipt (container and plaintext fingerprints and sizes); no
  plaintext is written. Passphrase comes from `KEVOROOM_BACKUP_PASSPHRASE`
  or a no-echo prompt, never argv. Needs the `cryptography` package
  (requirements-e2ee.txt); without it the command refuses with that reason.
- `status COPIES_JSON [--root HEX]` — honest 3-2-1 over copies the user
  declares in JSON (`label`, `medium`, `offsite`, `verifiedAt`, `root`).
  A copy counts only with a matching manifest root verified within 90 days;
  stale, unverified, wrong-root, future-dated and medium-less declarations
  are listed as not counted, with the reason.

Manual / not built, stated in every receipt: this app cannot see external
drives or cloud copies, so it never claims a copy exists — moving backups
and manifests off this device is the user's manual step. The drill is
synthetic and does not prove any real backup restores.

Tests: `tests/test_backup_verify.py` (hostile manifests/names, symlink
refusal, tamper/forgery, dedupe, 3-2-1 counting, drill, CLI exit codes;
encrypted-verify receipt tests run where `cryptography` is installed, as in
CI, and skip with that reason where it is not).
