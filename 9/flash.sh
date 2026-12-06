#!/usr/bin/env bash
# Пересобрать словарь, собрать и прошить Pico 2.  ./flash.sh [порт]
set -e
cd "$(dirname "$0")"
python3 t9.py
arduino-cli compile --fqbn rp2040:rp2040:rpipico2 pico_t9
PORT=${1:-$(ls /dev/ttyACM* 2>/dev/null | head -1)}
[ -n "$PORT" ] || { echo "Pico не найден (нет /dev/ttyACM*)"; exit 1; }
arduino-cli upload --fqbn rp2040:rp2040:rpipico2 -p "$PORT" pico_t9
