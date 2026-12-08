"""Tekstury zewnetrzne GameMakera `*.yytex` (naglowek `2zoq` = BZ2 + QOI-GM).

Uklad pliku (zweryfikowany na UFO 50):

    0   "2zoq"                      (magic)
    4   u16 szerokosc, u16 wysokosc
    8   u32 rozmiar strumienia "fioq" po rozpakowaniu BZ2
    12  strumien BZ2 ("BZh9...") -> "fioq" (wlasny wariant QOI GameMakera)

"fioq" (to NIE jest standardowy QOI):

    0   "fioq", u16 szerokosc, u16 wysokosc, u32 dlugosc strumienia operacji
    12  operacje (kolejnosc kanalow w strumieniu: r, g, b, a)
        poczatkowy piksel (0,0,0,255); tablica 64 wpisow, hash = (r^g^b^a)&63
        00xxxxxx  INDEX
        010xxxxx  RUN_8    - (xxxxx)+1 pikseli identycznych z poprzednim
        011xxxxx  RUN_16   - 2. bajt, ((xxxxx<<8)|b2)+33 pikseli
        10xxxxxx  DIFF_8   - dr,dg,db po 2 bity (-2..1), alfa bez zmian
        110xxxxx  DIFF_16  - 2 bajty: dr 5 bitow, dg 4, db 4
        1110xxxx  DIFF_24  - 3 bajty: dr,dg,db,da po 5 bitow
        1111rgba  COLOR    - flagi, po nich LITERALNE (nie delta) kanaly r,g,b,a
    Opis formatu wg UndertaleModTool (QoiConverter.cs, port z DogScepter).
    Kod ponizej jest napisany od zera i sprawdzony na plikach gry.
"""

from __future__ import annotations

import bz2
import struct

import numpy as np

MAGIC = b"2zoq"
INNER_MAGIC = b"fioq"


def _s(v: int, bits: int) -> int:
    """Rozszerzenie znaku."""
    return v - (1 << bits) if v >= (1 << (bits - 1)) else v


def fioq_decode(buf: bytes):
    """-> (szerokosc, wysokosc, tablica uint8 HxWx4 RGBA)."""
    if buf[:4] != INNER_MAGIC:
        raise ValueError("To nie jest 'fioq' (brak magic).")
    w, h, length = struct.unpack_from("<HHI", buf, 4)
    data = memoryview(buf)[12:12 + length]
    total = w * h
    out = np.zeros((total, 4), dtype=np.uint8)
    index = [(0, 0, 0, 0)] * 64
    r = g = b = 0
    a = 255
    pos, n, ln = 0, 0, len(data)
    while n < total:
        if pos >= ln:                       # strumien sie skonczyl: powtarzaj ostatni piksel
            out[n:] = (r, g, b, a)
            break
        b1 = data[pos]
        pos += 1
        run = 0
        top = b1 & 0xC0
        if top == 0x00:                      # INDEX
            r, g, b, a = index[b1]
        elif (b1 & 0xE0) == 0x40:            # RUN_8
            run = b1 & 0x1F
        elif (b1 & 0xE0) == 0x60:            # RUN_16
            run = (((b1 & 0x1F) << 8) | data[pos]) + 32
            pos += 1
        elif top == 0x80:                    # DIFF_8
            r = (r + _s((b1 >> 4) & 3, 2)) & 255
            g = (g + _s((b1 >> 2) & 3, 2)) & 255
            b = (b + _s(b1 & 3, 2)) & 255
        elif (b1 & 0xE0) == 0xC0:            # DIFF_16
            m = (b1 << 8) | data[pos]
            pos += 1
            r = (r + _s((m >> 8) & 31, 5)) & 255
            g = (g + _s((m >> 4) & 15, 4)) & 255
            b = (b + _s(m & 15, 4)) & 255
        elif (b1 & 0xF0) == 0xE0:            # DIFF_24
            m = (b1 << 16) | (data[pos] << 8) | data[pos + 1]
            pos += 2
            r = (r + _s((m >> 15) & 31, 5)) & 255
            g = (g + _s((m >> 10) & 31, 5)) & 255
            b = (b + _s((m >> 5) & 31, 5)) & 255
            a = (a + _s(m & 31, 5)) & 255
        else:                                # COLOR (0xF0..0xFF)
            if b1 & 8:
                r = data[pos]; pos += 1
            if b1 & 4:
                g = data[pos]; pos += 1
            if b1 & 2:
                b = data[pos]; pos += 1
            if b1 & 1:
                a = data[pos]; pos += 1
        index[(r ^ g ^ b ^ a) & 63] = (r, g, b, a)
        cnt = min(run + 1, total - n)
        if cnt == 1:
            out[n] = (r, g, b, a)
        else:
            out[n:n + cnt] = (r, g, b, a)
        n += cnt
    return w, h, out.reshape(h, w, 4)


