#!/usr/bin/env python3
"""Словарь для прошивки + модель ввода на ПК.

  ./t9.py            — сделать pico_t9/dict.h из dict/ru_50k.txt
  ./t9.py sim        — посчитать нажатия для тестовых фраз (та же логика, что в прошивке)
  ./t9.py sim "фраза" ...

Тема попытки (пицца) — dict/topic.txt.
Источник частот: hermitdave/FrequencyWords, OpenSubtitles 2018, ru_50k (CC-BY-SA-4.0).
"""
import os, re, sys

D = os.path.dirname(os.path.abspath(__file__))
N_WORDS = 30000
LETTERS = "абвгдежзийклмнопрстуфхцчшщъыьэюя"     # коды 1..32 (ё -> е)
HY, SP, Q, EX, CM, DT = 33, 34, 35, 36, 37, 38    # - пробел ? ! , .
D0 = 39                                           # цифры 0..9 -> коды 39..48
DIGITS = list(range(D0, D0 + 10))
SYM = {HY: "-", SP: " ", Q: "?", EX: "!", CM: ",", DT: ".", **{D0 + i: str(i) for i in range(10)}}
DIG_LEFT = DIGITS[1:] + DIGITS[:1]                # ◀ после знаков: 1 2 … 9 0
SPEC_ORDER = [SP, CM, Q, DT, EX, HY]
K_WORDS = 4
BOOST, TOPIC_MIN = 3, 1500    # слова темы (dict/topic.txt)
SINGLE_OK = set("авиксуяо")


def enc(w):
    return bytes(LETTERS.index(ch) + 1 if ch != "-" else HY for ch in w)


def topic():
    out = []
    for ln in open(os.path.join(D, "dict", "topic.txt"), encoding="utf-8"):
        if ln.lstrip().startswith("#"): continue
        for w in ln.lower().replace("ё", "е").split():
            if re.fullmatch(r"[а-я]+(-[а-я]+)?", w) and w not in out: out.append(w)
    return out


def load():
    cnt = {}
    for ln in open(os.path.join(D, "dict", "ru_50k.txt"), encoding="utf-8"):
        w, c = ln.split()
        w = w.lower().replace("ё", "е")
        if not re.fullmatch(r"[а-я]+(-[а-я]+)?", w): continue
        if len(w) == 1 and w not in SINGLE_OK: continue
        cnt[w] = cnt.get(w, 0) + int(c)
    for w in topic():  # слова темы: чуть выше частота, недостающие добавляются
        cnt[w] = max(cnt.get(w, 0) * BOOST, TOPIC_MIN)
    top = sorted(cnt.items(), key=lambda x: -x[1])[:N_WORDS]
    words = sorted((enc(w), c) for w, c in top)
    return words


class Model:
    """Та же логика, что в pico_t9.ino: лента символов и дополнение слова."""
    def __init__(self, words):
        self.w = words
        self.keys = [w for w, _ in words]
        self.first = [0] * 39
        self.glob = [0] * 39
        for w, c in words:
            self.first[w[0]] += c
            for b in w: self.glob[b] += c
        self.letter_order = sorted(range(1, 33), key=lambda b: -self.glob[b])
        self.start_words = [w for w, c in sorted(words, key=lambda x: -x[1])[:K_WORDS]]

    def range(self, p):
        import bisect
        lo = bisect.bisect_left(self.keys, p)
        hi = bisect.bisect_left(self.keys, p + b"\xff")
        return lo, hi

    def state(self, txt):
        """-> кольцо вариантов для набранного текста (список кодов).
        Элемент: int — символ, bytes — окончание слова (ОК допишет его и пробел).
        Индекс 0 — курсор после ОК. Вправо (▶) — буквы по вероятности, влево (◀) — слова, потом знаки."""
        ws = len(txt)
        while ws > 0 and (txt[ws - 1] <= HY or txt[ws - 1] in DIGITS): ws -= 1
        p = bytes(txt[ws:])
        if p and p[-1] in DIGITS:  # число: справа цифры, слева сразу пробел и знаки
            return DIGITS + list(self.letter_order) + [HY, EX, Q, DT, CM, SP]
        score = [0] * 39
        lo, hi = self.range(p) if p else (0, 0)
        if not p:
            for b in range(1, 33): score[b] = self.first[b]
        else:
            for w, c in self.w[lo:hi]:
                if len(w) == len(p): score[SP] += c
                else: score[w[len(p)]] += c
        words = []
        if p:
            cand = sorted(((c, w) for w, c in self.w[lo:hi] if len(w) > len(p)), reverse=True)[:K_WORDS]
            words = [w[len(p):] for c, w in cand]
        else:
            words = list(self.start_words)
        right = sorted((b for b in range(1, 35) if score[b] > 0), key=lambda b: -score[b])
        right += [b for b in self.letter_order if b not in right]
        punct = [b for b in (DT, Q, CM, EX) if p or txt]
        left = (words + punct) if p else (punct + words)
        left += [b for b in (HY, SP) if b not in right and (p or b == HY)]
        left += DIG_LEFT
        return right + left[::-1]


