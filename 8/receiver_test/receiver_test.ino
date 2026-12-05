// Диагностика: приёмник выводит принятые по радио символы в Serial (моторы не трогает).
#include <RH_ASK.h>
#include <SPI.h>
RH_ASK radio(2000, 11, 12, 10);
void setup() { Serial.begin(9600); if (!radio.init()) Serial.println("init failed"); else Serial.println("rx ready"); }
void loop() {
  uint8_t buf[4], len = sizeof(buf);
  if (radio.recv(buf, &len)) { Serial.print("got: "); Serial.write(buf, len); Serial.println(); }
}
