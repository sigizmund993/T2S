// Задание 9: набор текста на 4 кнопках с дополнением слов. Всё работает на Pico, без компьютера.
// Pico 2 + кнопки GP12, GP15..17 (на GND) + OLED SSD1306 128x64 на I2C0 (GP8 SDA, GP9 SCL, 0x3C).
//
// Кнопки на корпусе:  [GP16 ОК]  [GP17 ⌫]   — верхний ряд
//                     [GP12 ◀ ]  [GP15 ▶]   — нижний ряд
// Внизу экрана — лента вариантов. Цифры: ◀ за знаками (1 2 … 9 0); после цифры справа сразу 0–9. Под курсором (в рамке) самый вероятный символ.
//   GP12 ◀  влево: слова-дополнения, потом знаки . ? , !     (удержание — быстро листает)
//   GP15 ▶  вправо: буквы по убыванию вероятности            (удержание — быстро листает)
//   GP16 ОК ввести выбранное (букву, знак или всё слово + пробел)
//   GP17 ⌫  стереть символ; удержание — очистить экран и запустить таймер 36 с (новый вопрос)
// Логика ленты та же, что в t9.py (там же модель для подсчёта нажатий).
#include <U8g2lib.h>
#include <Wire.h>
#include "dict.h"

U8G2_SSD1306_128X64_NONAME_F_HW_I2C u8g2(U8G2_R0, U8X8_PIN_NONE);

enum { HY = 33, SP = 34, Q = 35, EX = 36, CM = 37, DT = 38, DG0 = 39 };  // DG0..DG0+9 — цифры 0..9
static const char* const LO[] = {"", "а", "б", "в", "г", "д", "е", "ж", "з", "и", "й", "к", "л", "м", "н", "о", "п",
  "р", "с", "т", "у", "ф", "х", "ц", "ч", "ш", "щ", "ъ", "ы", "ь", "э", "ю", "я", "-", " ", "?", "!", ",", ".",
  "0", "1", "2", "3", "4", "5", "6", "7", "8", "9"};
static const char* const UP[] = {"", "А", "Б", "В", "Г", "Д", "Е", "Ж", "З", "И", "Й", "К", "Л", "М", "Н", "О", "П",
  "Р", "С", "Т", "У", "Ф", "Х", "Ц", "Ч", "Ш", "Щ", "Ъ", "Ы", "Ь", "Э", "Ю", "Я", "-", " ", "?", "!", ",", ".",
  "0", "1", "2", "3", "4", "5", "6", "7", "8", "9"};

const uint8_t PIN[4] = {12, 15, 16, 17};  // ◀ ▶ ОК ⌫
enum { LEFT, RIGHT, OKB, DEL };
const unsigned long Q_TIME = 36000;

const int MAXT = 200, COLS = 21;
uint8_t txt[MAXT]; int len = 0;

struct Item { uint8_t code; int32_t word; };   // word >= 0: дописать слово DICT[word] целиком
Item ring[64]; int nring = 0, sel = 0, plen = 0;
unsigned long qStart = 0; bool qRun = false;
bool dirty = true;

inline int wlen(uint32_t i) { return DICT_OFF[i + 1] - DICT_OFF[i]; }
inline const uint8_t* wptr(uint32_t i) { return DICT_CHARS + DICT_OFF[i]; }
inline bool isPunct(uint8_t c) { return c == Q || c == EX || c == CM || c == DT; }
inline bool isDigit(uint8_t c) { return c >= DG0 && c < DG0 + 10; }

int cmpPrefix(uint32_t i, const uint8_t* p, int n) {  // <0 слово раньше, 0 начинается с p, >0 позже
  const uint8_t* w = wptr(i); int L = wlen(i);
  for (int k = 0; k < n; k++) {
    if (k >= L) return -1;
    if (w[k] != p[k]) return w[k] < p[k] ? -1 : 1;
  }
  return 0;
}

void range(const uint8_t* p, int n, uint32_t& lo, uint32_t& hi) {
  uint32_t a = 0, b = DICT_N;
  while (a < b) { uint32_t m = (a + b) / 2; if (cmpPrefix(m, p, n) < 0) a = m + 1; else b = m; }
  lo = a; b = DICT_N;
  while (a < b) { uint32_t m = (a + b) / 2; if (cmpPrefix(m, p, n) <= 0) a = m + 1; else b = m; }
  hi = a;
}

int wordStart() { int ws = len; while (ws > 0 && (txt[ws - 1] <= HY || isDigit(txt[ws - 1]))) ws--; return ws; }

