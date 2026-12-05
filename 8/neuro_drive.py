# final_mvp.py организаторов (lesson_3), привязанный к нашей машинке:
# вместо BLE-ESP32 команды идут в USB передатчика (Arduino №1) -> радио 433 МГц -> приёмник -> моторы.
#
#   Этап 1 (виртуальный ЭЭГ-генератор SDK):  python neuro_drive.py COM5
#   Этап 2 (HeadBand):                       python neuro_drive.py COM5 --band 822580
#   Проверка без SDK (Linux):                python3 neuro_drive.py /dev/ttyUSB0 --sim
#   HeadBand под Linux:                      python3 neuro_drive.py /dev/ttyUSB0 --band 822580
#
# Порт можно не указывать — возьмётся первая плата CH340.
# CapsuleSDK есть только под Windows (.dll) и macOS arm64 (.dylib). Под Linux HeadBand читается
# через BrainBit NeuroSDK2 (headband_linux.py, библиотека в neurosdk_linux/), генератора Noise там нет.
import argparse
from collections import deque
from pathlib import Path
import sys
import threading
import time

ROOT = Path(__file__).resolve().parent / "BSc-Neuroscience-and-Neurointerfaces-autumn-2026"
sys.path.insert(0, str(ROOT))

if sys.platform.startswith("linux") and "--band" in sys.argv:
    import headband_linux   # SDK должен загрузиться раньше matplotlib, иначе segfault
    headband_linux.preload()

import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation
import numpy as np
import serial
from serial.tools import list_ports

BIPOLAR_CHANNELS = False
EEG_SECONDS = 5
P2P_WINDOW_SECONDS = 0.5
P2P_THRESHOLD = 0.00004
UPDATE_MS = 100
DRIVE_START_DELAY_SECONDS = 5

ACTIVE_DIRECTION = "F"   # напряжение (p2p выше порога) -> вперёд
IDLE_DIRECTION = "B"     # как в final_mvp: расслабился -> назад. Поставьте "S", чтобы просто стоять
SEND_EVERY = 0.1         # приёмник встаёт через 300 мс без пакетов, пакет в эфире ~70 мс

locator = None
device = None
channel_names = []
device_found = threading.Event()
device_connected = threading.Event()
eeg_received = threading.Event()
stop_event = threading.Event()
data_lock = threading.Lock()

sample_rate = 250.0
eeg_buffers = []
car = None
drive_enabled_at = None


class SerialCarController:
    """Держит текущую команду и шлёт её в передатчик каждые 100 мс (протокол 1 байт: F/B/L/R/Q/E/S)."""

    def __init__(self, port):
        self.ser = serial.Serial(port, 9600, exclusive=True)
        time.sleep(2)  # Arduino перезагружается при открытии порта
        self.command = "S"
        self.last_printed = None
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()
        print("Передатчик подключён:", port)

    def run(self):
        while not stop_event.is_set():
            self.ser.write(self.command.encode())
            time.sleep(SEND_EVERY)

    def send(self, command):
        self.command = command
        if command != self.last_printed:
            print("Команда машинке:", command)
            self.last_printed = command

    def close(self):
        stop_event.set()
        self.thread.join(timeout=1)
        for _ in range(3):
            self.ser.write(b"S")
            time.sleep(SEND_EVERY)
        self.ser.close()


def find_port():
    ports = [p.device for p in list_ports.comports() if p.vid == 0x1A86]  # CH340
    if not ports:
        sys.exit("Передатчик не найден — укажите порт: python neuro_drive.py COM5")
    if len(ports) > 1:
        print("Найдено несколько плат CH340:", ", ".join(ports), "— беру", ports[0])
    return ports[0]


def drive_car(direction):
    if car is None or drive_enabled_at is None:
        return
    if time.monotonic() < drive_enabled_at:
        return
    car.send(direction)


# ---------- CapsuleSDK (как в final_mvp.py) ----------

