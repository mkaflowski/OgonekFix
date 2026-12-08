"""Sprite-fonty GameMakera: odkrywanie fontow, mapy znakow, wycinanie klatek.

`font_add_sprite_ext(sprite, mapa, prop, sep)` robi font z klatek sprite'a:
n-ta klatka = n-ty znak mapy. Mapy sa zwyklymi napisami w STRG, sklejanymi
w skrypcie inicjalizujacym (u UFO 50: `scrInitFonts`).
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

import numpy as np

import gm_data as G
import gm_tex as T


@dataclass
class FontDef:
    var: str          # zmienna globalna, np. fontDefault
    sprite: str
    map_name: str     # np. fontMapNoJP


def sprite_names(dw: G.DataWin):
    off, _ = dw.chunks["SPRT"]
    out = []
    for k in range(G.u32(dw.data, off)):
        p = G.u32(dw.data, off + 4 + 4 * k)
        out.append(dw.string_at(G.u32(dw.data, p)) if p else None)
    return out


def scan_font_defs(dw: G.DataWin, code: G.Code | None = None):
    """Wszystkie wywolania font_add_sprite_ext w calym kodzie gry."""
    code = code or G.Code(dw)
    names = sprite_names(dw)
    defs = []
    for entry in code.entries:
        if not entry.startswith("gml_Script_") and not entry.startswith("gml_Object_"):
            continue
        start, length = code.entries[entry]
        # szybki filtr: wpisy bez wywolania font_add_sprite_ext pomijamy
        ins = code.decode(entry)
        last_sprite = last_map = None
        for k, x in enumerate(ins):
            if x.op == "break" and x.t1 == 2:
                idx = x.operand & 0xFFFFFF
                last_sprite = names[idx] if idx < len(names) else None
            elif x.op in ("pushloc", "push") and x.t1 == 5:
                last_map = code.vars.get(x.operand_addr)
            elif x.op == "call" and (code.funcs.get(x.operand_addr) or "").startswith("font_add_sprite"):
                tgt = next((code.vars.get(y.operand_addr) for y in ins[k + 1:k + 4] if y.op == "pop"), None)
                if last_sprite and last_map:
                    defs.append(FontDef(tgt or "?", last_sprite, last_map))
    return defs


def map_strings(dw: G.DataWin):
    """Literaly map znakow w STRG: (indeks, adres tresci, dlugosc, tekst)."""
    out = {}
    for i, (p, ln) in enumerate(dw.strings):
        s = dw.data[p:p + ln].decode("utf-8", "replace")
        if s.startswith(" !\"#$%&") or s.startswith("{|}~") or s.startswith(" !'()-./0123456789?@"):
            out[i] = (p, ln, s)
    return out


class Textures:
    """Strony tekstur: indeks strony -> plik .yytex (po rozmiarze z TXTR)."""

    def __init__(self, dw: G.DataWin, game_dir: str, files: dict | None = None):
        self.dw = dw
        self.dir = os.path.join(game_dir, "textures")
        off, _ = dw.chunks["TXTR"]
        n = G.u32(dw.data, off)
        self.sizes = {}
        for k in range(n):
            p = G.u32(dw.data, off + 4 + 4 * k)
            self.sizes[k] = G.u32(dw.data, p + 8)
        by_size = {}
        for fn in os.listdir(self.dir):
            if fn.endswith(".yytex"):
                by_size.setdefault(os.path.getsize(os.path.join(self.dir, fn)), []).append(fn)
        self.files = {}
        for page, sz in self.sizes.items():
            cands = by_size.get(sz, [])
            if len(cands) == 1:
                self.files[page] = cands[0]
        if files is not None:                      # jawne mapowanie strona -> plik (odtworzony stan oryginalny)
            self.files = dict(files)
        self._img = {}

    def file_of(self, page: int):
        return self.files.get(page)

    def image(self, page: int) -> np.ndarray:
        if page not in self._img:
            fn = self.files[page]
            _, _, img = T.read_yytex(os.path.join(self.dir, fn))
            self._img[page] = img
        return self._img[page]


def frame_canvas(dw: G.DataWin, tex: Textures, sprite: G.Sprite, idx: int):
    """Pelna klatka sprite'a (wys. x szer. x 4) + wpis TPAG."""
    t = dw.tpag(sprite.frames[idx])
    c = np.zeros((sprite.height, sprite.width, 4), np.uint8)
    page = tex.image(t.page)
    crop = page[t.sy:t.sy + t.sh, t.sx:t.sx + t.sw]
    h = min(t.sh, sprite.height - t.ty)
    w = min(t.sw, sprite.width - t.tx)
    if h > 0 and w > 0:
        c[t.ty:t.ty + h, t.tx:t.tx + w] = crop[:h, :w]
    return c, t
