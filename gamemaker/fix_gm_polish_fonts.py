#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Polskie znaki w sprite-fontach GameMakera (data.win + textures/*.yytex).

    python fix_gm_polish_fonts.py "E:\\Gry\\UFO 50"                   # EKSPORT do fixed_fonts/
    python fix_gm_polish_fonts.py "E:\\Gry\\UFO 50" --patch           # zapis wprost w grze (kopie .bak_plfont)
    python fix_gm_polish_fonts.py "E:\\Gry\\UFO 50" --list            # tylko lista fontow
    python fix_gm_polish_fonts.py "E:\\Gry\\UFO 50" --only sFontDefault sFontTall

Jak to dziala (patrz gm_data.py / gm_tex.py / gm_glyphs.py):

  1. Fonty to sprite'y uzyte w font_add_sprite_ext(sprite, mapa_znakow, ...). n-ta klatka
     = n-ty znak mapy. Mapy to napisy w STRG (fontMapNoJP, fontMapFull, fontMapBasic).
  2. W mapach podmieniamy NIEUZYWANE akcenty zachodnie na polskie litery (ta sama dlugosc
     w bajtach UTF-8, wiec STRG nie zmienia rozmiaru):
         A-ogon <- À   C-kr. <- Ã   E-ogon <- Ä   L-uk. <- Å   N-kr. <- Æ
         S-kr.  <- Ò   Z-kr. <- Õ   Z-kr. <- Ö    + male: à á â ã ä å æ è
  3. Kazdy font dostaje zapas wierszy u gory (na akcenty) i u dolu (ogonek):
     wysokosc sprite'a rosnie, origin_y = zapas, a istniejace klatki sa przesuniete
     (TPAG: ty += zapas) - tekst nie zmienia polozenia w grze.
  4. Polskie glify skladamy z liter bazowych kroju + znak rysowany geometrycznie
     (kolory i grubosc brane z kroju). Znaki lacinskie (Ó/ó tez) dostaja jednolity
     akcent. Nowe klatki trafiaja w wolne miejsce strony tekstury.
  5. Wynik to poprawki bajtowe data.win (ten sam rozmiar pliku) + nowe pliki .yytex.

Kod wyjscia: 0 = zrobione, 1 = blad, 2 = nic do naprawy.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import struct
import sys

import numpy as np
from PIL import Image

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import gm_data as G  # noqa: E402
import gm_fonts as F  # noqa: E402
import gm_glyphs as GL  # noqa: E402
import gm_tex as T  # noqa: E402

# slot -> polska litera (rozne dla wersalikow i minuskul)
SWAP = {"À": "Ą", "Ã": "Ć", "Ä": "Ę", "Å": "Ł", "Æ": "Ń", "Ò": "Ś", "Õ": "Ź", "Ö": "Ż",
        "à": "ą", "á": "ć", "â": "ę", "ã": "ł", "ä": "ń", "å": "ś", "æ": "ź", "è": "ż"}
UPPER_T = "ĄĆĘŁŃÓŚŹŻ"
LOWER_T = "ąćęłńóśźż"
EXCLUDE = {"sFontAlien"}                         # alfabet obcy - nie laciński
LATIN_MAPS = {"fontMapNoJP": "nojp", "fontMapFull": "nojp", "fontMapBasic": "basic",
              "fontMapBasicJP": "basic"}
PREVIEW = ["ZAŻÓŁĆ GĘŚLĄ JAŹŃ", "zażółć gęślą jaźń", "ĄĆĘŁŃÓŚŹŻ ąćęłńóśźż"]


def swap(s: str) -> str:
    return "".join(SWAP.get(ch, ch) for ch in s)


