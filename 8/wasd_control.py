# Запуск на компьютере: python3 wasd_control.py /dev/ttyUSB0   (Windows: COM3)
# pip install pyserial pynput
import sys, time, serial
from pynput import keyboard

port = sys.argv[1] if len(sys.argv) > 1 else "/dev/ttyUSB0"
ser = serial.Serial(port, 9600)
time.sleep(2)  # Arduino перезагружается при открытии порта
pressed = set()
RU = {"ц": "w", "ф": "a", "ы": "s", "в": "d"}  # работает и в русской раскладке

def on_press(k):
    if hasattr(k, "char") and k.char: pressed.add(RU.get(k.char.lower(), k.char.lower()))
def on_release(k):
    if hasattr(k, "char") and k.char: pressed.discard(RU.get(k.char.lower(), k.char.lower()))
    if k == keyboard.Key.esc: return False

def command():
    w, a, s, d = ("w" in pressed, "a" in pressed, "s" in pressed, "d" in pressed)
    if w and a: return b"Q"
    if w and d: return b"E"
    if w: return b"F"
    if s: return b"B"
    if a: return b"L"
    if d: return b"R"
    return b"S"

with keyboard.Listener(on_press=on_press, on_release=on_release) as lst:
    print("WASD — ехать, Esc — выход")
    while lst.running:
        ser.write(command())
        time.sleep(0.05)
    ser.write(b"S")
