# Пассивное измерение сигнала: считает пакеты, которые принял приёмник,
# пока wasd_term.py шлёт команды (раз в 100 мс => ждём 10 пакетов/с).
# На приёмнике должен быть receiver_test.ino.
# Запуск: python3 rx_rate.py /dev/ttyUSB0 ; Ctrl+C — выход
import sys, time, serial

port = sys.argv[1] if len(sys.argv) > 1 else "/dev/ttyUSB0"
EXPECTED_PER_S, WINDOW = 10, 2.0
rx = serial.Serial(port, 9600, timeout=0.1)
time.sleep(2.5)
rx.reset_input_buffer()
print("Нужно, чтобы wasd_term.py был запущен. Ctrl+C — выход")
while True:
    got, last, t0 = 0, "", time.time()
    while time.time() - t0 < WINDOW:
        for line in rx.read(1000).decode(errors="replace").splitlines():
            if line.startswith("got: "):
                got += 1
                last = line[5:]
    pct = min(100, round(100 * got / (EXPECTED_PER_S * WINDOW)))
    print(f"{time.strftime('%H:%M:%S')}  {pct:3d}%  {'#' * (pct // 5):<20}  команда: {last or '-'}", flush=True)
