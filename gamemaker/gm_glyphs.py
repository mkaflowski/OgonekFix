"""Skladanie polskich glifow w pikselowych fontach (RGBA) - bez zewnetrznych fontow.

Kazdy glif powstaje z liter, ktore font JUZ ma: litera bazowa (A, C, E, L, N,
O, S, Z i male) + znak narysowany geometrycznie, w skali i kolorze kroju:

    ' (kreska)   Ć Ń Ó Ś Ź  ć ń ó ś ź   - ukosna kreska nad litera
    . (kropka)   Ż ż                    - kwadrat nad litera
    ogonek       Ą Ę ą ę                - hak pod prawa noga, w wierszu pod linia bazowa
    ukosnik      Ł ł                    - ukosna kreska przez laske litery

Obrazy to tablice uint8 HxWx4 (RGBA). Plansza ma juz powiekszony zapas
`top` wierszy u gory (na akcenty) i `bot` u dolu (na ogonek).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

BASES = {"Ą": "A", "Ć": "C", "Ę": "E", "Ł": "L", "Ń": "N", "Ó": "O", "Ś": "S", "Ź": "Z", "Ż": "Z",
         "ą": "a", "ć": "c", "ę": "e", "ł": "l", "ń": "n", "ó": "o", "ś": "s", "ź": "z", "ż": "z"}
KIND = {"Ą": "ogonek", "Ę": "ogonek", "ą": "ogonek", "ę": "ogonek",
        "Ć": "acute", "Ń": "acute", "Ó": "acute", "Ś": "acute", "Ź": "acute",
        "ć": "acute", "ń": "acute", "ó": "acute", "ś": "acute", "ź": "acute",
        "Ż": "dot", "ż": "dot", "Ł": "stroke", "ł": "stroke"}
CAPS = "ACEHLNSTZ"
LOWS = "aceosnz"


@dataclass
class Style:
    """Pomiary kroju (w pikselach oryginalnej planszy)."""
    W: int
    H: int
    bg: tuple | None          # kolor tla komorki (None = przezroczyste)
    cap_top: int
    cap_bot: int
    low_top: int | None
    stem: int                 # grubosc laski
    acc_h: int                # wysokosc akcentu
    ogonek_h: int
    outline: tuple | None = None   # kolor obrysu (kroj z obrysem), inaczej None
    fill_bot: int = 0         # dolny wiersz wypelnienia kapitalikow (bez wiersza cienia)
    top: int = 0              # dodane wiersze u gory
    bot: int = 0              # dodane wiersze u dolu


def _eq(c, color):
    return np.all(c == np.array(color, np.uint8), axis=-1)


def ink_mask(c: np.ndarray, bg):
    m = c[..., 3] > 0
    if bg is not None:
        m = m & ~_eq(c, bg)
    return m


def measure(canvas_of, has_lower: bool) -> Style:
    """canvas_of(ch) -> plansza litery (HxWx4)."""
    A = canvas_of("A")
    H, W = A.shape[:2]
    bg = tuple(int(v) for v in A[0, 0]) if A[0, 0, 3] == 255 else None
    tops, bots = [], []
    for ch in CAPS:
        r = np.where(ink_mask(canvas_of(ch), bg).any(axis=1))[0]
        if len(r):
            tops.append(r.min())
            bots.append(r.max())
    cap_top, cap_bot = int(min(tops)), int(max(bots))
    low_top = None
    if has_lower:
        lt = []
        for ch in LOWS:
            r = np.where(ink_mask(canvas_of(ch), bg).any(axis=1))[0]
            if len(r):
                lt.append(r.min())
        low_top = int(min(lt)) if lt else None
    hc = cap_bot - cap_top + 1
    # grubosc laski: pierwszy odcinek tuszu w srodkowym wierszu litery H
    mh = ink_mask(canvas_of("H"), bg)
    row = mh[(cap_top + cap_bot) // 2]
    xs = np.where(row)[0]
    stem = 1
    if len(xs):
        stem = 1
        while stem < len(xs) and xs[stem] == xs[0] + stem:
            stem += 1
    stem = max(1, min(stem, max(1, W // 3)))
    acc_h = int(max(2, min(6, round(hc ** 0.5))))
    ogonek_h = int(max(1, round(hc / 8.0))) if hc >= 6 else 1
    ogonek_h = max(ogonek_h, 2) if hc >= 6 else ogonek_h
    oc = None
    mo = ink_mask(canvas_of("O"), bg)
    if mo.any():
        _f, oc = _colors(canvas_of("O"), mo, bg)
    fill_bot = 0
    for ch in "AEC":
        cc = canvas_of(ch)
        mm = ink_mask(cc, bg)
        if mm.any():
            f, _o = _colors(cc, mm, bg)
            fill_bot = max(fill_bot, solid_bottom(cc, mm, f))
    return Style(W, H, bg, cap_top, cap_bot, low_top, stem, acc_h, ogonek_h, outline=oc, fill_bot=fill_bot)


def plan_geometry(st: Style, needs_lower: bool):
    """Ile wierszy dodac u gory/u dolu."""
    # akcent siedzi tuz nad litera: kapitaliki potrzebuja acc_h wierszy nad cap_top
    ring = 1 if st.outline else 0
    st.top = max(0, st.acc_h + ring - st.cap_top)
    spare_bot = st.H - 1 - st.fill_bot
    st.bot = max(0, st.ogonek_h + ring - spare_bot)


def solid_bottom(c: np.ndarray, m: np.ndarray, fill) -> int:
    """Dolny wiersz litery z pominieciem JEDNEGO wiersza cienia na dole (ciemniejszy od wypelnienia).

    Ogonek ma byc przyklejony do litery: w kroju z cieniem zaczyna sie na wierszu cienia,
    a nie pod nim (tam wisialby oderwany od litery i latwo go uciac).
    """
    ys = np.where(m.any(axis=1))[0]
    y1 = int(ys.max())
    row = [tuple(int(v) for v in c[y1, x]) for x in np.where(m[y1])[0]]
    lum = lambda p: 0.3 * p[0] + 0.59 * p[1] + 0.11 * p[2]
    if row and all(p != tuple(fill) for p in row) and max(lum(p) for p in row) < lum(fill) - 40             and y1 - 1 >= int(ys.min()):
        return y1 - 1
    return y1


def _colors(c: np.ndarray, m: np.ndarray, bg):
    """(kolor wypelnienia, kolor obrysu lub None).

    Wypelnienie = najczestszy kolor wnetrza litery (piksele, ktorych 4 sasiedzi tez sa tuszem);
    obrys = kolor, ktorym pokryty jest GORNY wiersz litery, gdy rozni sie od wypelnienia.
    Cien u dolu/z prawej nie jest obrysem (gorny wiersz zostaje w kolorze wypelnienia).
    """
    ys, xs = np.where(m)
    if len(ys) == 0:
        return (255, 255, 255, 255), None
    pad = np.pad(m, 1)
    interior = m & pad[:-2, 1:-1] & pad[2:, 1:-1] & pad[1:-1, :-2] & pad[1:-1, 2:]
    pts = list(zip(*np.where(interior))) or list(zip(ys, xs))
    cols = [tuple(int(v) for v in c[y, x]) for y, x in pts]
    fill = max(set(cols), key=cols.count)
    top = ys.min()
    row = [tuple(int(v) for v in c[top, x]) for x in xs[ys == top]]
    oc = max(set(row), key=row.count)
    if oc != fill and row.count(oc) * 2 > len(row):
        return fill, oc
    return fill, None


def _extend(base: np.ndarray, st: Style) -> np.ndarray:
    """Plansza powiekszona o st.top/st.bot wierszy (tlo komorki lub przezroczystosc)."""
    H, W = base.shape[:2]
    out = np.zeros((H + st.top + st.bot, W, 4), np.uint8)
    if st.bg is not None:
        out[:, :] = np.array(st.bg, np.uint8)
    out[st.top:st.top + H] = base
    return out


def extend_canvas(base: np.ndarray, st: Style) -> np.ndarray:
    return _extend(base, st)


def _put(c, x, y, color):
    if 0 <= y < c.shape[0] and 0 <= x < c.shape[1]:
        c[y, x] = color


def _acute(c, cx, y_bot, st: Style, color):
    a, t = st.acc_h, st.stem
    w = max(2, t) if a >= 3 else max(1, t)
    for i in range(a):                       # i=0 gora
        shift = (a - 1 - 2 * i) // 2 if a >= 3 else (1 - i)
        x0 = cx + shift - (w // 2) + (1 if w % 2 == 0 and a >= 3 else 0) - (0 if a >= 3 else 0)
        y = y_bot - (a - 1) + i
        for x in range(x0, x0 + w):
            _put(c, x, y, color)


def _dot(c, cx, y_bot, st: Style, color):
    t = st.stem
    wd = t + 1 if t >= 2 else 1
    hd = max(1, min(st.acc_h - 1, t))
    x0 = cx - wd // 2 + (0 if wd % 2 else 1)
    for y in range(y_bot - hd + 1, y_bot + 1):
        for x in range(x0, x0 + wd):
            _put(c, x, y, color)


def _ring(mask: np.ndarray) -> np.ndarray:
    p = np.pad(mask, 1)
    d = p[:-2, 1:-1] | p[2:, 1:-1] | p[1:-1, :-2] | p[1:-1, 2:]
    return d & ~mask


def compose(ch: str, base: np.ndarray, st: Style) -> np.ndarray:
    """Zwraca plansze znaku `ch` zlozona z `base` (juz powiekszonej o top/bot)."""
    c = base.copy()
    m = ink_mask(c, st.bg)
    ys, xs = np.where(m)
    if len(ys) == 0:
        return c
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())
    fill, outline = _colors(c, m, st.bg)
    kind = KIND[ch]
    cx = (x0 + x1) // 2
    # rysujemy na osobnej planszy, zeby obrys liczyc z samego znaku
    mark = np.zeros(c.shape, np.uint8)
    if kind == "acute":
        _acute(mark, cx, y0 - 1, st, (1, 1, 1, 255))
    elif kind == "dot":
        _dot(mark, cx, y0 - 1, st, (1, 1, 1, 255))
    elif kind == "ogonek":
        ow = max(2, int(round(1.5 * st.stem)))
        yb = solid_bottom(c, m, fill)
        xr = int(np.where(m[y1])[0].max())
        for dy in range(1, st.ogonek_h + 1):
            w = ow if dy == 1 else max(1, ow // 2)          # haczyk: szeroki wiersz, potem wezszy
            for x in range(xr - w + 1, xr + 1):
                _put(mark, x, yb + dy, (1, 1, 1, 255))
    elif kind == "stroke":
        # Ukosnik musi wystawac po OBU stronach laski. Gdy litera przylega do lewej krawedzi
        # (L, l w kroju 8x8), przesuwamy caly tusz o 1 px w prawo (kosztem ostatniej kolumny).
        if x0 == 0:
            empty = np.array(st.bg if st.bg is not None else (0, 0, 0, 0), np.uint8)
            moved = c.copy()
            moved[m] = empty
            for y, x in zip(*np.where(m)):
                if x + 1 < c.shape[1]:
                    moved[y, x + 1] = c[y, x]
            c = moved
            m = ink_mask(c, st.bg)
            ys, xs = np.where(m)
            x0, x1 = int(xs.min()), int(xs.max())
        ym = (y0 + y1) // 2
        row = np.where(m[ym])[0]
        sx0 = int(row.min())
        sx1 = sx0                                  # koniec pierwszego ciaglego odcinka tuszu = laska
        while sx1 + 1 in row:
            sx1 += 1
        # cienka ukosna kreska przez laske: od (lewo, nizej) do (prawo, wyzej), grubosc 1 px
        # (2 px dla grubych krojow), wystaje o 1 px po kazdej stronie laski
        cols = list(range(sx0 - 1, sx1 + 2))
        dy = 1 if st.stem <= 3 else st.stem // 2
        n = len(cols)
        for i, x in enumerate(cols):
            y = ym + dy - int(round(2 * dy * i / max(1, n - 1)))
            _put(mark, x, y, (1, 1, 1, 255))
            if st.stem >= 3:
                _put(mark, x, y + 1, (1, 1, 1, 255))
    mm = mark[..., 3] > 0
    if outline is not None and kind != "stroke":
        rg = _ring(mm) & ~m
        c[rg] = np.array(outline, np.uint8)
    c[mm] = np.array(fill, np.uint8)
    return c
