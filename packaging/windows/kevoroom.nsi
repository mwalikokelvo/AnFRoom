; Kevo Room Windows installer (NSIS 3).
; Build: stage the portable folder first (embeddable Python 3.12 amd64
; + unpacked cryptography/cffi/pycparser wheels in python\Lib\site-packages,
; kevoroom package + launcher.py in app\, KevoRoom.bat, kevoroom.ico,
; README.md), then:
;   makensis -DPAYLOAD=<staged folder> -DOUTFILE=<installer.exe> kevoroom.nsi
; This is the form shipped in v0.2.0 (built locally). The CI workflow
; instead builds a PyInstaller portable exe; both run the same room code.
Unicode True
Name "Kevo Room 0.2.0"
OutFile "${OUTFILE}"
Icon "${PAYLOAD}\kevoroom.ico"
RequestExecutionLevel user
SilentInstall silent
Section
  SetOutPath "$LOCALAPPDATA\KevoRoomApp\0.2.0"
  File /r "${PAYLOAD}\*.*"
  CreateShortcut "$DESKTOP\Kevo Room.lnk" "$LOCALAPPDATA\KevoRoomApp\0.2.0\python\python.exe" '"$LOCALAPPDATA\KevoRoomApp\0.2.0\app\launcher.py"' "$LOCALAPPDATA\KevoRoomApp\0.2.0\kevoroom.ico"
  Exec '"$LOCALAPPDATA\KevoRoomApp\0.2.0\python\python.exe" "$LOCALAPPDATA\KevoRoomApp\0.2.0\app\launcher.py"'
SectionEnd
