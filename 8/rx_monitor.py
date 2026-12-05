# Показывает команды, которые приёмник получил по радио.
# Запуск: python3 rx_monitor.py /dev/ttyUSB0   (приёмник подключён по USB)
import sys, time, serial

NAMES = {"F": "вперёд", "B": "назад", "L": "влево", "R": "вправо",
         "Q": "вперёд-влево", "E": "вперёд-вправо", "S": "стоп"}
port = sys.argv[1] if len(sys.argv) > 1 else "/dev/ttyUSB0"
ser = serial.Serial(port, 9600, timeout=1)
print(f"Слушаю {port}, Ctrl+C — выход")
last = None
while True:
    line = ser.readline().decode(errors="replace").strip()
    if not line:
        continue
    t = time.strftime("%H:%M:%S")
    if line != last:  # повторы одной команды не засоряют вывод
        print(f"{t}  {line:<3} {NAMES.get(line, '')}", flush=True)
    last = line
