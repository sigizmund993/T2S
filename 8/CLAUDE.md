# Т²С «Один в школе» — задание 8: робот на радиоуправлении (WASD)

Колёсный робот, которым управляют клавишами WASD с компьютера по радио 433 МГц.
По регламенту (`../Основной регламент Т2С Один в школе.docx`) можно использовать только детали набора «Нейро»
(см. `photo_2026-12-04_19-15-34.jpg`): 2 × Arduino (Iskra Uno), радиомодули 433 МГц (`photo_2026-12-04_19-13-55.jpg`),
Amperka Motor Shield, Troyka Shield, плата питания, платформа с моторами.

## Схема

```
ПК --USB--> Arduino №1 (передатчик) ~~433 МГц~~> Arduino №2 (приёмник) --> Motor Shield --> 2 мотора
```

| Плата | Что подключено | Пины |
|---|---|---|
| №1, передатчик (`transmitter/`) | XY-FST / FS1000A, 3 вывода | DATA → D12, VCC → 5V, GND |
| №2, приёмник (`receiver/`) | MX-RM-5V, 4 вывода | DATA (любой средний) → D11, VCC → 5V (только 5 В!), GND |
| №2, приёмник | Amperka Motor Shield | M1: DIR D4 / PWM D5, M2: DIR D7 / PWM D6 |

- Библиотека RadioHead, `RH_ASK radio(2000, 11, 12, 10)` — 2000 бит/с, rx D11, tx D12, ptt D10.
- RH_ASK на Uno занимает Timer1 → ШИМ на D9/D10 недоступен. Моторы на D5/D6 (Timer0) — конфликта нет.

## Протокол

Один байт на пакет: `F` вперёд, `B` назад, `L` влево, `R` вправо, `Q` вперёд-влево, `E` вперёд-вправо, `S` стоп.
Приёмник останавливает моторы, если 300 мс нет пакетов (`TIMEOUT` в `receiver.ino`).
Пакет в эфире занимает ~70 мс — слать чаще раза в 100 мс нельзя, иначе передатчик идёт встык и приёмник теряет пакеты.

## Файлы

| Файл | Назначение |
|---|---|
| `transmitter/transmitter.ino` | Arduino №1: байт из USB → радио |
| `receiver/receiver.ino` | Arduino №2: радио → моторы; лог принятых команд в Serial 9600 (`rx ready`, команда, `timeout -> stop`) |
| `wasd_term.py` | **Основное управление.** Читает клавиши прямо из терминала (Wayland-совместимо), шлёт раз в 100 мс. Q — выход |
| `wasd_control.py` | Старый вариант на `pynput` — под Wayland не видит нажатий, не использовать |
| `rx_monitor.py` | Показывает команды, которые получил приёмник (с `receiver.ino`, приёмник по USB) |
| `receiver_test/receiver_test.ino` | Диагностика: приёмник печатает `got: X` на каждый пакет, моторы не трогает |
| `tune.py` | Качество связи в %: шлёт пакеты и считает принятые (нужен `receiver_test.ino`). Для подстройки катушки/положения |
| `rx_rate.py` | То же, но пассивно — считает пакеты, пока работает `wasd_term.py` |
| `rx_activity/rx_activity.ino` | Перепады на D11 в секунду: ~21 000 шум = модуль жив; 0 = нет питания / DATA не на D11 |
| `motor_test/motor_test.ino` | Крутит моторы по очереди без радио — проверка драйвера и питания |
| `neuro_drive.py` | `lesson_3/final_mvp.py` организаторов, переделанный под нашу машинку: BLE заменён на USB передатчика (шлёт команду раз в 100 мс). p2p ЭЭГ выше порога → `F`, ниже → `B` (`IDLE_DIRECTION`) |
| `headband_linux.py` | HeadBand под Linux через BrainBit NeuroSDK2 (см. «Нейроинтерфейс»); `neuro_drive.py --band` под Linux идёт через него |
| `headband_plot.py` | Живой график сырого (или `--filtered`) сигнала HeadBand под Linux |
| `setup_neurosdk_linux.sh` | Скачивает NeuroSDK2 в `neurosdk_linux/`, патчит под Ubuntu 22.04, собирает прокладку |
| `patch_neurosdk.py`, `neurosdk_compat.c` | Запуск сборки NeuroSDK2 для Ubuntu 24.04 на 22.04 (см. «Нейроинтерфейс») |
| `boards.sh` | Определяет, где приёмник и передатчик; `tune` — залить тест и запустить `tune.py`, `restore` — вернуть `receiver.ino` |

## Нейроинтерфейс (Neiry HeadBand)