class Packer:
    """Wolne miejsce na stronach tekstur."""

    def __init__(self, dw: G.DataWin, tex: F.Textures):
        self.dw = dw
        self.tex = tex
        self.occ = {}
        off, _ = dw.chunks["TPAG"]
        n = G.u32(dw.data, off)
        self.rects = {}
        for k in range(n):
            p = G.u32(dw.data, off + 4 + 4 * k)
            sx, sy, sw, sh, _tx, _ty, _tw, _th, _bw, _bh, pg = struct.unpack_from("<11H", dw.data, p)
            self.rects.setdefault(pg, []).append((sx, sy, sw, sh))

    def mask(self, page):
        if page not in self.occ:
            img = self.tex.image(page)
            m = img[..., 3] > 0
            for sx, sy, sw, sh in self.rects.get(page, []):
                m[sy:sy + sh, sx:sx + sw] = True
            self.occ[page] = m
        return self.occ[page]

    def find(self, page, bw, bh):
        m = self.mask(page)
        H, W = m.shape
        if bw > W or bh > H:
            return None
        s = np.zeros((H + 1, W + 1), np.int64)
        s[1:, 1:] = m.cumsum(0).cumsum(1)
        win = s[bh:, bw:] - s[:-bh, bw:] - s[bh:, :-bw] + s[:-bh, :-bw]
        ys, xs = np.where(win == 0)
        if len(ys) == 0:
            return None
        k = 0
        return int(xs[k]), int(ys[k])

    def alloc(self, page, n, w, h):
        """n klatek w x h w siatce; zwraca [(x, y)] albo None."""
        for cols in (32, 16, 8, 4, 2, 1):
            c = min(cols, n)
            rows = -(-n // c)
            bw, bh = c * (w + 1) + 1, rows * (h + 1) + 1
            pos = self.find(page, bw, bh)
            if pos is None:
                continue
            x0, y0 = pos
            m = self.mask(page)
            m[y0:y0 + bh, x0:x0 + bw] = True
            return [(x0 + 1 + (i % c) * (w + 1), y0 + 1 + (i // c) * (h + 1)) for i in range(n)]
        return None


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class Result:
    def __init__(self):
        self.patches = []            # {"off", "old", "new"}
        self.pages = {}              # nazwa pliku -> bytes
        self.report = []

    def patch(self, data: bytearray, off: int, new: bytes):
        old = bytes(data[off:off + len(new)])
        if old != new:
            self.patches.append({"off": off, "old": old.hex(), "new": new.hex()})
            data[off:off + len(new)] = new


def discover(dw: G.DataWin, only=None):
    code = G.Code(dw)
    defs = F.scan_font_defs(dw, code)
    chosen = {}
    for d in defs:
        kind = LATIN_MAPS.get(d.map_name)
        if not kind or d.sprite.endswith("_JP") or d.sprite in EXCLUDE:
            continue
        if only and d.sprite not in only:
            continue
        chosen.setdefault(d.sprite, kind)
    return chosen


def build(game_dir: str, only=None, log=print, page_files=None):
    dw = G.DataWin(os.path.join(game_dir, "data.win"))
    tex = F.Textures(dw, game_dir, files=page_files)
    fonts = discover(dw, only)
    if not fonts:
        return None, None, None
    ms = F.map_strings(dw)
    vals = {i: v for i, v in ms.items()}
    ascii_s = next(s for (_p, _l, s) in vals.values() if s.startswith(' !"#$%&'))
    hi_i = next(i for i, (_p, _l, s) in vals.items() if s.startswith("{|}~"))
    ba_i = next(i for i, (_p, _l, s) in vals.items() if s.startswith(" !'()-./0123456789?@"))
    hi_old, ba_old = vals[hi_i][2], vals[ba_i][2]
    maps_old = {"nojp": ascii_s + hi_old, "basic": ba_old}
    maps_new = {"nojp": ascii_s + swap(hi_old), "basic": swap(ba_old)}

    data = bytearray(dw.data)
    res = Result()
    for i, new in ((hi_i, swap(hi_old)), (ba_i, swap(ba_old))):
        p, ln, old = vals[i]
        nb = new.encode("utf-8")
        if len(nb) != ln:
            raise RuntimeError("Podmiana mapy zmienila dlugosc w bajtach - przerwano.")
        res.patch(data, p, nb)

    packer = Packer(dw, tex)
    new_pages = set()
    for name, kind in fonts.items():
        sp = dw.sprites[name]
        mo, mn = maps_old[kind], maps_new[kind]
        latin = len(mo)

        def canvas_of(ch, sp=sp, mo=mo):
            i = mo.find(ch)
            return F.frame_canvas(dw, tex, sp, i)[0]

        st = GL.measure(canvas_of, kind == "nojp")
        GL.plan_geometry(st, kind == "nojp")
        targets = UPPER_T + (LOWER_T if kind == "nojp" else "")
        newH = st.H + st.top + st.bot
        # klatki do przerysowania
        rerender = {}
        for ch in targets:
            slot = mn.find(ch)
            base = GL.extend_canvas(canvas_of(GL.BASES[ch]), st)
            rerender[slot] = GL.compose(ch, base, st)
        if st.bg is not None and (st.top or st.bot):
            for i in range(min(latin, len(sp.frames))):
                if i not in rerender:
                    rerender[i] = GL.extend_canvas(F.frame_canvas(dw, tex, sp, i)[0], st)
        # strona docelowa = strona litery A
        t_a = dw.tpag(sp.frames[mo.find("A")])
        order = sorted(rerender)
        page = t_a.page
        pos = packer.alloc(page, len(order), st.W, newH)
        if pos is None:
            alt = [dw.tpag(f).page for f in sp.frames[:latin]]
            for pg in dict.fromkeys(alt):
                if tex.file_of(pg) and (pos := packer.alloc(pg, len(order), st.W, newH)):
                    page = pg
                    break
        if pos is None:
            raise RuntimeError(f"Brak wolnego miejsca w teksturze dla {name} ({len(order)} klatek {st.W}x{newH}).")
        img = tex.image(page)
        new_pages.add(page)
        for (x, y), slot in zip(pos, order):
            img[y:y + newH, x:x + st.W] = rerender[slot]
            t = dw.tpag(sp.frames[slot])
            res.patch(data, t.addr, struct.pack("<11H", x, y, st.W, newH, 0, 0, st.W, newH, st.W, newH, page))
        # reszta klatek: przesuniecie w miejscu
        if st.top or st.bot:
            for i, f in enumerate(sp.frames):
                if i in rerender:
                    continue
                t = dw.tpag(f)
                res.patch(data, t.addr, struct.pack("<11H", t.sx, t.sy, t.sw, t.sh, t.tx, t.ty + st.top,
                                                    t.tw, t.th, t.bw, t.bh + st.top + st.bot, t.page))
            res.patch(data, sp.addr + 8, struct.pack("<I", newH))          # wysokosc
            res.patch(data, sp.addr + 20, struct.pack("<I", newH - 1))     # margines dolny
            res.patch(data, sp.addr + 52, struct.pack("<i", st.top))       # origin y
        res.report.append(f"{name:22} {kind:5} {st.W}x{st.H} -> {st.W}x{newH} (gora +{st.top}, dol +{st.bot}), "
                          f"akcent {st.acc_h}px, laska {st.stem}px, nowych klatek {len(order)}, strona {page}")
    off_txtr, _ = dw.chunks["TXTR"]
    for page in sorted(new_pages):
        fn = tex.file_of(page)
        raw = T.write_yytex(tex.image(page))
        res.pages[fn] = raw
        entry = G.u32(dw.data, off_txtr + 4 + 4 * page)
        res.patch(data, entry + 8, struct.pack("<I", len(raw)))          # rozmiar pliku tekstury
    return dw, res, bytes(data)


def preview(dw_orig, game_dir, fonts_new, data_new, pages_new, out_dir, page_files=None):
    """Podglad: ladujemy poprawiony data.win + tekstury z pamieci i skladamy napisy."""
    os.makedirs(out_dir, exist_ok=True)
    dw2 = G.DataWin("", data=data_new)
    tex2 = F.Textures(dw_orig, game_dir, files=page_files)   # mapowanie strona -> plik
    for fn, raw in pages_new.items():
        for pg, f in tex2.files.items():
            if f == fn:
                tex2._img[pg] = T.read_yytex(raw)[2]
    ms = F.map_strings(dw2)
    vals = [s for (_p, _l, s) in ms.values()]
    nojp = next(s for s in vals if s.startswith(' !"#$%&')) + next(s for s in vals if s.startswith("{|}~"))
    basic = next(s for s in vals if s.startswith(" !'()-./0123456789?@"))
    defs = F.scan_font_defs(dw2)
    kinds = {d.sprite: LATIN_MAPS[d.map_name] for d in defs if d.map_name in LATIN_MAPS}
    rows = []
    for name in fonts_new:
        sp = dw2.sprites[name]
        mp = basic if kinds[name] == "basic" else nojp
        lines = []
        for line in PREVIEW:
            if kinds[name] == "basic":
                line = line.upper()
            cells = []
            for ch in line:
                i = mp.find(ch)
                if ch == " " or i < 0:
                    cells.append(np.zeros((sp.height, sp.width, 4), np.uint8))
                else:
                    cells.append(F.frame_canvas(dw2, tex2, sp, i)[0])
            lines.append(np.concatenate(cells, axis=1))
        w = max(l.shape[1] for l in lines)
        h = sum(l.shape[0] + 2 for l in lines)
        block = np.zeros((h, w, 4), np.uint8)
        y = 0
        for l in lines:
            block[y:y + l.shape[0], :l.shape[1]] = l
            y += l.shape[0] + 2
        rows.append((name, block))
    H = sum(b.shape[0] + 6 for _, b in rows)
    W = max(b.shape[1] for _, b in rows)
    sheet = Image.new("RGBA", (W, H), (70, 70, 90, 255))
    y = 0
    for name, b in rows:
        sheet.alpha_composite(Image.fromarray(b), (0, y))
        y += b.shape[0] + 6
    sheet = sheet.resize((W * 4, H * 4), Image.NEAREST)
    path = os.path.join(out_dir, "polskie_znaki.png")
    sheet.save(path)
    return path


def recover_baseline(game_dir: str, meta: dict, tmp_dir: str):
    """Gra ma juz fonty z POPRZEDNIEGO eksportu (`meta`) - odtwarza stan oryginalny do `tmp_dir`.

    data.win: cofamy poprawki bajtowe (mamy ich stare bajty). Tekstury: czyscimy prostokaty,
    w ktore poprzedni eksport wpisal nowe glify (reszta strony jest nietknieta). Odtworzone
    pliki roznia sie od prawdziwych oryginalow tylko niewidocznym RGB pikseli o alfa=0, wiec
    odciski oryginalow bierzemy z poprzedniego `meta`, nie z odtworzonych plikow.
    Zwraca (katalog, mapowanie strona->plik) albo None, gdy gra nie ma tych poprawek.
    """
    with open(os.path.join(game_dir, "data.win"), "rb") as f:
        data = bytearray(f.read())
    patches = meta["patches"]
    for p in patches:
        new = bytes.fromhex(p["new"])
        if bytes(data[p["off"]:p["off"] + len(new)]) != new:
            return None
    dw_p = G.DataWin("", data=bytes(data))
    page_files = dict(F.Textures(dw_p, game_dir).files)
    rects = []
    for p in patches:
        old, new = bytes.fromhex(p["old"]), bytes.fromhex(p["new"])
        if len(new) == 22 and old[:8] != new[:8]:
            sx, sy, sw, sh = struct.unpack("<4H", new[:8])
            rects.append((struct.unpack("<H", new[20:22])[0], sx, sy, sw, sh))
    for p in patches:
        old = bytes.fromhex(p["old"])
        data[p["off"]:p["off"] + len(old)] = old
    os.makedirs(os.path.join(tmp_dir, "textures"), exist_ok=True)
    for fn in meta["textures"]:
        img = T.read_yytex(os.path.join(game_dir, "textures", fn))[2].copy()
        for page, sx, sy, sw, sh in rects:
            if page_files.get(page) == fn:
                img[sy:sy + sh, sx:sx + sw] = 0
        with open(os.path.join(tmp_dir, "textures", fn), "wb") as f:
            f.write(T.write_yytex(img))
    # pozostale pliki tekstur (nietkniete przez poprzedni eksport) - kopie
    for fn in os.listdir(os.path.join(game_dir, "textures")):
        dst = os.path.join(tmp_dir, "textures", fn)
        if fn.endswith(".yytex") and not os.path.exists(dst):
            shutil.copy2(os.path.join(game_dir, "textures", fn), dst)
    with open(os.path.join(tmp_dir, "data.win"), "wb") as f:
        f.write(bytes(data))
    return tmp_dir, page_files


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("game_dir")
    ap.add_argument("--export-dir", default=os.path.join(HERE, "fixed_fonts"))
    ap.add_argument("--preview-dir", default=None, help="domyslnie: fixed_preview obok katalogu eksportu")
    ap.add_argument("--patch", action="store_true", help="zapisz poprawki wprost w grze (kopie .bak_plfont)")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--auto", action="store_true", help="bez pytan (kompatybilnosc z innymi narzedziami)")
    a = ap.parse_args()
    if not a.preview_dir:
        a.preview_dir = os.path.join(os.path.dirname(os.path.abspath(a.export_dir)), "fixed_preview")

    if not os.path.isfile(os.path.join(a.game_dir, "data.win")):
        print("Brak data.win w podanym katalogu.", file=sys.stderr)
        return 1
    if a.list:
        dw = G.DataWin(os.path.join(a.game_dir, "data.win"))
        for n, k in discover(dw, a.only).items():
            print(f"{n:22} {k}")
        return 0
    src_dir, page_files, old_meta, tmp_holder = a.game_dir, None, None, None
    meta_path = os.path.join(a.export_dir, "gm_fonts_patch.json")
    if os.path.isfile(meta_path):
        with open(meta_path, encoding="utf-8") as f:
            old_meta = json.load(f)
        with open(os.path.join(a.game_dir, "data.win"), "rb") as f:
            cur_sha = sha(f.read())
        if cur_sha != old_meta["data_win_sha256"]:
            import tempfile
            tmp_holder = tempfile.mkdtemp(prefix="gm_baseline_")
            rec = recover_baseline(a.game_dir, old_meta, tmp_holder)
            if rec:
                src_dir, page_files = rec
                print("Gra ma juz zainstalowane fonty z poprzedniego eksportu - odtworzono stan oryginalny.")
            else:
                old_meta = None
    try:
        dw, res, data_new = build(src_dir, a.only, page_files=page_files)
    except Exception as e:                                           # noqa: BLE001
        print(f"Blad: {e}", file=sys.stderr)
        return 1
    if res is None:
        print("Nie znaleziono fontow do naprawy.")
        return 2
    for line in res.report:
        print(line)
    print(f"Poprawek bajtowych data.win: {len(res.patches)}; zmienionych tekstur: {len(res.pages)}")
    path = preview(dw, src_dir, [l.split()[0] for l in res.report], data_new, res.pages, a.preview_dir, page_files)
    print("Podglad:", path)

    if a.patch:
        dst = os.path.join(a.game_dir, "data.win")
        if not os.path.exists(dst + ".bak_plfont"):
            shutil.copy2(dst, dst + ".bak_plfont")
        with open(dst, "wb") as f:
            f.write(data_new)
        for fn, raw in res.pages.items():
            tp = os.path.join(a.game_dir, "textures", fn)
            if not os.path.exists(tp + ".bak_plfont"):
                shutil.copy2(tp, tp + ".bak_plfont")
            with open(tp, "wb") as f:
                f.write(raw)
        print("Zapisano w grze.")
    else:
        os.makedirs(os.path.join(a.export_dir, "textures"), exist_ok=True)
        orig = open(os.path.join(src_dir, "data.win"), "rb").read()
        old_tex = (old_meta or {}).get("textures", {})
        meta = {"data_win_sha256": (old_meta or {}).get("data_win_sha256") if src_dir != a.game_dir else sha(orig),
                "data_win_size": len(orig),
                "patches": res.patches,
                "textures": {fn: {"orig_sha256": old_tex[fn]["orig_sha256"] if fn in old_tex and src_dir != a.game_dir
                                  else sha(open(os.path.join(src_dir, "textures", fn), "rb").read())}
                             for fn in res.pages}}
        # aktualizacja z poprzedniego eksportu: instalator cofnie jego poprawki i zaakceptuje jego tekstury
        if old_meta and old_meta.get("patches") and old_meta["patches"] != res.patches:
            prev_tex = {}
            for fn in old_meta.get("textures", {}):
                pth = os.path.join(a.export_dir, "textures", fn)
                if os.path.isfile(pth):
                    prev_tex[fn] = sha(open(pth, "rb").read())
            meta["upgrade_from"] = [{"patches": old_meta["patches"]}]
            for fn, h in prev_tex.items():
                meta["textures"].setdefault(fn, {"orig_sha256": old_tex[fn]["orig_sha256"]})["accept_sha256"] = [h]
        with open(os.path.join(a.export_dir, "gm_fonts_patch.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f)
        for fn, raw in res.pages.items():
            with open(os.path.join(a.export_dir, "textures", fn), "wb") as f:
                f.write(raw)
        print("Wyeksportowano do", a.export_dir)
    if tmp_holder:
        shutil.rmtree(tmp_holder, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