def on_devices(current_locator, devices, fail_reason):
    global device
    from CapsuleSDK.Device import Device

    if len(devices) == 0:
        print("Capsule не найдена. Причина:", fail_reason.value)
        return

    print(f"Найдено устройств: {len(devices)}")
    selected = None
    for index in range(len(devices)):
        info = devices[index]
        print(f"{index + 1}. {info.get_name()} | серийный номер {info.get_serial()} | прошивка {info.get_firmware()}")
        if args.band in (None, "any") and selected is None:
            selected = info
        elif info.get_serial() == args.band:
            selected = info

    if selected is None:
        print("Устройство с указанным серийным номером не найдено")
        return

    print("\nПодключаемся к", selected.get_serial())
    device = Device(current_locator, selected.get_serial(), current_locator.get_lib())
    device_found.set()


def on_connection(_device, status):
    from CapsuleSDK.Device import Device_Connection_Status

    value = status.value if hasattr(status, "value") else status
    names = {
        Device_Connection_Status.Device_ConnectionState_Disconnected: "отключено",
        Device_Connection_Status.Device_ConnectionState_Connected: "подключено",
        Device_Connection_Status.Device_ConnectionState_UnsupportedConnection: "не поддерживается",
    }
    print("Статус подключения:", names.get(value, value))
    if value == Device_Connection_Status.Device_ConnectionState_Connected:
        device_connected.set()


def on_eeg(_device, eeg):
    with data_lock:
        for sample_index in range(eeg.get_samples_count()):
            values = [eeg.get_processed_value(ch, sample_index) for ch in range(eeg.get_channels_count())]
            for buffer, value in zip(eeg_buffers, values):
                buffer.append(float(value))
    eeg_received.set()