def fioq_encode(img: np.ndarray) -> bytes:
    """img: HxWx4 uint8 (RGBA) -> strumien 'fioq'."""
    h, w, _ = img.shape
    rows = img.reshape(-1, 4).tolist()
    out = bytearray(12)
    index = [None] * 64
    pr, pg, pb, pa = 0, 0, 0, 255
    run = 0
    last = len(rows) - 1
    for i, (r, g, b, a) in enumerate(rows):
        same = (r == pr and g == pg and b == pb and a == pa)
        if same:
            run += 1
        if run > 0 and (run == 0x2020 or not same or i == last):
            if run < 33:
                out.append(0x40 | (run - 1))
            else:
                run -= 33
                out.append(0x60 | (run >> 8))
                out.append(run & 255)
            run = 0
        if not same:
            hsh = (r ^ g ^ b ^ a) & 63
            if index[hsh] == (r, g, b, a):
                out.append(hsh)
            else:
                index[hsh] = (r, g, b, a)
                vr, vg, vb, va = r - pr, g - pg, b - pb, a - pa
                if -17 < vr < 16 and -17 < vg < 16 and -17 < vb < 16 and -17 < va < 16:
                    if va == 0 and -3 < vr < 2 and -3 < vg < 2 and -3 < vb < 2:
                        out.append(0x80 | ((vr << 4) & 48) | ((vg << 2) & 12) | (vb & 3))
                    elif va == 0 and -9 < vg < 8 and -9 < vb < 8:
                        out.append(0xC0 | (vr & 31))
                        out.append(((vg << 4) & 240) | (vb & 15))
                    else:
                        out.append(0xE0 | ((vr >> 1) & 15))
                        out.append(((vr << 7) & 128) | ((vg << 2) & 124) | ((vb >> 3) & 3))
                        out.append(((vb << 5) & 224) | (va & 31))
                else:
                    out.append(0xF0 | (8 if vr else 0) | (4 if vg else 0) | (2 if vb else 0) | (1 if va else 0))
                    if vr:
                        out.append(r)
                    if vg:
                        out.append(g)
                    if vb:
                        out.append(b)
                    if va:
                        out.append(a)
        pr, pg, pb, pa = r, g, b, a
    out[0:12] = INNER_MAGIC + struct.pack("<HHI", w, h, len(out) - 12)
    return bytes(out)


def read_yytex(path_or_bytes):
    """-> (szerokosc, wysokosc, HxWx4 RGBA)."""
    if isinstance(path_or_bytes, (bytes, bytearray)):
        data = bytes(path_or_bytes)
    else:
        with open(path_or_bytes, "rb") as f:
            data = f.read()
    if data[:4] != MAGIC:
        raise ValueError("Nieznany naglowek tekstury (oczekiwano 2zoq).")
    w, h, size = struct.unpack_from("<HHI", data, 4)
    inner = bz2.decompress(data[12:])
    if len(inner) != size:
        raise ValueError(f"Rozmiar strumienia {len(inner)} != naglowek {size}.")
    iw, ih, img = fioq_decode(inner)
    if (iw, ih) != (w, h):
        raise ValueError("Wymiary 'fioq' nie zgadzaja sie z naglowkiem.")
    return w, h, img


def write_yytex(img: np.ndarray) -> bytes:
    h, w, _ = img.shape
    inner = fioq_encode(img)
    return MAGIC + struct.pack("<HHI", w, h, len(inner)) + bz2.compress(inner, 9)
