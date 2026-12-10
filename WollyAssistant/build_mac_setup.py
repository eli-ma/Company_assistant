"""Собирает установщик Помощника Wolly для macOS."""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DESKTOP = Path.home() / "Desktop"
SETUP = DESKTOP / "Установщик Wolly Mac"
APP = SETUP / "app"
FONTS = ROOT.parent / "WollyWeb" / "web" / "fonts"
FONT_FILES = (
    FONTS / "LT_wave" / "LTWave-Regular.otf",
    FONTS / "Montserrat" / "Montserrat-Regular.ttf",
    FONTS / "Noto_Serif" / "NotoSerif-Regular.ttf",
)

INSTALL_COMMAND = r"""#!/bin/bash
set -e
cd "$(dirname "$0")"
HERE="$(pwd)"
DEST="$HOME/Library/Application Support/WollyAssistant"

echo "Ищу Python с поддержкой окон..."
PY=""
python_ok() {
  [ -x "$1" ] || return 1
  "$1" -c 'import sys, tkinter; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1
}
for candidate in \
  /Library/Frameworks/Python.framework/Versions/3.14/bin/python3 \
  /Library/Frameworks/Python.framework/Versions/3.13/bin/python3 \
  /Library/Frameworks/Python.framework/Versions/3.12/bin/python3 \
  /Library/Frameworks/Python.framework/Versions/3.11/bin/python3 \
  /usr/local/bin/python3 \
  /opt/homebrew/bin/python3
do
  if python_ok "$candidate"; then
    PY="$candidate"
    break
  fi
done
if [ -z "$PY" ]; then
  echo "Нужен Python 3.13 с Tk. Скачайте его и запустите установщик ещё раз."
  open "https://www.python.org/ftp/python/3.13.15/python-3.13.15-macos11.pkg" || true
  exit 1
fi
echo "Python: $("$PY" -c 'import sys; print(sys.version.split()[0])')"

echo "Копирую Помощник Wolly..."
mkdir -p "$DEST"
cp -R "$HERE/app/." "$DEST/"
printf '%s\n' '{}' > "$DEST/config.json"

echo "Устанавливаю библиотеки..."
"$PY" -m venv "$DEST/venv"
"$DEST/venv/bin/pip" install pillow tzdata

echo "Создаю приложение..."
BUNDLE="$HOME/Desktop/Помощник Wolly.app"
rm -rf "$BUNDLE"
mkdir -p "$BUNDLE/Contents/MacOS"
cat > "$BUNDLE/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>
  <string>Помощник Wolly</string>
  <key>CFBundleDisplayName</key>
  <string>Помощник Wolly</string>
  <key>CFBundleIdentifier</key>
  <string>ru.wolly.assistant</string>
  <key>CFBundleExecutable</key>
  <string>wolly</string>
  <key>CFBundleIconFile</key>
  <string>wolly</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>LSMinimumSystemVersion</key>
  <string>11.0</string>
  <key>NSHighResolutionCapable</key>
  <true/>
</dict>
</plist>
PLIST
ICONSET="$(mktemp -d)/wolly.iconset"
mkdir -p "$ICONSET" "$BUNDLE/Contents/Resources"
sips -z 16 16 "$DEST/wolly.png" --out "$ICONSET/icon_16x16.png" >/dev/null
sips -z 32 32 "$DEST/wolly.png" --out "$ICONSET/icon_16x16@2x.png" >/dev/null
sips -z 32 32 "$DEST/wolly.png" --out "$ICONSET/icon_32x32.png" >/dev/null
sips -z 64 64 "$DEST/wolly.png" --out "$ICONSET/icon_32x32@2x.png" >/dev/null
sips -z 128 128 "$DEST/wolly.png" --out "$ICONSET/icon_128x128.png" >/dev/null
sips -z 256 256 "$DEST/wolly.png" --out "$ICONSET/icon_128x128@2x.png" >/dev/null
sips -z 256 256 "$DEST/wolly.png" --out "$ICONSET/icon_256x256.png" >/dev/null
sips -z 512 512 "$DEST/wolly.png" --out "$ICONSET/icon_256x256@2x.png" >/dev/null
iconutil -c icns "$ICONSET" -o "$BUNDLE/Contents/Resources/wolly.icns"
rm -rf "$(dirname "$ICONSET")"
printf '%s\n' '#!/bin/bash' "cd $(printf '%q' "$DEST") || exit 1" "exec $(printf '%q' "$DEST/venv/bin/python") $(printf '%q' "$DEST/app.py")" > "$BUNDLE/Contents/MacOS/wolly"
chmod +x "$BUNDLE/Contents/MacOS/wolly"
mkdir -p "$HOME/Applications"
rm -rf "$HOME/Applications/Помощник Wolly.app"
cp -R "$BUNDLE" "$HOME/Applications/Помощник Wolly.app"

echo "Готово. На рабочем столе появилось приложение «Помощник Wolly»."
open "$BUNDLE"
"""


def write_unix(path: Path, text: str, executable: bool = False) -> None:
    data = text.replace("\r\n", "\n").encode("utf-8")
    path.write_bytes(data)
    if executable:
        path.chmod(0o755)


def main() -> None:
    if SETUP.exists():
        shutil.rmtree(SETUP)
    APP.mkdir(parents=True)
    for name in ("app.py", "autosend_client.py", "bitrix_api.py", "wolly.ico", "wolly.png"):
        shutil.copy2(ROOT / name, APP / name)
    for source in FONT_FILES:
        target = APP / "fonts" / source.parent.name / source.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    (APP / "config.json").write_bytes(b"{}\n")
    write_unix(SETUP / "Установить.command", INSTALL_COMMAND, executable=True)
    zip_path = DESKTOP / "Установщик Wolly Mac.zip"
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in SETUP.rglob("*"):
            if not path.is_file():
                continue
            info = zipfile.ZipInfo.from_file(path, path.relative_to(SETUP.parent).as_posix())
            mode = 0o755 if path.suffix == ".command" else 0o644
            info.create_system = 3
            info.external_attr = (mode & 0xFFFF) << 16
            archive.writestr(info, path.read_bytes())
    print(SETUP)
    print(zip_path)


if __name__ == "__main__":
    main()
