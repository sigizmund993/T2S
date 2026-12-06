import argparse
import fcntl
import glob
import json
import os
import re
import select
import termios
import threading
import time
import tty
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


PARAMETERS = {
    "kp": (0, 300, 2),
    "kd": (0, 3, 2),
    "threshold": (Decimal("0.05"), Decimal("0.95"), 2),
    "center": (0, 180, 0),
    "limit": (1, 70, 0),
    "dir": (-1, 1, 0),
    "auto": (0, 2, 0),
}
USB_PORTS = (
    "/dev/cu.usbmodem*", "/dev/cu.usbserial*", "/dev/cu.wchusbserial*",
    "/dev/cu.usbSerial*", "/dev/cu.SLAB_USBtoUART*", "/dev/cu.CH34*",
    "/dev/ttyACM*", "/dev/ttyUSB*",
)


class PanelError(Exception):
    pass


def parse_value(name, value):
    if name not in PARAMETERS or not isinstance(value, str):
        raise PanelError("Выберите параметр и укажите число.")
    minimum, maximum, decimals = PARAMETERS[name]
    if not re.fullmatch(r"-?\d{1,3}(?:\.\d{1,2})?", value) or (
        not decimals and "." in value
    ):
        raise PanelError("Введите число с допустимой точностью.")
    number = Decimal(value)
    if not minimum <= number <= maximum or (name == "dir" and number == 0):
        raise PanelError("Значение вне допустимого диапазона.")
    return number


def fields(line):
    return dict(word.split("=", 1) for word in line.split()[1:] if "=" in word)


