// Arduino №1 (у компьютера): принимает символ по USB и отправляет его по радио.
// Библиотека: RadioHead (Менеджер библиотек -> "RadioHead")
// Передатчик: DATA -> D12, VCC -> 5V, GND -> GND
#include <RH_ASK.h>
#include <SPI.h>   // нужен RadioHead для компиляции

RH_ASK radio(2000, 11, 12, 10);  // скорость, rx-пин (не используется), tx-пин, ptt

void setup() {
  Serial.begin(9600);
  if (!radio.init()) Serial.println("radio init failed");
}

void loop() {
  if (Serial.available()) {
    char c = Serial.read();
    radio.send((uint8_t*)&c, 1);
    radio.waitPacketSent();
  }
}
