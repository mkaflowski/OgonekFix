"""GameMaker `data.win` (FORM/IFF) - minimalny parser pod naprawe fontow.

Czyta tylko to, czego potrzebuje naprawa sprite-fontow:

  * chunki FORM,
  * STRG (tablica napisow + adresy kazdego napisu),
  * SPRT (nazwa, rozmiar, lista klatek = adresy wpisow TPAG),
  * TPAG (prostokat w stronie tekstury + przesuniecie w klatce),
  * TXTR (indeks strony tekstury -> plik `.yytex`),
  * kod: lista wpisow CODE i dekoder instrukcji GML (bytecode 15-17) na tyle,
    zeby odczytac `font_add_sprite_ext(sprite, mapa, ...)` w skrypcie
    inicjalizujacym fonty.

Format zweryfikowany na UFO 50 (bytecode 17, GMS 2022+, tekstury zewnetrzne
`2zoq`). Nie jest to pelny parser - nie zakladaj, ze obsluzy kazdy data.win.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field


def u32(data, pos):
    return struct.unpack_from("<I", data, pos)[0]


def i32(data, pos):
    return struct.unpack_from("<i", data, pos)[0]


@dataclass
class TPag:
    addr: int            # adres wpisu w data.win
    sx: int
    sy: int
    sw: int
    sh: int
    tx: int              # przesuniecie w klatce (docelowe)
    ty: int
    tw: int
    th: int
    bw: int              # rozmiar klatki sprite'a
    bh: int
    page: int            # indeks strony tekstury


@dataclass
class Sprite:
    name: str
    width: int
    height: int
    origin_x: int
    origin_y: int
    frames: list = field(default_factory=list)   # adresy TPAG
    addr: int = 0                                # adres wpisu SPRT


class DataWin:
    def __init__(self, path: str, data: bytes | None = None):
        self.path = path
        if data is None:
            with open(path, "rb") as f:
                data = f.read()
        self.data = data
        d = self.data
        if d[:4] != b"FORM":
            raise ValueError("To nie jest data.win (brak FORM).")
        self.chunks = {}
        pos = 8
        end = 8 + u32(d, 4)
        while pos < end:
            name = d[pos:pos + 4].decode("ascii", "replace")
            ln = u32(d, pos + 4)
            self.chunks[name] = (pos + 8, ln)
            pos += 8 + ln
        self.bytecode_version = d[self.chunks["GEN8"][0] + 1]
        self._strings = None
        self._tpags = {}
        self._sprites = None

    # ---- STRG ----------------------------------------------------------
    @property
    def strings(self):
        if self._strings is None:
            off, _ = self.chunks["STRG"]
            n = u32(self.data, off)
            out = []
            for k in range(n):
                p = u32(self.data, off + 4 + 4 * k)       # adres dlugosci
                ln = u32(self.data, p)
                out.append((p + 4, ln))                  # (adres tresci, dlugosc)
            self._strings = out
        return self._strings

    def string(self, idx: int) -> str:
        p, ln = self.strings[idx]
        return self.data[p:p + ln].decode("utf-8", "replace")

    def string_at(self, ptr: int) -> str:
        """Napis wskazywany wskaznikiem na tresc (jak w polach nazw)."""
        ln = u32(self.data, ptr - 4)
        return self.data[ptr:ptr + ln].decode("utf-8", "replace")

    # ---- TPAG ----------------------------------------------------------
    def tpag(self, addr: int) -> TPag:
        t = self._tpags.get(addr)
        if t is None:
            v = struct.unpack_from("<11H", self.data, addr)
            t = TPag(addr, *v)
            self._tpags[addr] = t
        return t

    # ---- SPRT ----------------------------------------------------------
    @property
    def sprites(self) -> dict:
        if self._sprites is None:
            self._sprites = self._read_sprites()
        return self._sprites

    def _read_sprites(self):
        d = self.data
        off, _ = self.chunks["SPRT"]
        n = u32(d, off)
        out = {}
        for k in range(n):
            p = u32(d, off + 4 + 4 * k)
            if p == 0:
                continue
            name = self.string_at(u32(d, p))
            w, h = u32(d, p + 4), u32(d, p + 8)
            ox, oy = i32(d, p + 48), i32(d, p + 52)
            q = p + 56
            sp = Sprite(name, w, h, ox, oy, addr=p)
            if i32(d, q) == -1:                      # naglowek "specjalnego" sprite'a (GMS 2.x)
                q += 4
                sver = u32(d, q); q += 4
                stype = u32(d, q); q += 4
                q += 8                               # playback speed (float) + typ
                if sver >= 2:
                    q += 4                           # offset sekwencji
                if sver >= 3:
                    q += 4                           # offset nine-slice
                if stype != 0:                       # swf/spine - pomijamy
                    out[name] = sp
                    continue
            cnt = u32(d, q); q += 4
            sp.frames = [u32(d, q + 4 * j) for j in range(cnt)]
            out[name] = sp
        return out

    # ---- TXTR ----------------------------------------------------------
    def texture_pages(self):
        """Lista wpisow TXTR: (adres, [pola u32]). Zwraca surowe pola do diagnostyki."""
        off, ln = self.chunks["TXTR"]
        n = u32(self.data, off)
        out = []
        for k in range(n):
            p = u32(self.data, off + 4 + 4 * k)
            out.append(p)
        return out

    # ---- CODE ----------------------------------------------------------
    def code_entries(self):
        d = self.data
        off, _ = self.chunks["CODE"]
        n = u32(d, off)
        out = {}
        for k in range(n):
            p = u32(d, off + 4 + 4 * k)
            nameptr, length, _loc, _args, rel, _boff = struct.unpack_from("<IIHHiI", d, p)
            out[self.string_at(nameptr)] = (p + 12 + rel, length)
        return out


# ---------------------------------------------------------------------------
# Dekoder bytecode GML (BC 15-17) - tylko tyle, ile potrzeba do font_add_sprite_ext
# ---------------------------------------------------------------------------

OPS = {0x07: "conv", 0x45: "pop", 0x84: "pushi", 0x86: "dup", 0x99: "callv", 0x9C: "ret",
       0x9D: "exit", 0x9E: "popz", 0xB6: "b", 0xB7: "bt", 0xB8: "bf", 0xBA: "pushenv",
       0xBB: "popenv", 0xC0: "push", 0xC1: "pushloc", 0xC2: "pushglb", 0xC3: "pushbltn",
       0xD9: "call", 0xFF: "break"}
PUSH_SIZE = {0: 8, 1: 4, 2: 4, 3: 8, 4: 4, 5: 4, 6: 4}


@dataclass
class Ins:
    off: int            # offset w obrebie wpisu kodu
    op: str
    t1: int
    low: int            # dolne 16 bitow slowa instrukcji
    operand: int | None
    operand_addr: int   # adres operandu w data.win


class Code:
    """Dekoder wpisow CODE + nazwy zmiennych i funkcji z VARI/FUNC."""

    def __init__(self, dw: "DataWin"):
        self.dw = dw
        self.entries = dw.code_entries()
        self._vars = None
        self._funcs = None

    def _chain(self, chunk, entry_size, header):
        d = self.dw.data
        off, ln = self.dw.chunks[chunk]
        out = {}
        p = off + header
        if chunk == "FUNC":
            cnt = u32(d, off)
            p = off + 4
        else:
            cnt = None
        k = 0
        while (cnt is None and p < off + ln) or (cnt is not None and k < cnt):
            if chunk == "FUNC":
                nameptr, occ, first = struct.unpack_from("<III", d, p)
            else:
                nameptr, _inst, _vid, occ, first = struct.unpack_from("<IiiII", d, p)
            name = self.dw.string_at(nameptr)
            a = first
            for _ in range(occ):
                if a <= 0 or a + 8 > len(d):
                    break
                # FUNC: `first` wskazuje na operand, VARI: na instrukcje (operand +4) -
                # znajdujemy operand po tym, w ktorym slowie siedzi opcode instrukcji
                opaddr = a if (u32(d, a - 4) >> 24) in (0xD9, 0xC0, 0xC1, 0xC2, 0xC3, 0x45) else a + 4
                out[opaddr] = name
                nxt = u32(d, opaddr) & 0x07FFFFFF
                if not nxt:
                    break
                a += nxt
            p += entry_size
            k += 1
        return out

    @property
    def vars(self):
        if self._vars is None:
            self._vars = self._chain("VARI", 20, 12)
        return self._vars

    @property
    def funcs(self):
        if self._funcs is None:
            self._funcs = self._chain("FUNC", 12, 4)
        return self._funcs

    def decode(self, name: str):
        d = self.dw.data
        start, length = self.entries[name]
        out = []
        i = 0
        while i < length:
            w = u32(d, start + i)
            op = w >> 24
            t1 = (w >> 16) & 0xF
            sz = 4
            operand = None
            opname = OPS.get(op, hex(op))
            if op in (0xC0, 0xC1, 0xC2, 0xC3):
                if t1 in PUSH_SIZE:
                    sz += PUSH_SIZE[t1]
                    operand = u32(d, start + i + 4)
            elif op == 0x45:
                if t1 != 0xF:
                    sz += 4
                    operand = u32(d, start + i + 4)
            elif op == 0xD9:
                sz += 4
                operand = u32(d, start + i + 4)
            elif op == 0xFF and t1 == 2:
                sz += 4
                operand = u32(d, start + i + 4)
            out.append(Ins(i, opname, t1, w & 0xFFFF, operand, start + i + 4))
            i += sz
        return out