void build() {
  int ws = wordStart(); plen = len - ws;
  const uint8_t* p = txt + ws;
  nring = 0; sel = 0; dirty = true;
  if (plen > 0 && isDigit(txt[len - 1])) {  // число: справа цифры, слева сразу пробел и знаки
    for (int d = 0; d < 10; d++) ring[nring++] = {(uint8_t)(DG0 + d), -1};
    for (int k = 0; k < 32; k++) ring[nring++] = {LETTER_ORDER[k], -1};
    const uint8_t T[6] = {HY, EX, Q, DT, CM, SP};
    for (int k = 0; k < 6; k++) ring[nring++] = {T[k], -1};
    return;
  }
  uint32_t score[39] = {0};
  int32_t top[K_WORDS]; uint32_t topc[K_WORDS]; int ntop = 0;
  if (plen == 0) {
    for (int b = 1; b <= 32; b++) score[b] = FIRST_SCORE[b];
  } else {
    uint32_t lo, hi; range(p, plen, lo, hi);
    for (uint32_t i = lo; i < hi; i++) {
      uint32_t c = DICT_CNT[i];
      if (wlen(i) == plen) { score[SP] += c; continue; }
      score[wptr(i)[plen]] += c;
      int k = ntop < K_WORDS ? ntop++ : K_WORDS;  // вставка в топ-K по частоте
      while (k > 0 && topc[k - 1] < c) { if (k < K_WORDS) { top[k] = top[k - 1]; topc[k] = topc[k - 1]; } k--; }
      if (k < K_WORDS) { top[k] = i; topc[k] = c; }
    }
  }
  bool used[DG0 + 10] = {false};
  nring = 0;
  for (;;) {  // справа: символы с ненулевой вероятностью, по убыванию
    int bi = -1;
    for (int b = 1; b <= SP; b++) if (!used[b] && score[b] > 0 && (bi < 0 || score[b] > score[bi])) bi = b;
    if (bi < 0) break;
    used[bi] = true; ring[nring++] = {(uint8_t)bi, -1};
  }
  for (int k = 0; k < 32; k++) { uint8_t b = LETTER_ORDER[k]; if (!used[b]) { used[b] = true; ring[nring++] = {b, -1}; } }
  Item left[24]; int nl = 0;  // слева (◀): ближайшие сначала
  const uint8_t PUN[4] = {DT, Q, CM, EX};
  if (plen > 0) {
    for (int k = 0; k < ntop; k++) left[nl++] = {0, top[k]};
    for (int k = 0; k < 4; k++) left[nl++] = {PUN[k], -1};
  } else {
    if (len > 0) for (int k = 0; k < 4; k++) left[nl++] = {PUN[k], -1};
    for (int k = 0; k < K_WORDS; k++) left[nl++] = {0, (int32_t)START_IDX[k]};
  }
  if (!used[HY]) left[nl++] = {HY, -1};
  if (!used[SP] && plen > 0) left[nl++] = {SP, -1};
  for (int d = 1; d <= 10; d++) left[nl++] = {(uint8_t)(DG0 + d % 10), -1};  // ◀ 1 2 … 9 0
  for (int k = nl - 1; k >= 0; k--) ring[nring++] = left[k];
  sel = 0; dirty = true;
}

void putc_(uint8_t c) {
  if (len >= MAXT - 2) return;
  if (isPunct(c) && len > 0 && txt[len - 1] == SP) { txt[len - 1] = c; txt[len++] = SP; }
  else txt[len++] = c;
}

void apply(const Item& it) {
  if (it.word >= 0) {
    const uint8_t* w = wptr(it.word);
    for (int k = plen; k < wlen(it.word); k++) putc_(w[k]);
    putc_(SP);
  } else putc_(it.code);
  build();
}

// ---------- экран ----------
uint8_t seq[MAXT + 40], sty[MAXT + 40];  // sty: 0 набрано, 1 выбранное (инверсия), 2 подсказка (подчёркнуто)

int preview(int n) {  // дописывает к seq[n..] то, что добавит ОК, + продолжение слова
  const Item& it = ring[sel];
  int ws = wordStart();
  if (it.word >= 0) {
    for (int k = plen; k < wlen(it.word); k++) { seq[n] = wptr(it.word)[k]; sty[n++] = 1; }
    return n;
  }
  seq[n] = it.code; sty[n++] = 1;
  if (it.code <= HY) {  // буква: показать самое вероятное слово с ней
    uint8_t p[MAXT]; int pl = plen;
    memcpy(p, txt + ws, pl); p[pl++] = it.code;
    uint32_t lo, hi, best = 0, bc = 0; range(p, pl, lo, hi);
    for (uint32_t i = lo; i < hi; i++) if (DICT_CNT[i] > bc && wlen(i) > pl) { bc = DICT_CNT[i]; best = i; }
    if (bc) for (int k = pl; k < wlen(best); k++) { seq[n] = wptr(best)[k]; sty[n++] = 2; }
  }
  return n;
}

const char* glyph(uint8_t c, bool cap) { return cap ? UP[c] : LO[c]; }

