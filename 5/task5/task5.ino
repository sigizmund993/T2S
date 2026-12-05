// Задание 5 «Наряжаем ёлку»: Arduino UNO + приёмник джойстика PS2/PS3 + внешний драйвер основания + шилд подъёмника.
// Библиотека: PS2X_lib (https://github.com/madsci1016/Arduino-PS2X, папка PS2X_lib -> ~/Arduino/libraries)
//
// Управление:
//   левый стик: вверх/вниз - вперёд/назад, вправо/влево - поворот (скорость пропорциональна отклонению)
//   правый стик вверх/вниз: подъёмник вверх/вниз (мощность пропорциональна отклонению)
//
// ВАЖНО: на джойстике должен гореть красный светодиод (аналоговый режим, кнопка ANALOG/MODE).
//
// Основание: пины A0..A3 на Uno не умеют аппаратный ШИМ, поэтому ШИМ сделан программно
// в прерывании Timer2 (32 уровня, ~500 Гц). Драйвер: IN1/IN2 - левый борт, IN3/IN4 - правый.
// ENA/ENB драйвера (если есть) должны быть включены постоянно (перемычки).
#include <PS2X_lib.h>

// --- приёмник джойстика ---
const uint8_t PS2_CS = 10, PS2_CLK = 13, PS2_DAT = 12, PS2_CMD = 11;

// --- основание: A0..A3 = PORTC0..3 (IN1..IN4 = 14..17) ---
// Направление: стик вверх -> "вперёд". Если борт едет не туда, поменяйте знак -1 <-> +1.
const int8_t L_SIGN = -1;           // левый борт (колёса поменяны на противоположные)
const int8_t R_SIGN = -1;           // правый борт

// --- подъёмник на шилде: направление / мощность ---
const uint8_t LIFT_DIR = 4, LIFT_PWM = 5;
const uint8_t LIFT_POWER = 255;     // 0..255
const bool LIFT_UP_LEVEL = HIGH;    // уровень DIR для движения вверх

const uint8_t DEADZONE = 15;        // мёртвая зона стика вокруг центра (из 127)
const uint8_t MIN_DUTY = 60;        // минимальная мощность, чтобы колёса стронулись (0..255)
const unsigned long TIMEOUT = 300;  // мс без успешного чтения джойстика -> стоп

PS2X ps2x;
bool connected = false;
unsigned long lastOk = 0, lastTry = 0;

// ---------- программный ШИМ основания ----------
volatile int16_t duty[2] = {0, 0};  // [0]=левый, [1]=правый, -255..255 (знак = направление)

ISR(TIMER2_COMPA_vect) {            // 16 кГц, 32 шага ШИМ -> 500 Гц
  static uint8_t phase = 0;
  phase = (phase + 1) & 31;
  uint8_t out = 0;
  for (uint8_t s = 0; s < 2; s++) {
    int16_t d = duty[s];
    uint8_t mag = (d < 0 ? -d : d) >> 3;          // 0..31
    if (mag > phase) out |= (d > 0 ? 1 : 2) << (s * 2);   // бит A: вперёд, бит B: назад
  }
  PORTC = (PORTC & 0xF0) | out;                    // A0..A3, остальные биты порта C не трогаем
}

void pwmInit() {
  DDRC |= 0x0F;                     // A0..A3 -> выходы
  PORTC &= 0xF0;
  TCCR2A = _BV(WGM21);              // CTC
  TCCR2B = _BV(CS21);               // делитель 8 -> 2 МГц
  OCR2A = 124;                      // 2 МГц / 125 = 16 кГц
  TIMSK2 = _BV(OCIE2A);
}

void setSides(int16_t l, int16_t r) {
  noInterrupts(); duty[0] = l; duty[1] = r; interrupts();
}

// raw: 0..255, центр ~128. Возвращает -255..255; значения raw < центра -> положительные.
// Мёртвая зона вырезана, дальше линейно до максимума.
int16_t axis(uint8_t raw) {
  int16_t d = 127 - (int16_t)raw;
  int16_t a = abs(d);
  if (a <= DEADZONE) return 0;
  if (a > 127) a = 127;
  int16_t v = (int32_t)(a - DEADZONE) * 255 / (127 - DEADZONE);
  return d > 0 ? v : -v;
}

// Добавляет минимальную мощность, чтобы колёса трогались; 0 остаётся 0.
int16_t withMin(int16_t v) {
  if (v == 0) return 0;
  int16_t m = MIN_DUTY + (int32_t)abs(v) * (255 - MIN_DUTY) / 255;
  return v > 0 ? m : -m;
}

void lift(int16_t n) {            // -255..255: знак = направление (+ вверх), модуль = мощность
  if (n == 0) { analogWrite(LIFT_PWM, 0); return; }
  digitalWrite(LIFT_DIR, n > 0 ? LIFT_UP_LEVEL : !LIFT_UP_LEVEL);
  analogWrite(LIFT_PWM, (uint32_t)abs(n) * LIFT_POWER / 255);
}

void stopAll() { setSides(0, 0); lift(0); }

void setup() {
  pinMode(LIFT_DIR, OUTPUT); pinMode(LIFT_PWM, OUTPUT);
  pwmInit();
  stopAll();
  connected = (ps2x.config_gamepad(PS2_CLK, PS2_CMD, PS2_CS, PS2_DAT, false, false) == 0);
  lastOk = millis();
}

void loop() {
  unsigned long now = millis();

  if (!connected) {                 // джойстик не найден / потерян — пробуем раз в 500 мс
    stopAll();
    if (now - lastTry > 500) {
      lastTry = now;
      connected = (ps2x.config_gamepad(PS2_CLK, PS2_CMD, PS2_CS, PS2_DAT, false, false) == 0);
      lastOk = now;
    }
    return;
  }

  ps2x.read_gamepad(false, 0);
  // Отключённый приёмник даёт мусор (все биты = 1) -> считаем потерей связи.
  bool lost = (ps2x.Analog(PSS_LY) == 255 && ps2x.Analog(PSS_RY) == 255 && ps2x.Analog(PSS_LX) == 255);
  if (lost) {
    if (now - lastOk > TIMEOUT) { stopAll(); connected = false; }
    return;
  }
  lastOk = now;

  // Один левый стик: вверх/вниз - вперёд/назад, вправо/влево - поворот.
  int16_t fwd  = axis(ps2x.Analog(PSS_LY));          // вверх > 0
  int16_t turn = axis(255 - ps2x.Analog(PSS_LX));    // вправо > 0
  int16_t l = constrain(fwd + turn, -255, 255);      // вправо: левый борт быстрее, правый медленнее
  int16_t r = constrain(fwd - turn, -255, 255);
  setSides(L_SIGN * withMin(l), R_SIGN * withMin(r));

  // Правый стик по вертикали: вверх - подъёмник вверх, вниз - вниз (мощность пропорциональна отклонению).
  lift(axis(ps2x.Analog(PSS_RY)));

  delay(10);
}
