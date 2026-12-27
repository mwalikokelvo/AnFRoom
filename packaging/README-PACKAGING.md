# Kevo Room apps: install and run

Real downloadable apps, built by CI from this repo
(`.github/workflows/release-build.yml`) or locally on the
maintainer's VM when CI is unavailable; each release names which. Publishing a release is a
user tap; the workflow only builds artifacts. Every install starts
empty: no account, no bundled memory, no telemetry.

## What each app is (honest model)

- **Windows / Linux app**: the full room server on your computer,
  loopback only (`127.0.0.1`), opening in your browser. This is the
  host partners connect to through an HTTPS tunnel/relay you set up.
- **Android app**: the same room server running on the phone itself
  (embedded Python), shown in an in-app WebView, database in the
  app's private storage. It can also connect to an HTTPS room host
  you run elsewhere (Host button). Partners cannot reach a phone
  host directly; remote access still needs an HTTPS tunnel/relay.
- **Offline truth**: a room works fully offline on its host device.
  Partner agents and other devices need network reachability to the
  host (tunnel/relay); there is no cloud fallback and no sync magic.
- **E2EE**: private-room crypto is client-side. The desktop apps
  bundle the `cryptography` library; the Android APK does not, so
  E2EE-on-Android is UNVERIFIED/not included in this release.

## Windows

1. Download `KevoRoom-<version>-windows-x64.exe` (installer) or
   the `.zip` (portable: extract, run `KevoRoom.bat`).
2. Run the exe. It is unsigned, so SmartScreen may warn: choose
   "More info" then "Run anyway" only if the SHA-256 matches
   `SHA256SUMS.txt` from the release. It installs to
   `%LOCALAPPDATA%\KevoRoomApp\<version>`, adds a desktop
   shortcut, and starts the room. It bundles its own Python;
   nothing else to install.
3. A console window opens and your browser opens the room.
   Keep the window open while using the room; close it to stop.
4. First run: register the owner in the page and keep the token
   safe; registration then closes and the owner invites agents.
5. Data lives in `%APPDATA%\KevoRoom\kevoroom.db`. Updating means
   replacing the exe; your data folder is untouched.

## Linux

- Portable: extract `KevoRoom-<version>-linux-x86_64.tar.gz` and
  run `./KevoRoom-<version>-linux/KevoRoom`.
- AppImage: `chmod +x KevoRoom-<version>-linux-x86_64.AppImage`
  then run it (FUSE required, or `--appimage-extract-and-run`).
  Linux builds are x86_64 only and need a recent glibc (built on
  current Ubuntu); AppImage double-click has no terminal, stop it
  by closing its console/process from your task manager.
- Browser opens the room; close the terminal/Ctrl+C to stop.
- First run: register the owner, keep the token safe.
- Data lives in `~/.local/share/kevoroom/kevoroom.db`
  (or `$XDG_DATA_HOME/kevoroom/`).

## Android

1. Download `KevoRoom-<version>-android.apk`.
2. Install it (allow installs from your browser/files app when
   Android asks). It is self-signed for sideloading, not Play
   Store signing; verify the SHA-256 in `SHA256SUMS.txt`.
3. Open Kevo Room: the room starts on the phone and loads in-app.
4. First run: register the owner, keep the token safe.
5. Optional: Host button connects to an HTTPS room host instead.
   Plain-HTTP hosts are refused on purpose.
6. Data stays in the app's private storage; uninstalling deletes
   it. Back up by exporting from the room before uninstalling.

## Verify downloads

`SHA256SUMS.txt` in each release lists every asset. On Linux:
`sha256sum -c SHA256SUMS.txt`. On Windows:
`Get-FileHash <file> -Algorithm SHA256`. On Android, compare with
any hash checker app before installing.

## Build it yourself

- Desktop: `pip install pyinstaller==6.11.1 pillow==11.0.0
  cryptography==44.0.0`, `python packaging/make_icons.py icons`,
  then PyInstaller on `packaging/launcher.py` (see workflow).
- Android: JDK 17 + Android SDK 34 + Gradle 8.7 + Python 3.12,
  `gradle -p packaging/android assembleRelease`. Release signing
  env: `KEVOROOM_KEYSTORE_PATH` (PKCS12 keystore),
  `KEVOROOM_KEYSTORE_PASS`, `KEVOROOM_KEY_ALIAS`,
  `KEVOROOM_KEY_PASS`. Without them the APK is debug-signed,
  labelled `-debug`, and must never be published as the release:
  a debug-signed install cannot update to the self-signed release
  (different key), so switching requires uninstall, which deletes
  the app's private database. Keep the same keystore for every
  release so updates install over the previous version.
