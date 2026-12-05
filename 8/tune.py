# Настройка катушки приёмника: передатчик шлёт пакеты, показываем, сколько дошло.
# На приёмнике должен быть залит receiver_test.ino.
# Запуск: python3 tune.py /dev/ttyUSB0 /dev/ttyUSB1   (приёмник, передатчик); Ctrl+C — выход
import sys, time, serial

rx_port = sys.argv[1] if len(sys.argv) > 1 else "/dev/ttyUSB0"
tx_port = sys.argv[2] if len(sys.argv) > 2 else "/dev/ttyUSB1"
rx = serial.Serial(rx_port, 9600, timeout=0)
tx = serial.Serial(tx_port, 9600)
time.sleep(2.5)
rx.reset_input_buffer()

GAP, WINDOW = 0.15, 2.0   # пакет раз в 150 мс, итог каждые 2 с
best = 0
print("Крутите сердечник по 1/8 оборота и ждите 2 строки. Цель — максимум.")
while True:
    sent, got, t0 = 0, 0, time.time()
    while time.time() - t0 < WINDOW:
        tx.write(b"S"); sent += 1
        time.sleep(GAP)
        got += rx.read(1000).count(b"got")
    pct = min(100, round(100 * got / sent))
    best = max(best, pct)
    bar = "#" * (pct // 5)
    print(f"{time.strftime('%H:%M:%S')}  {pct:3d}%  {bar:<20}  лучший: {best}%", flush=True)