class Robot:
    def __init__(self, device):
        self.device = device
        self.fd = None
        self.port = None
        self.lock = threading.Lock()

    def connect(self):
        if self.fd is not None:
            return self.status()
        ports = [self.device] if self.device else sorted({
            port for pattern in USB_PORTS for port in glob.glob(pattern)
        })
        if not ports:
            raise PanelError("Arduino не найдена. Подключите её по USB.")
        if len(ports) > 1:
            raise PanelError("Найдено несколько USB-портов. Укажите порт при запуске через --device.")
        self.port = ports[0]
        self.fd = os.open(self.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        fcntl.ioctl(self.fd, termios.TIOCEXCL)
        tty.setraw(self.fd)
        options = termios.tcgetattr(self.fd)
        options[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        options[4:6] = [termios.B115200, termios.B115200]
        termios.tcsetattr(self.fd, termios.TCSANOW, options)
        # An Uno can reset when its USB serial port opens.
        time.sleep(2.2)
        return self.status()

    def disconnect(self):
        if self.fd is not None:
            try:
                # Release exclusivity before closing even if another program held
                # the device open at the moment we connected.
                fcntl.ioctl(self.fd, termios.TIOCNXCL)
            except OSError:
                pass
            os.close(self.fd)
            self.fd = None
        self.port = None
        return {"connected": False}

    def reply(self, command, expected):
        if self.fd is None:
            raise PanelError("Сначала подключите Arduino.")
        termios.tcflush(self.fd, termios.TCIFLUSH)
        request = (command + "\n").encode("ascii")
        if os.write(self.fd, request) != len(request):
            raise OSError("Incomplete serial write")
        deadline = time.monotonic() + 2.0
        pending = b""
        answers = []
        for prefix in expected:
            while True:
                if b"\n" not in pending:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not select.select([self.fd], [], [], remaining)[0]:
                        raise TimeoutError
                    chunk = os.read(self.fd, 4096)
                    if not chunk:
                        raise OSError("USB disconnected")
                    pending += chunk
                    continue
                raw, pending = pending.split(b"\n", 1)
                line = raw.decode("ascii", errors="replace").strip()
                if line.startswith("ERR:"):
                    error = line.removeprefix("ERR:").strip()
                    if error == "stop first":
                        error = "Сначала нажмите «Остановить»."
                    elif error == "calibrate before saving auto 1":
                        error = "Для автозапуска по линии сначала откалибруйте датчики."
                    elif error == "invalid command or value; use stop and help":
                        error = "Проверьте значение. Для центра и ограничителя учитывается их сумма и разность."
                    raise PanelError(error)
                if line.startswith(prefix):
                    answers.append(line)
                    break
        return answers

    def status(self):
        if self.fd is None:
            return {"connected": False}
        config, telemetry = self.reply("status", ("CFG ", "T mode="))
        values = fields(config)
        mode = fields(telemetry).get("mode")
        if not PARAMETERS.keys() <= values.keys() or mode not in {"IDLE", "FOLLOW", "BENCH", "MANUAL"}:
            raise OSError("Unexpected firmware response")
        return {
            "connected": True,
            "port": self.port,
            "mode": mode,
            "values": {name: values[name] for name in PARAMETERS},
        }

    def perform(self, action, data):
        with self.lock:
            try:
                if action == "connect":
                    return self.connect()
                if action == "disconnect":
                    return self.disconnect()
                if action == "status":
                    return self.status()
                if action == "set":
                    name = data.get("name")
                    if not isinstance(name, str):
                        raise PanelError("Выберите параметр.")
                    value = parse_value(name, data.get("value"))
                    config, = self.reply(f"{name} {value:f}", ("CFG ",))
                    confirmed = fields(config).get(name)
                    if (
                        confirmed is None
                        or not re.fullmatch(r"-?\d+(?:\.\d+)?", confirmed)
                        or Decimal(confirmed) != value
                    ):
                        raise PanelError("Ответ Arduino не подтвердил значение. Проверьте текущее значение.")
                    return {"value": confirmed}
                if action == "stop":
                    self.reply("stop", ("OK stop",))
                    return {}
                if action == "save":
                    self.reply("save", ("OK saved",))
                    return {}
                raise PanelError("Неизвестная команда.")
            except TimeoutError:
                self.disconnect()
                raise PanelError("Arduino не подтвердила команду. Подключитесь снова и проверьте параметры.") from None
            except OSError as error:
                self.disconnect()
                raise PanelError(
                    "Нет связи с Arduino. Проверьте USB и закройте монитор порта Arduino IDE."
                ) from error


class Handler(BaseHTTPRequestHandler):
    def send_content(self, status, content_type, content):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, status, data):
        self.send_content(status, "application/json; charset=utf-8", json.dumps(data).encode())

    def local_request(self):
        port = self.server.server_port
        if self.headers.get("Host") in {f"127.0.0.1:{port}", f"localhost:{port}"}:
            return True
        self.send_json(403, {"error": "Панель доступна с этого компьютера."})
        return False

    def do_GET(self):
        if not self.local_request():
            return
        if self.path == "/":
            content = Path(__file__).with_name("index.html").read_bytes()
            self.send_content(200, "text/html; charset=utf-8", content)
        elif self.path == "/api/status":
            self.run_action("status", {})
        else:
            self.send_error(404)

    def do_POST(self):
        if not self.local_request():
            return
        actions = {"/api/connect", "/api/disconnect", "/api/set", "/api/stop", "/api/save"}
        if self.path not in actions:
            self.send_error(404)
            return
        if self.headers.get_content_type() != "application/json":
            self.send_error(415)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 2048:
                raise ValueError
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError
        except ValueError:
            self.send_json(400, {"error": "Некорректный запрос."})
            return
        self.run_action(self.path.removeprefix("/api/"), data)

    def run_action(self, action, data):
        try:
            self.send_json(200, self.server.robot.perform(action, data))
        except PanelError as error:
            self.send_json(409, {"error": str(error), "connected": self.server.robot.fd is not None})

    def log_message(self, format, *args):
        pass


def main():
    parser = argparse.ArgumentParser(description="Локальная USB-панель настройки робота.")
    parser.add_argument("--port", type=int, default=8765, help="Порт веб-панели")
    parser.add_argument("--device", help="Путь к USB-порту Arduino")
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.robot = Robot(args.device)
        print(f"http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            with server.robot.lock:
                server.robot.disconnect()


if __name__ == "__main__":
    main()
