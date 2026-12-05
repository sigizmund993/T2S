# Живой график сырого сигнала HeadBand под Linux (BrainBit NeuroSDK2, headband_linux.py).
#   python3 headband_plot.py 822496             — сырые данные, мкВ
#   python3 headband_plot.py 822496 --filtered  — через фильтр 1–40 Гц + 50 Гц (как у Capsule)
# Закрыть окно — отключиться.
from collections import deque
import sys
import threading

import headband_linux
headband_linux.preload()   # SDK раньше matplotlib, иначе segfault

import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation
import numpy as np

SECONDS = 5
serial_number = next((a for a in sys.argv[1:] if not a.startswith("-")), None)
filtered = "--filtered" in sys.argv

hb = headband_linux.Headband()
print("Ищем HeadBand", serial_number or "(любой)", "...")
hb.find(serial_number)
print("Подключаемся к", hb.info.Name, hb.info.SerialNumber)
hb.connect()
rate = hb.sample_rate
print("Подключено. Частота", rate, "Гц, заряд", hb.battery(), "%")

names = headband_linux.CHANNELS
buffers = [deque(maxlen=int(rate * SECONDS)) for _ in names]
lock = threading.Lock()


def on_samples(samples):
    with lock:
        for sample in samples:
            for buffer, value in zip(buffers, sample):
                buffer.append(value * 1e6)  # В -> мкВ


hb.start(on_samples, filtered=filtered)

figure, axes = plt.subplots(len(names), 1, sharex=True, figsize=(12, 8), constrained_layout=True)
figure.suptitle(f"HeadBand {hb.info.SerialNumber} — {'фильтр 1–40 Гц' if filtered else 'сырой сигнал'}, {rate:g} Гц")
lines = []
for axis, name in zip(axes, names):
    line, = axis.plot([], [], linewidth=0.8)
    axis.set_ylabel(f"{name}, мкВ")
    axis.set_xlim(-SECONDS, 0)
    axis.grid(alpha=0.2)
    lines.append(line)
axes[-1].set_xlabel("Время, с")


def update(_frame):
    with lock:
        data = [np.asarray(b) for b in buffers]
    for axis, line, values, name in zip(axes, lines, data, names):
        if len(values) < 2:
            continue
        line.set_data(np.arange(-len(values) + 1, 1) / rate, values)
        low, high = values.min(), values.max()
        pad = max((high - low) * 0.1, 1.0)
        axis.set_ylim(low - pad, high + pad)
        recent = values[-int(rate * 0.5):]
        axis.set_title(f"{name}: размах за 0,5 с {np.ptp(recent):.0f} мкВ, среднее {values.mean():.0f} мкВ",
                       fontsize=9, loc="left")
    return lines


animation = FuncAnimation(figure, update, interval=100, cache_frame_data=False)
try:
    plt.show()
finally:
    hb.stop()
    hb.close()
    print("HeadBand отключён")
