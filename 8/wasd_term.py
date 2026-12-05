# Управление из терминала (работает под Wayland, без pynput).
# Запуск: python3 wasd_term.py /dev/ttyUSB1   — окно терминала должно быть в фокусе.
# Держите W/A/S/D (или Ц/Ф/Ы/В); Q — выход.
import sys, time, select, termios, tty, serial

port = sys.argv[1] if len(sys.argv) > 1 else "/dev/ttyUSB1"
try:
    ser = serial.Serial(port, 9600, exclusive=True)  # второй экземпляр не запустится
except serial.SerialException as e:
    sys.exit(f"Порт {port} занят — управление уже запущено в другом окне? ({e})")
time.sleep(2)  # Arduino перезагружается при открытии порта

KEYS = {"w": b"F", "s": b"B", "a": b"L", "d": b"R",
        "ц": b"F", "ы": b"B", "ф": b"L", "в": b"R"}
SEND_EVERY = 0.1   # пакет по радио ~70 мс, чаще слать нельзя
FIRST_HOLD = 0.6   # пауза автоповтора клавиатуры после первого нажатия
REPEAT_HOLD = 0.15 # пока клавиша держится, символы идут чаще этого

fd = sys.stdin.fileno()
old = termios.tcgetattr(fd)
tty.setcbreak(fd)
cmd, last_key, last_time, repeating, last_send = b"S", None, 0.0, False, 0.0
print("WASD — ехать (держать), Q — выход")
try:
    while True:
        if select.select([sys.stdin], [], [], 0.02)[0]:
            ch = sys.stdin.read(1).lower()
            if ch in ("q", "й"):
                break
            if ch in KEYS:
                now = time.time()
                repeating = (ch == last_key and now - last_time < FIRST_HOLD)
                last_key, last_time, cmd = ch, now, KEYS[ch]
        hold = REPEAT_HOLD if repeating else FIRST_HOLD
        if cmd != b"S" and time.time() - last_time > hold:
            cmd, last_key, repeating = b"S", None, False
        if time.time() - last_send >= SEND_EVERY:
            ser.write(cmd); last_send = time.time()
finally:
    ser.write(b"S")
    termios.tcsetattr(fd, termios.TCSADRAIN, old)