void drawText(unsigned long now) {
  memcpy(seq, txt, len); memset(sty, 0, len);
  int n = preview(len);
  static int16_t pr[MAXT + 40], pc[MAXT + 40];
  int row = 0, col = 0, last = 0;
  for (int i = 0; i < n; i++) {
    uint8_t c = seq[i];
    pr[i] = -1;
    if (c == SP) { if (col == 0 && row > 0) continue; }
    else if (i == 0 || seq[i - 1] == SP) {
      int wl = 0; while (i + wl < n && seq[i + wl] != SP) wl++;
      if (col > 0 && col + wl > COLS) { row++; col = 0; }
    }
    pr[i] = row; pc[i] = col; last = row;
    if (++col >= COLS) { row++; col = 0; }
  }
  int first = last > 2 ? last - 2 : 0;
  bool cap = true;
  for (int i = 0; i < n; i++) {
    uint8_t c = seq[i];
    bool up = cap && c <= 32;
    if (c <= 32 || c == CM || c == HY || isDigit(c)) cap = false;
    if (c == Q || c == EX || c == DT) cap = true;
    if (pr[i] < first) continue;
    int x = pc[i] * 6 + 1, y = 10 + (pr[i] - first) * 12;
    if (sty[i] == 1) { u8g2.drawBox(x - 1, y - 9, 6, 12); u8g2.setDrawColor(0); }
    u8g2.drawUTF8(x, y, c == SP && sty[i] ? "_" : glyph(c, up));
    u8g2.setDrawColor(1);
    if (sty[i] == 2) u8g2.drawHLine(x - 1, y + 2, 6);
  }
}

void drawStrip() {
  u8g2.drawHLine(0, 44, 128);
  const int Y = 58;
  auto label = [](const Item& it, char* buf) {
    if (it.word >= 0) {
      int k = 0; const uint8_t* w = wptr(it.word);
      for (int j = 0; j < wlen(it.word); j++) { strcpy(buf + k, LO[w[j]]); k += strlen(LO[w[j]]); }
    } else strcpy(buf, it.code == SP ? "_" : LO[it.code]);
  };
  char buf[64];
  label(ring[sel], buf);
  int w = u8g2.getUTF8Width(buf), x0 = 40 - w / 2;
  if (x0 < 1) x0 = 1;
  u8g2.drawBox(x0 - 2, Y - 10, w + 4, 14);
  u8g2.setDrawColor(0); u8g2.drawUTF8(x0, Y, buf); u8g2.setDrawColor(1);
  int x = x0 + w + 5;  // правее — следующие (▶)
  for (int k = 1; k < nring && x < 128; k++) {
    label(ring[(sel + k) % nring], buf);
    u8g2.drawUTF8(x, Y, buf); x += u8g2.getUTF8Width(buf) + 5;
  }
  x = x0 - 5;          // левее — предыдущие (◀)
  for (int k = 1; k < nring && x > 0; k++) {
    label(ring[(sel - k + nring) % nring], buf);
    int ww = u8g2.getUTF8Width(buf);
    x -= ww; u8g2.drawUTF8(x, Y, buf); x -= 5;
  }
}

void draw(unsigned long now) {
  u8g2.clearBuffer();
  drawText(now);
  if (qRun) {  // полоска оставшегося времени на ответ
    unsigned long el = now - qStart;
    int w = el >= Q_TIME ? 0 : 128 - (int)(128UL * el / Q_TIME);
    u8g2.drawFrame(0, 38, 128, 4); u8g2.drawBox(0, 38, w, 4);
  }
  drawStrip();
  u8g2.sendBuffer();
}

// ---------- кнопки ----------
bool down[4]; unsigned long t0[4], tl[4], tchg[4]; bool held[4];

void move(int d) { sel = (sel + d + nring) % nring; dirty = true; }

void setup() {
  Serial.begin(115200);
  for (int i = 0; i < 4; i++) pinMode(PIN[i], INPUT_PULLUP);
  Wire.setSDA(8); Wire.setSCL(9);
  u8g2.begin(); u8g2.enableUTF8Print();
  u8g2.setFont(u8g2_font_6x12_t_cyrillic);
  build();
}

void loop() {
  unsigned long now = millis();
  for (int i = 0; i < 4; i++) {
    bool d = digitalRead(PIN[i]) == LOW;
    if (d != down[i] && now - tchg[i] > 25) {
      tchg[i] = now; down[i] = d;
      Serial.printf("GP%d %s\n", PIN[i], d ? "нажата" : "отпущена");
      if (d) {
        t0[i] = tl[i] = now; held[i] = false;
        if (i == LEFT) move(-1);
        else if (i == RIGHT) move(1);
        else if (i == OKB) apply(ring[sel]);
      } else if (i == DEL && !held[i] && len > 0) { len--; build(); }
    }
    if (down[i] && (i == LEFT || i == RIGHT) && now - t0[i] > 400 && now - tl[i] > 130) {
      tl[i] = now; move(i == LEFT ? -1 : 1);
    }
    if (down[i] && i == DEL && !held[i] && now - t0[i] > 700) {
      held[i] = true; len = 0; qStart = now; qRun = true; build();
    }
  }
  static unsigned long lastDraw = 0;
  if (dirty || (qRun && now - lastDraw > 250)) { draw(now); dirty = false; lastDraw = now; }
}
