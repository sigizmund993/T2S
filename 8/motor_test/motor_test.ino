// Тест моторов без радио: Amperka Motor Shield (M1: dir 4 / speed 5, M2: dir 7 / speed 6)
void setup() {
  pinMode(4, OUTPUT); pinMode(5, OUTPUT); pinMode(6, OUTPUT); pinMode(7, OUTPUT);
}
void run(int d, int s, bool fwd) {
  digitalWrite(d, fwd); analogWrite(s, 200); delay(1500); analogWrite(s, 0); delay(500);
}
void loop() {
  run(4, 5, HIGH); run(4, 5, LOW);   // мотор 1 туда-обратно
  run(7, 6, HIGH); run(7, 6, LOW);   // мотор 2 туда-обратно
  delay(2000);
}
