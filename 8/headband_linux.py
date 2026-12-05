# HeadBand под Linux через BrainBit NeuroSDK2 (CapsuleSDK от Neiry есть только для Windows/macOS,
# но внутри него тот же NeuroSDK — класс NTDevice::Headband::HeadbandBleProtocol).
# Библиотека: 8/neurosdk_linux/ (ставится ./setup_neurosdk_linux.sh). Каналы O1, O2, T3, T4, значения в вольтах.
#
# Проверка отдельно:  python3 headband_linux.py            — найти все HeadBand рядом
#                     python3 headband_linux.py 822580     — подключиться и печатать p2p 5 с
import ctypes
from pathlib import Path
import sys
import threading
import time

SDK_DIR = Path(__file__).resolve().parent / "neurosdk_linux"
sys.path.insert(0, str(SDK_DIR))

CHANNELS = ["O1", "O2", "T3", "T4"]
BANDPASS = (1.0, 40.0)   # Гц — как «processed» у Capsule: убрать постоянную составляющую и ВЧ-шум
NOTCH = 50.0             # Гц — сетевая наводка


class StreamFilter:
    """Потоковый фильтр по каналам: полоса BANDPASS + режекция NOTCH (состояние хранится между пакетами)."""

    def __init__(self, rate, channels):
        import warnings
        warnings.filterwarnings("ignore", message="A NumPy version")  # scipy 1.8 из apt ворчит на numpy 1.26
        import numpy as np
        from scipy import signal

        self.np, self.signal = np, signal
        band = signal.butter(4, BANDPASS, btype="bandpass", fs=rate, output="sos")
        notch = signal.tf2sos(*signal.iirnotch(NOTCH, 30, fs=rate)) if NOTCH < rate / 2 else np.empty((0, 6))
        self.sos = np.vstack([band, notch])
        self.zi = None
        self.channels = channels

    def __call__(self, samples):
        x = self.np.asarray(samples, dtype=float)          # (n, channels)
        if self.zi is None:                                 # старт без «звона» от постоянной составляющей
            self.zi = self.signal.sosfilt_zi(self.sos)[:, :, None] * x[0][None, None, :]
        y, self.zi = self.signal.sosfilt(self.sos, x, axis=0, zi=self.zi)
        return [tuple(row) for row in y]


def preload():
    """Загрузить SDK ДО matplotlib: если первой загружен matplotlib.pyplot, libneurosdk2 падает (segfault) при поиске."""
    _sdk()


def _sdk():
    try:
        # libneurosdk2 1.0.6.39 (единственная с HeadBand) собрана под Ubuntu 24.04 — недостающие в 22.04
        # функции glibc/GLib/libc++abi даёт прокладка (neurosdk_compat.c), грузим её первой и глобально
        shim = SDK_DIR / "libneurosdk_compat.so"
        if shim.exists():
            ctypes.CDLL(str(shim), mode=ctypes.RTLD_GLOBAL)
        from neurosdk.scanner import Scanner
        from neurosdk.cmn_types import SensorFamily, SensorCommand, SensorSamplingFrequency
    except OSError as error:  # не загрузилась .so
        sys.exit(f"Не загрузилась libneurosdk2.so: {error}\n"
                 "Нужны: sudo apt install libc++1 libc++abi1 и ./setup_neurosdk_linux.sh (собирает прокладку)")
    except ImportError:
        sys.exit("Нет 8/neurosdk_linux — запустите ./setup_neurosdk_linux.sh")
    return Scanner, SensorFamily, SensorCommand, SensorSamplingFrequency


class Headband:
    """Минимальная замена CapsuleSDK: find() -> connect() -> start(callback) -> stop() -> close().
    callback(samples) получает список кортежей (O1, O2, T3, T4) в вольтах."""

    def __init__(self):
        self.Scanner, self.SensorFamily, self.SensorCommand, self.Freq = _sdk()
        self.scanner = self.Scanner([self.SensorFamily.LEHeadband])
        self.sensor = None
        self.info = None
        self.sample_rate = 250.0

    def scan(self, seconds=10):
        self.scanner.start()
        time.sleep(seconds)
        self.scanner.stop()
        return self.scanner.sensors()

    def find(self, serial=None, timeout=20):
        """Ищет HeadBand; serial=None — первый найденный."""
        self.scanner.start()
        deadline = time.monotonic() + timeout
        try:
            while time.monotonic() < deadline:
                for info in self.scanner.sensors():
                    if serial is None or info.SerialNumber == serial:
                        self.info = info
                        return info
                time.sleep(0.5)
        finally:
            self.scanner.stop()
        seen = ", ".join(f"{i.Name} {i.SerialNumber}" for i in self.scanner.sensors()) or "ничего"
        raise RuntimeError(f"HeadBand {serial or ''} не найден (видно: {seen})")

    def connect(self):
        self.sensor = self.scanner.create_sensor(self.info)  # блокирует до подключения
        try:
            freq = self.sensor.sampling_frequency
            self.sample_rate = float(freq.name.replace("FrequencyHz", ""))
        except Exception:
            pass  # у HeadBand 250 Гц
        return self.sensor

    def battery(self):
        try:
            return self.sensor.batt_power
        except Exception:
            return "?"

    def start(self, callback, filtered=True):
        """filtered=True — как get_processed_value у Capsule (1–40 Гц + 50 Гц режекция), иначе сырые вольты."""
        filt = StreamFilter(self.sample_rate, len(CHANNELS)) if filtered else None

        def on_signal(_sensor, data):
            samples = [(d.O1, d.O2, d.T3, d.T4) for d in data]
            if samples:
                callback(filt(samples) if filt else samples)

        self.sensor.signalDataReceived = on_signal
        self.sensor.exec_command(self.SensorCommand.StartSignal)

    def stop(self):
        if self.sensor is not None:
            self.sensor.exec_command(self.SensorCommand.StopSignal)
            self.sensor.signalDataReceived = None

    def close(self):
        if self.sensor is not None:
            self.sensor.disconnect()
            self.sensor = None
        del self.scanner


if __name__ == "__main__":
    hb = Headband()
    if len(sys.argv) < 2:
        print("Сканирую 10 с...")
        for i in hb.scan(10):
            print(f"{i.Name} | серийный номер {i.SerialNumber} | {i.Address} | RSSI {i.RSSI}")
        sys.exit()
    hb.find(sys.argv[1])
    print("Найден:", hb.info.Name, hb.info.SerialNumber, "— подключаюсь")
    hb.connect()
    print("Подключено. Частота", hb.sample_rate, "Гц, заряд", hb.battery(), "%")
    buf, lock = [], threading.Lock()

    def collect(samples):
        with lock:
            buf.extend(samples)

    raw = "--raw" in sys.argv
    hb.start(collect, filtered=not raw)
    print("сырой сигнал" if raw else f"фильтр {BANDPASS[0]:g}–{BANDPASS[1]:g} Гц + {NOTCH:g} Гц; порог final_mvp 4.00e-05")
    for _ in range(int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2].isdigit() else 5):
        time.sleep(1)
        with lock:
            chunk, buf[:] = list(buf), []
        if chunk:
            p2p = [max(c) - min(c) for c in zip(*chunk)]
            print(f"{len(chunk)} отсчётов/с  p2p: " + "  ".join(f"{n} {v:.2e}" for n, v in zip(CHANNELS, p2p)))
        else:
            print("нет данных")
    hb.stop()
    hb.close()