def wait_for(event, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        locator.update()
        if event.is_set():
            return True
        time.sleep(0.02)
    return False


def print_device_info():
    global sample_rate, channel_names, eeg_buffers

    info = device.get_info()
    channels = device.get_channel_names()
    channel_names = [channels.get_name_by_index(i) for i in range(len(channels))]
    sample_rate = float(device.get_eeg_sample_rate())
    eeg_buffers = [deque(maxlen=int(sample_rate * EEG_SECONDS)) for _ in channel_names]

    print("\nИнформация об устройстве")
    print("Название:", info.get_name())
    print("Серийный номер:", info.get_serial())
    print("Прошивка:", info.get_firmware())
    print("Заряд:", device.get_battery_charge(), "%")
    print("Частота дискретизации:", sample_rate, "Гц")
    print("Каналы:", ", ".join(channel_names))


def locator_loop():
    while not stop_event.is_set():
        locator.update()
        time.sleep(0.01)


# ---------- --sim: синтетическая ЭЭГ без SDK (2 с покой, 2 с «напряжение») ----------

def sim_loop():
    rng = np.random.default_rng()
    t0 = time.monotonic()
    n = 0
    while not stop_event.is_set():
        due = int((time.monotonic() - t0) * sample_rate)
        burst = int((time.monotonic() - t0) // 2) % 2 == 1
        amp = 4e-5 if burst else 5e-6
        with data_lock:
            for _ in range(due - n):
                for buffer in eeg_buffers:
                    buffer.append(float(rng.normal(0, amp)))
        n = due
        time.sleep(0.02)


def start_sim():
    global channel_names, eeg_buffers
    channel_names = ["O1", "O2", "T3", "T4"]
    eeg_buffers = [deque(maxlen=int(sample_rate * EEG_SECONDS)) for _ in channel_names]
    threading.Thread(target=sim_loop, daemon=True).start()
    print("Режим --sim: 2 с покой, 2 с «напряжение»")


# ---------- интерфейс (как в final_mvp.py) ----------

def copy_eeg():
    with data_lock:
        return [np.asarray(b) for b in eeg_buffers], list(channel_names), sample_rate


def make_interface():
    channels, names, _ = copy_eeg()
    figure, axes = plt.subplots(3, 1, figsize=(12, 8), gridspec_kw={"height_ratios": [3, 2, 1]},
                                constrained_layout=True)
    eeg_axis, p2p_axis, progress_axis = axes

    eeg_lines = [eeg_axis.plot([], [], linewidth=1.2, label=names[i])[0] for i in range(len(channels))]
    eeg_axis.set(title="ЭЭГ", ylabel="Напряжение, µV")
    eeg_axis.set_xlim(-EEG_SECONDS, 0)
    eeg_axis.legend(loc="upper right", ncol=len(eeg_lines))

    p2p_line, = p2p_axis.plot([], [], linewidth=2, color="#2563eb")
    threshold_line = p2p_axis.axhline(P2P_THRESHOLD, color="#dc2626", linestyle="--", label="Порог")
    p2p_axis.set(title="Peak-to-peak", ylabel="Амплитуда", xlabel="Время, с")
    p2p_axis.legend(loc="upper right")

    progress_axis.barh([0], [100], height=0.55, color="#e2e8f0")
    progress_bar = progress_axis.barh([0], [0], height=0.55, color="#2563eb")[0]
    progress_text = progress_axis.text(50, 0, "0%", ha="center", va="center")
    progress_axis.set(xlim=(0, 100), ylim=(-0.5, 0.5), xlabel="Прогресс")
    progress_axis.set_yticks([])

    for axis in axes:
        axis.grid(alpha=0.2)
        axis.spines[["top", "right"]].set_visible(False)

    p2p_times = deque(maxlen=1000)
    p2p_values = deque(maxlen=1000)
    started_at = time.monotonic()
    progress = 0

    def update(_frame):
        nonlocal progress

        channels, names, rate = copy_eeg()
        all_eeg = []
        for line, values in zip(eeg_lines, channels):
            line.set_data(np.arange(-len(values) + 1, 1) / rate, values)
            all_eeg.extend(values)

        if all_eeg:
            low, high = min(all_eeg), max(all_eeg)
            padding = max((high - low) * 0.1, np.finfo(float).eps)
            eeg_axis.set_ylim(low - padding, high + padding)

        window_size = int(rate * P2P_WINDOW_SECONDS)
        if any(len(values) < window_size for values in channels):
            return eeg_lines

        p2p_by_channel = [float(np.ptp(values[-window_size:])) for values in channels]
        p2p = max(p2p_by_channel)
        elapsed = time.monotonic() - started_at

        p2p_times.append(elapsed)
        p2p_values.append(p2p)
        p2p_line.set_data(p2p_times, p2p_values)
        p2p_axis.set_xlim(max(0, elapsed - 20), max(20, elapsed))

        active = p2p > P2P_THRESHOLD
        progress = np.clip(progress + (2 if active else -1), 0, 100)
        progress_bar.set_color("#16a34a" if active else "#2563eb")
        progress_text.set_text(f"{progress:.0f}%")
        progress_bar.set_width(progress)

        drive_car(ACTIVE_DIRECTION if active else IDLE_DIRECTION)

        y_max = max(max(p2p_values), P2P_THRESHOLD, np.finfo(float).eps)
        p2p_axis.set_ylim(0, y_max * 1.25)
        p2p_axis.set_title("Peak-to-peak   " + "  ".join(f"{n} {v:.2e}" for n, v in zip(names, p2p_by_channel)))
        return [*eeg_lines, p2p_line, threshold_line, progress_bar, progress_text]

    return figure, update


def show_interface():
    global drive_enabled_at
    figure, update = make_interface()
    animation = FuncAnimation(figure, update, interval=UPDATE_MS, blit=False, cache_frame_data=False)  # noqa: F841
    drive_enabled_at = time.monotonic() + DRIVE_START_DELAY_SECONDS
    print("Команды движения включатся через", DRIVE_START_DELAY_SECONDS, "секунд")
    plt.show()


def run_headband_linux():
    """Linux: CapsuleSDK нет, HeadBand читаем через BrainBit NeuroSDK2 (headband_linux.py)."""
    global sample_rate, channel_names, eeg_buffers
    from headband_linux import Headband, CHANNELS

    if not args.band:
        sys.exit("Под Linux генератора Noise нет: используйте --sim (этап 1) или --band SERIAL (этап 2)")
    hb = Headband()
    serial_number = None if args.band == "any" else args.band
    print("Ищем HeadBand", serial_number or "(любой)", "...")
    hb.find(serial_number)
    print("Подключаемся к", hb.info.Name, hb.info.SerialNumber)
    try:
        hb.connect()
        sample_rate = hb.sample_rate
        channel_names = list(CHANNELS)
        eeg_buffers = [deque(maxlen=int(sample_rate * EEG_SECONDS)) for _ in channel_names]
        print("Подключено. Частота", sample_rate, "Гц, заряд", hb.battery(), "%, каналы", ", ".join(channel_names))

        def on_samples(samples):
            with data_lock:
                for sample in samples:
                    for buffer, value in zip(eeg_buffers, sample):
                        buffer.append(float(value))
            eeg_received.set()

        hb.start(on_samples)
        try:
            if not eeg_received.wait(10):
                raise RuntimeError("Не удалось получить ЭЭГ")
            show_interface()
        finally:
            hb.stop()
    finally:
        hb.close()
        print("Нейроинтерфейс отключен")


def run_capsule():
    global locator
    from CapsuleSDK.Capsule import Capsule, Capsule_Log_Level
    from CapsuleSDK.DeviceLocator import DeviceLocator
    from CapsuleSDK.DeviceType import DeviceType

    if sys.platform.startswith("win"):
        library = "CapsuleClient.dll"
    elif sys.platform == "darwin":
        library = "libCapsuleClient.dylib"
    else:
        return run_headband_linux()

    capsule = Capsule(str(ROOT / "CapsuleSDK" / library))
    capsule.set_log_level(Capsule_Log_Level.Error)
    locator = DeviceLocator(capsule.get_lib())
    locator.set_on_devices_list(on_devices)

    device_type = DeviceType.Band if args.band else DeviceType.Noise
    print("Ищем нейроинтерфейс...", "(HeadBand " + args.band + ")" if args.band else "(генератор Noise)")
    locator.request_devices(device_type, 15)
    if not wait_for(device_found, 20):
        raise RuntimeError("Не удалось найти нейроинтерфейс")

    device.set_on_connection_status_changed(on_connection)
    device.set_on_eeg(on_eeg)
    try:
        device.connect(bipolarChannels=BIPOLAR_CHANNELS)
        if not wait_for(device_connected, 40):
            raise RuntimeError("Не удалось подключиться к нейроинтерфейсу")
        print_device_info()
        device.start()
        try:
            if not wait_for(eeg_received, 10):
                raise RuntimeError("Не удалось получить ЭЭГ")
            threading.Thread(target=locator_loop, daemon=True).start()
            show_interface()
        finally:
            stop_event.set()
            device.stop()
    finally:
        if device_connected.is_set():
            device.disconnect()
            print("Нейроинтерфейс отключен")
        device.release()


def main():
    global car
    try:
        car = SerialCarController(args.port or find_port())
    except serial.SerialException as error:
        sys.exit(f"Не удалось открыть порт передатчика (занят wasd_term.py?): {error}")
    try:
        if args.sim:
            start_sim()
            show_interface()
        else:
            run_capsule()
    finally:
        car.close()
        print("Машинка остановлена")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="ЭЭГ (CapsuleSDK) -> машинка по радио 433 МГц")
    parser.add_argument("port", nargs="?", help="порт передатчика: COM5 / /dev/ttyUSB0 (по умолчанию — первая CH340)")
    parser.add_argument("--band", metavar="SERIAL", nargs="?", const="any",
                        help="HeadBand (этап 2): серийный номер или без значения — первый найденный; иначе генератор Noise")
    parser.add_argument("--threshold", type=float, default=P2P_THRESHOLD,
                        help=f"порог peak-to-peak в вольтах (по умолчанию {P2P_THRESHOLD:g}, как в final_mvp)")
    parser.add_argument("--sim", action="store_true", help="синтетическая ЭЭГ без SDK — проверка цепочки на Linux")
    args = parser.parse_args()
    P2P_THRESHOLD = args.threshold
    main()