def put(txt, c):
    if c in (Q, EX, CM, DT) and txt and txt[-1] == SP: txt[-1] = c; txt.append(SP)
    else: txt.append(c)


def target(s):
    """Как текст выглядит после набора: знак сразу после слова, дальше пробел; в конце пробел."""
    s = re.sub(r"\s*([?!,.])\s*", r"\1 ", s.lower().replace("ё", "е")).strip() + " "
    s = re.sub(r" +", " ", s)
    inv = {v: k for k, v in SYM.items()}
    return [LETTERS.index(ch) + 1 if ch in LETTERS else inv[ch] for ch in s]  # цифры — через SYM


PUNCT = (Q, EX, CM, DT)


def sim(m, phrase, verbose=False):
    """Кратчайший путь по нажатиям (стрелки по кольцу + ОК) от пустого экрана до фразы."""
    import heapq
    tg = target(phrase)
    def ok(t):  # префикс цели (пробел в конце может «съесть» следующий знак)
        return t == tg[:len(t)] or (t and t[-1] == SP and t[:-1] == tg[:len(t) - 1] and tg[len(t) - 1] in PUNCT)
    start = ()
    dist, prev = {start: 0}, {}
    pq = [(0, start)]
    while pq:
        d, t = heapq.heappop(pq)
        if list(t) == tg: break
        if d > dist[t]: continue
        ring = m.state(list(t))
        n = len(ring)
        for i, it in enumerate(ring):
            nt = list(t)
            if isinstance(it, bytes): nt += list(it) + [SP]
            else: put(nt, it)
            if len(nt) > len(tg) or not ok(nt): continue
            nd = d + min(i, n - i) + 1
            k = tuple(nt)
            if nd < dist.get(k, 1e9):
                dist[k] = nd; prev[k] = (t, min(i, n - i), "▶" if i <= n - i else "◀"); heapq.heappush(pq, (nd, k))
    end = tuple(tg)
    if verbose:
        path, k = [], end
        while k in prev: t, mv, dr = prev[k]; path.append((mv, dr, k)); k = t
        for mv, dr, k in reversed(path): print("  %s×%-2d ОК -> %s" % (dr, mv, decode(k)))
    return dist[end]


def decode(t):
    return "".join(LETTERS[b - 1] if b <= 32 else SYM[b] for b in t)


def gen(words, m):
    chars, off = [], [0]
    for w, _ in words:
        chars += list(w); off.append(len(chars))
    o = ["// Сгенерировано t9.py из dict/ru_50k.txt (OpenSubtitles, CC-BY-SA-4.0). Не править руками.",
         "#pragma once", "#include <stdint.h>",
         "static const uint32_t DICT_N = %d;" % len(words),
         "static const uint8_t LETTER_ORDER[32] = {%s};" % ",".join(map(str, m.letter_order)),
         "static const uint32_t FIRST_SCORE[33] = {%s};" % ",".join(map(str, m.first[:33])),
         "static const int K_WORDS = %d;" % K_WORDS,
         "static const uint32_t START_IDX[%d] = {%s};" % (K_WORDS, ",".join(
             str(m.keys.index(w)) for w in m.start_words)),
         "static const uint32_t DICT_CNT[] = {"]
    cs = [str(c) for _, c in words]
    o += [",".join(cs[i:i + 16]) + "," for i in range(0, len(cs), 16)]
    o += ["};", "static const uint32_t DICT_OFF[] = {"]
    os_ = [str(x) for x in off]
    o += [",".join(os_[i:i + 16]) + "," for i in range(0, len(os_), 16)]
    o += ["};", "static const uint8_t DICT_CHARS[] = {"]
    ch = [str(x) for x in chars]
    o += [",".join(ch[i:i + 32]) + "," for i in range(0, len(ch), 32)]
    o += ["};", ""]
    open(os.path.join(D, "pico_t9", "dict.h"), "w", encoding="utf-8").write("\n".join(o))
    print("слов: %d, букв: %d" % (len(words), len(chars)))


TEST = ["Кто там?", "Что вам нужно?", "Подождите, пожалуйста.", "Оставьте у двери.",
        "Я сейчас не могу открыть.", "Спасибо, до свидания!", "Мама скоро придет.",
        "Сколько это стоит?", "Хорошо, я понял.", "Приходите в 15 часов.",
        "Это пицца пепперони?", "Я заказывал маргариту.", "Оплачу картой.", "Оставьте у двери, пожалуйста.",
        "Третий подъезд, домофон не работает."]

if __name__ == "__main__":
    words = load(); m = Model(words)
    if sys.argv[1:2] == ["sim"]:
        ph = sys.argv[2:] or TEST
        tot = 0
        for p in ph:
            n = sim(m, p, verbose=len(ph) == 1); tot += n
            print("%3d нажатий ≈ %4.1f с  %s" % (n, n * 0.4, p))
    else:
        gen(words, m)
