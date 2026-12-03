#!/data/data/com.termux/files/usr/bin/bash

PYTHON_URL="https://raw.githubusercontent.com/lannreme-eng/multirejoin.py/main/multirejoin.py"
TARGET_FILE="/sdcard/Download/multirejoin.py"

if ! command -v python >/dev/null 2>&1 || ! command -v curl >/dev/null 2>&1; then
    pkg update -y && pkg install python curl -y
fi

if [ ! -d "/sdcard/Download" ]; then
    termux-setup-storage
    sleep 2
fi

curl -sL "$PYTHON_URL" -o "$TARGET_FILE"
chmod +x "$TARGET_FILE"
echo "[OK] multirejoin.py siap di /sdcard/Download/multirejoin.py"
