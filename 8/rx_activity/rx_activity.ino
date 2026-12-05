// Диагностика приёмника: считает перепады на D11 за секунду (без RadioHead).
// Шум на выходе приёмника без передачи — норма (много перепадов). Ноль перепадов — модуль не питается / DATA не на D11.
void setup() { Serial.begin(9600); pinMode(11, INPUT); }
void loop() {
  unsigned long t = millis(), n = 0; int last = digitalRead(11);
  while (millis() - t < 1000) { int v = digitalRead(11); if (v != last) { n++; last = v; } }
  Serial.print("edges/s: "); Serial.print(n); Serial.print(" level: "); Serial.println(last);
}
