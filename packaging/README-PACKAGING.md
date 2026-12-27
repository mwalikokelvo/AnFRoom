# Kevo Room apps: install and run

Real downloadable apps, built by CI from this repo
(`.github/workflows/release-build.yml`) or locally on the
maintainer's VM when CI is unavailable; each release names which. Publishing a release is a
user tap; the workflow only builds artifacts. Every install starts
empty: no account, no bundled memory, no telemetry.

## What each app is (honest model)

- **Windows / Linux / macOS app**: the full room server on your computer,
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
  (Windows/Linux/macOS) bundle the `cryptography` library and the
  build smoke test runs `--self-check`, which imports it; that
  proves the library is inside, not that E2EE was exercised on a
  real Mac (UNVERIFIED until a device test). The Android APK does
  not bundle it, so E2EE-on-Android is UNVERIFIED/not included.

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

## macOS (Apple Silicon only)

1. Download `KevoRoom-<version>-macos-arm64.dmg`. This build is
   arm64 only: it will not run on an Intel Mac (no Intel build is
   included; Intel owners can run from source,
   `python3 -m kevoroom`). Verify the SHA-256 first:
   `shasum -a 256 KevoRoom-<version>-macos-arm64.dmg` and compare
   with `SHA256SUMS.txt` from the release.
2. Open the .dmg and drag `KevoRoom.app` onto `Applications`.
3. Gatekeeper honesty: the app is ad-hoc signed only. There is no
   Apple Developer account, no Developer ID signature, and no
   notarization, so macOS will warn or refuse on first launch.
   That warning is expected for this free build; only continue if
   the SHA-256 matched. First try opening the app once, then go
   to System Settings > Privacy & Security, scroll to the
   KevoRoom message, and choose "Open Anyway" (on older macOS,
   Control-click the app and choose "Open", then "Open" again).
   If macOS instead says the app is "damaged", that is the
   download-quarantine flag on an un-notarized app; only when the
   SHA-256 matched and you trust the source, you can clear it in
   Terminal: `xattr -dr com.apple.quarantine /Applications/KevoRoom.app`
   (this removes that check for this app, so never do it for a
   file whose hash you have not verified).
4. The browser opens the room; first run: register the owner and
   keep the token safe. There is no console window when launched
   by double-click: stop it from the Dock (Quit) or Activity
   Monitor, or launch it in Terminal for a console you can stop
   with Ctrl+C:
   `/Applications/KevoRoom.app/Contents/MacOS/KevoRoom`
   (double-click stop behaviour is UNVERIFIED on a real Mac).
5. Data lives in
   `~/Library/Application Support/KevoRoom/kevoroom.db`.
   Updating means replacing the app in Applications; your data
   folder is untouched.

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
`Get-FileHash <file> -Algorithm SHA256`. On macOS:
`shasum -a 256 <file>`. On Android, compare with
any hash checker app before installing.

## Build it yourself

- Desktop: `pip install pyinstaller==6.11.1 pillow==11.0.0
  cryptography==44.0.0`, `python packaging/make_icons.py icons`,
  then PyInstaller on `packaging/launcher.py` (see workflow).
  macOS uses `--windowed` (a real `KevoRoom.app`), an `.icns`
  built by `iconutil` from the generated PNGs, ad-hoc
  `codesign --sign -`, and an `hdiutil` .dmg; no Apple
  Developer account or signing secret is involved.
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
