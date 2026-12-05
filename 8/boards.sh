#!/usr/bin/env bash
# Определяет, на каком ttyUSB приёмник и передатчик (по строкам в прошивке), и:
#   ./boards.sh tune     — заливает receiver_test.ino на приёмник и запускает tune.py
#   ./boards.sh restore  — возвращает рабочий receiver.ino на приёмник
#   ./boards.sh          — только показывает, где какая плата
set -u
cd "$(dirname "$0")"
GCC=$HOME/.arduino15/packages/arduino/tools/avr-gcc/7.3.0-atmel3.6.1-arduino7/bin/
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
RX=""; TX=""
for p in /dev/ttyUSB*; do
  [ -e "$p" ] || continue
  avrdude -q -p atmega328p -c arduino -P "$p" -b 115200 -U flash:r:"$TMP/d.bin":r >/dev/null 2>&1 || { echo "$p: не читается (порт занят?)"; continue; }
  if strings "$TMP/d.bin" | grep -q -e "rx ready" -e "got: "; then RX=$p; echo "$p: приёмник"
  elif strings "$TMP/d.bin" | grep -q "radio init failed"; then TX=$p; echo "$p: передатчик"
  else echo "$p: неизвестная прошивка"; fi
done
flash() { arduino --board arduino:avr:uno --port "$1" --pref compiler.path="$GCC" --upload "$2" >/dev/null 2>&1 && echo "залито $2 -> $1" || { echo "ОШИБКА прошивки $2 -> $1"; exit 1; }; }
case "${1:-}" in
  tune)    [ -n "$RX" ] && [ -n "$TX" ] || { echo "Нужны обе платы"; exit 1; }
           flash "$RX" receiver_test/receiver_test.ino; exec python3 tune.py "$RX" "$TX" ;;
  restore) [ -n "$RX" ] || { echo "Приёмник не найден"; exit 1; }
           flash "$RX" receiver/receiver.ino ;;
esac
