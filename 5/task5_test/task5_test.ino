// Диагностика джойстика PS2/PS3 через ресивер. Моторы НЕ трогаем.
// Монитор порта: 9600 бод. Печатает стики и нажатые кнопки при любом изменении
// (и раз в секунду как "пульс", чтобы видеть, что скетч жив).
#include <PS2X_lib.h>

const uint8_t PS2_CS = 10, PS2_CLK = 13, PS2_DAT = 12, PS2_CMD = 11;

PS2X ps2x;
bool connected = false;
unsigned long lastTry = 0, lastPrint = 0;
String prev;

struct Btn { uint16_t id; const char* name; };
const Btn BTNS[] = {
  {PSB_PAD_UP, "UP"}, {PSB_PAD_DOWN, "DOWN"}, {PSB_PAD_LEFT, "LEFT"}, {PSB_PAD_RIGHT, "RIGHT"},
  {PSB_TRIANGLE, "TRIANGLE"}, {PSB_CIRCLE, "CIRCLE"}, {PSB_CROSS, "CROSS"}, {PSB_SQUARE, "SQUARE"},
  {PSB_L1, "L1"}, {PSB_L2, "L2"}, {PSB_R1, "R1"}, {PSB_R2, "R2"},
  {PSB_L3, "L3"}, {PSB_R3, "R3"}, {PSB_START, "START"}, {PSB_SELECT, "SELECT"},
};

bool tryConnect() {
  int e = ps2x.config_gamepad(PS2_CLK, PS2_CMD, PS2_CS, PS2_DAT, false, false);
  Serial.print(F("config_gamepad -> "));
  switch (e) {
    case 0: Serial.println(F("0: OK, контроллер найден")); break;
    case 1: Serial.println(F("1: контроллер НЕ найден (проверьте провода, питание, пару)")); break;
    case 2: Serial.println(F("2: контроллер найден, но не принимает команды")); break;
    case 3: Serial.println(F("3: не удалось войти в режим pressures")); break;
    default: Serial.println(e);
  }
  if (e == 0) {
    Serial.print(F("Тип контроллера: "));
    switch (ps2x.readType()) {
      case 0: Serial.println(F("неизвестный")); break;
      case 1: Serial.println(F("DualShock (аналоговый)")); break;
      case 2: Serial.println(F("GuitarHero")); break;
      case 3: Serial.println(F("беспроводной DualShock")); break;
    }
  }
  return e == 0;
}

void setup() {
  Serial.begin(9600);
  delay(300);
  Serial.println(F("=== Тест джойстика ==="));
  connected = tryConnect();
}

void loop() {
  unsigned long now = millis();
  if (!connected) {
    if (now - lastTry > 1000) { lastTry = now; connected = tryConnect(); }
    return;
  }

  ps2x.read_gamepad(false, 0);

  String s = "LX=" + String(ps2x.Analog(PSS_LX)) + " LY=" + String(ps2x.Analog(PSS_LY)) +
             " RX=" + String(ps2x.Analog(PSS_RX)) + " RY=" + String(ps2x.Analog(PSS_RY)) + " |";
  for (const Btn& b : BTNS) if (ps2x.Button(b.id)) { s += " "; s += b.name; }

  if (s != prev || now - lastPrint > 1000) {
    Serial.println(s);
    prev = s;
    lastPrint = now;
  }
  delay(20);
}