Материалы организаторов — клон `BSc-Neuroscience-and-Neurointerfaces-autumn-2026/` (в `.gitignore`), `neuro_drive.py` берёт оттуда `CapsuleSDK`.
- **CapsuleSDK есть только под Windows (`CapsuleClient.dll`) и macOS arm64 (`libCapsuleClient.dylib`).**
- **Linux:** внутри CapsuleSDK — BrainBit NeuroSDK (`NTDevice::Headband::HeadbandBleProtocol`), а у BrainBit есть Linux-сборка.
  `headband_linux.py` читает HeadBand через неё (`SensorFamily.LEHeadband`, каналы O1/O2/T3/T4 в вольтах, как у Capsule).
  - HeadBand есть только в сборке **ubuntu24_04 v1.0.6.39** (в astra 1.0.6.33 сканер отвечает «Invalid sensor types»).
    Она собрана под 24.04, а здесь 22.04 → `patch_neurosdk.py` помечает требования GLIBC_2.36/2.38 weak и снимает версии
    с 5 символов, а `neurosdk_compat.c` даёт недостающее: `__isoc23_sscanf/strtol/strtoul`, `arc4random`,
    `g_once_init_enter/leave_pointer` (GLib 2.80), `__cxa_init_primary_exception` (libc++abi 18). Грузится с `RTLD_GLOBAL`
    до `.so` (`headband_linux.py`). Проверено: `.so` грузится с `RTLD_NOW`, раскладка `__cxa_exception` совпадает с libc++abi 14.
  - Установка: один раз `sudo apt install libc++1 libc++abi1`, затем `./setup_neurosdk_linux.sh`
    (скачивает .so и `pyneurosdk2`, патчит, собирает прокладку в `neurosdk_linux/`, папка в `.gitignore`).
  - Проверка: `python3 headband_linux.py` — скан; `python3 headband_linux.py 822496 [секунд] [--raw]` — p2p по каналам.
  - График: `python3 headband_plot.py 822496` — сырой сигнал 4 каналов в мкВ; `--filtered` — после фильтра.
  - Интерфейс final_mvp без машинки: `python3 neuro_drive.py --band 822496 --no-car` (команды только в консоль).
  - Режимы `--mode`: `p2p` (по умолчанию, как final_mvp — max размах за 0,5 с; по словам организаторов, ловит мышечный
    артефакт — сжатие челюсти) и `alpha` (их домашнее задание lesson_3: средняя по каналам ∫PSD 8–13 Гц за 2 с, Уэлч,
    порог 6e-12 В² из `lesson_2/eeg_progressbar_control.py`; закрыть глаза/расслабиться → альфа на O1/O2 растёт).
  - **Проверено на живом HeadBand 822496** (рекламируется как `Headband`, MAC CD:C0:08:61:1E:CD): подключение, 250 Гц,
    ~250 отсчётов/с, заряд. Сырые значения — с постоянной составляющей (размах 0,02–0,8 В), поэтому `Headband.start()`
    по умолчанию фильтрует 1–40 Гц + 50 Гц (как `get_processed_value` у Capsule); после фильтра ~60–250 мкВ.
    Порог final_mvp (40 мкВ) подбирать: `neuro_drive.py ... --threshold 1e-4`.
  - **SDK грузить раньше matplotlib** (`headband_linux.preload()`): если первым загружен `matplotlib.pyplot`,
    `scanner.sensors()` падает с segfault. `RTLD_DEEPBIND` не помогает.
- Этап 1 (показать организаторам): Windows/Mac — `python neuro_drive.py COM5` (генератор `DeviceType.Noise`);
  Linux — `python3 neuro_drive.py /dev/ttyUSB0 --sim` (синтетическая ЭЭГ: 2 с покой `B`, 2 с «напряжение» `F`).
- Этап 2 (получили HeadBand): `neuro_drive.py <порт> --band 822580` (или `--band` без номера — первый найденный), на любой ОС.

## Прошивка (Linux)

Плата — Iskra Uno → `arduino:avr:uno`. Системный `avr-gcc` 5.4 не собирает ядро (`DECIMAL_DIG`), поэтому указывать компилятор явно:

```bash
arduino --board arduino:avr:uno --port /dev/ttyUSB0 \
  --pref compiler.path=$HOME/.arduino15/packages/arduino/tools/avr-gcc/7.3.0-atmel3.6.1-arduino7/bin/ \
  --upload receiver/receiver.ino
```

- CH340 + Ubuntu: пакет `brltty` перехватывал порт — удалён.
- Порт держит запущенный Python-скрипт → прошивка падает. Сначала остановить скрипт (SIGINT, не SIGTERM: `wasd_term.py` должен вернуть терминал из cbreak).
- Номера `ttyUSB0/1` меняются при переподключении. Какая плата где — определить по прошивке:
  `avrdude -p atmega328p -c arduino -P /dev/ttyUSBx -b 115200 -U flash:r:dump.bin:r` и `strings dump.bin`:
  `rx ready` есть → приёмник, только `radio init failed` → передатчик.

## Запуск

```bash
python3 rx_monitor.py /dev/ttyUSB0   # приёмник
python3 wasd_term.py /dev/ttyUSB1    # передатчик; держать W/A/S/D (или Ц/Ф/Ы/В)
```

## Что выяснили про радио

- Связь — главное слабое место. Без антенн проходит то 100 %, то 0 % в зависимости от положения модулей.
- Модули ставить **вертикально** (выводами вниз), параллельно друг другу, 20–50 см, вдали от ноутбука и проводов моторов.
  Вертикальная ориентация не меняется при поворотах робота.
- Лучшее улучшение — антенна: прямой провод 17,3 см на вывод ANT каждого модуля, вертикально.
- Катушку приёмника можно подстраивать пластиковой отвёрткой, глядя на `tune.py`. Катушку передатчика не трогать.
- Передатчик допускает 3–12 В (больше напряжение — больше дальность), приёмник — строго 5 В.
- Первые модули давали 0–14 из 40 пакетов, после замены приёмника и передатчика — 38–40 из 40.
