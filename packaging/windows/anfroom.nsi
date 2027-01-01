; AnFRoom Windows installer (NSIS 3).
; Build: stage the portable folder first (embeddable Python 3.12 amd64
; + unpacked cryptography/cffi/pycparser wheels in python\Lib\site-packages,
; anfroom package + launcher.py in app\, AnFRoom.bat, anfroom.ico,
; README.md), then:
;   makensis -DPAYLOAD=<staged folder> -DOUTFILE=<installer.exe> anfroom.nsi
; This is the form shipped in v0.2.0 (built locally). The CI workflow
; instead builds a PyInstaller portable exe; both run the same room code.
Unicode True
Name "AnFRoom 0.2.2"
OutFile "${OUTFILE}"
Icon "${PAYLOAD}\anfroom.ico"
RequestExecutionLevel user
SilentInstall silent
Section
  SetOutPath "$LOCALAPPDATA\AnFRoomApp\0.2.2"
  File /r "${PAYLOAD}\*.*"
  CreateShortcut "$DESKTOP\AnFRoom.lnk" "$LOCALAPPDATA\AnFRoomApp\0.2.2\python\python.exe" '"$LOCALAPPDATA\AnFRoomApp\0.2.2\app\launcher.py"' "$LOCALAPPDATA\AnFRoomApp\0.2.2\anfroom.ico"
  Exec '"$LOCALAPPDATA\AnFRoomApp\0.2.2\python\python.exe" "$LOCALAPPDATA\AnFRoomApp\0.2.2\app\launcher.py"'
SectionEnd
