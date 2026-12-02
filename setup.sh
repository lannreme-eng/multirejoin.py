#!/data/data/com.termux/files/usr/bin/bash

PYTHON_URL="https://raw.githubusercontent.com/lannreme-eng/multirejoin.py/main/multirejoin.py"
TARGET_FILE="/sdcard/Download/multirejoin.py"

pkg update -y && pkg install python curl -y
termux-setup-storage
sleep 2
curl -sL "$PYTHON_URL" -o "$TARGET_FILE"
chmod +x "$TARGET_FILE"

su -c "export PATH=$PATH:/data/data/com.termux/files/usr/bin && export TERM=xterm-256color && cd /sdcard/Download && python multirejoin.py"
