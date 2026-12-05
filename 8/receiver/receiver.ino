// Arduino №2 (на роботе): принимает команды по радио и управляет моторами.
// Библиотека: RadioHead
// Приёмник: DATA -> D11, VCC -> 5V, GND -> GND (любой из двух средних выводов DATA)
// Драйвер "Амперка" (Troyka) + Troyka Shield: подправьте пины ниже под свою сборку.
#include <RH_ASK.h>
#include <SPI.h>

RH_ASK radio(2000, 11, 12, 10);

// Левый мотор: направление / скорость (ШИМ)
const uint8_t L_DIR = 4, L_PWM = 5;
// Правый мотор
const uint8_t R_DIR = 7, R_PWM = 6;

const uint8_t SPEED = 200;          // 0..255
const unsigned long TIMEOUT = 300;  // мс без команд -> стоп (безопасность)
unsigned long lastCmd = 0;

void motor(uint8_t dirPin, uint8_t pwmPin, int v) {   // v: -255..255
  digitalWrite(dirPin, v >= 0 ? HIGH : LOW);          // если едет наоборот — поменяйте HIGH/LOW
  analogWrite(pwmPin, abs(v));
}

void drive(int l, int r) { motor(L_DIR, L_PWM, l); motor(R_DIR, R_PWM, r); }

void setup() {
  pinMode(L_DIR, OUTPUT); pinMode(L_PWM, OUTPUT);
  pinMode(R_DIR, OUTPUT); pinMode(R_PWM, OUTPUT);
  pinMode(LED_BUILTIN, OUTPUT);   // D13: мигает на каждый принятый пакет
  drive(0, 0);
  Serial.begin(9600);
  Serial.println(radio.init() ? "rx ready" : "radio init failed");
}

bool stopped = true;  // для лога: печатать "timeout" один раз

void loop() {
  uint8_t buf[4], len = sizeof(buf);
  if (radio.recv(buf, &len) && len >= 1) {
    lastCmd = millis();
    stopped = false;
    digitalWrite(LED_BUILTIN, !digitalRead(LED_BUILTIN));  // индикатор приёма без USB
    Serial.write(buf[0]); Serial.println();          // лог принятой команды
    switch (buf[0]) {
      case 'F': drive( SPEED,  SPEED); break;          // W
      case 'B': drive(-SPEED, -SPEED); break;          // S
      case 'L': drive(-SPEED,  SPEED); break;          // A (разворот на месте)
      case 'R': drive( SPEED, -SPEED); break;          // D
      case 'Q': drive( SPEED/3, SPEED); break;         // W+A (дугой влево)
      case 'E': drive( SPEED, SPEED/3); break;         // W+D (дугой вправо)
      default:  drive(0, 0);                           // 'S' и всё прочее
    }
  }
  if (millis() - lastCmd > TIMEOUT) {
    drive(0, 0);
    if (!stopped) { Serial.println("timeout -> stop"); stopped = true; digitalWrite(LED_BUILTIN, LOW); }
  }
}
