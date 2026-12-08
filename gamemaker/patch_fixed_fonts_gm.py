#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Instalacja poprawionych fontow GameMakera z `fixed_fonts/` (eksport fix_gm_polish_fonts.py).

    python patch_fixed_fonts_gm.py "E:\\Gry\\UFO 50" --fonts game_specific/gamemaker/ufo50/fixed_fonts

Biblioteka dla instalatorow gier: `install(game_dir, fonts_dir)`.

Bezpieczenstwo:
  * data.win musi miec TEN SAM odcisk co przy eksporcie (inna wersja gry = odmowa),
  * kazda poprawka bajtowa jest sprawdzana (oczekiwane stare bajty); gra, w ktorej
    poprawki juz sa (nowe bajty), jest rozpoznawana jako "juz zainstalowane",
  * pliki .yytex sa podmieniane w calosci i tylko wtedy, gdy oryginal ma odcisk
    z eksportu (albo juz jest naszym plikiem),
  * zapis przez .tmp + os.replace, bufor budowany w calosci w pamieci.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _write_atomic(path: str, data: bytes):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    try:
        os.replace(tmp, path)
    except PermissionError:                        # antywirus/indekser: nadpisz w miejscu
        with open(path, "wb") as f:
            f.write(data)
        try:
            os.remove(tmp)
        except OSError:
            pass


def install(game_dir: str, fonts_dir: str, out_dir: str | None = None, log=print) -> dict:
    """Zwraca {"patched": n, "already": n, "textures": n}. `out_dir` = zapis do innego
    katalogu (testy); domyslnie nadpisuje pliki w `game_dir`."""
    meta_path = os.path.join(fonts_dir, "gm_fonts_patch.json")
    with open(meta_path, encoding="utf-8") as f:
        meta = json.load(f)
    src_win = os.path.join(game_dir, "data.win")
    dst_root = out_dir or game_dir
    with open(src_win, "rb") as f:
        data = bytearray(f.read())

    patches = meta["patches"]
    already = sum(1 for p in patches if bytes(data[p["off"]:p["off"] + len(p["new"]) // 2]) == bytes.fromhex(p["new"]))
    if already == len(patches):
        log("data.win ma juz polskie fonty - pomijam.")
        done_win = True
    else:
        # aktualizacja: gra ma fonty z POPRZEDNIEGO eksportu - cofamy jego poprawki (znamy stare bajty)
        for up in meta.get("upgrade_from", []):
            ups = up["patches"]
            if all(bytes(data[p["off"]:p["off"] + len(p["new"]) // 2]) == bytes.fromhex(p["new"]) for p in ups):
                for p in ups:
                    old = bytes.fromhex(p["old"])
                    data[p["off"]:p["off"] + len(old)] = old
                log("Wykryto poprzednia wersje fontow - aktualizuje.")
                break
        # zgodnosc wersji gry: rozmiar pliku i stare bajty KAZDEJ poprawki (dzieki temu import
        # tekstow z kodu, ktory zmienia inne napisy w data.win, nie psuje instalacji fontow)
        if meta.get("data_win_size") and len(data) != meta["data_win_size"]:
            raise RuntimeError("data.win ma inny rozmiar niz przy eksporcie fontow (inna wersja gry) - odmowa.")
        for p in patches:
            old, new = bytes.fromhex(p["old"]), bytes.fromhex(p["new"])
            if bytes(data[p["off"]:p["off"] + len(old)]) != old:
                raise RuntimeError(f"Nieoczekiwane bajty w data.win @ {p['off']:#x} (inna wersja gry?) - odmowa (zadnych zmian).")
        for p in patches:
            new = bytes.fromhex(p["new"])
            data[p["off"]:p["off"] + len(new)] = new
        done_win = False

    tex_jobs = []
    for fn, info in meta["textures"].items():
        sp = os.path.join(game_dir, "textures", fn)
        with open(os.path.join(fonts_dir, "textures", fn), "rb") as f:
            new = f.read()
        with open(sp, "rb") as f:
            cur = f.read()
        if cur == new:
            continue
        if _sha(cur) != info["orig_sha256"] and _sha(cur) not in info.get("accept_sha256", []):
            raise RuntimeError(f"Tekstura {fn} to inna wersja niz przy eksporcie - odmowa (zadnych zmian).")
        tex_jobs.append((fn, new))

    # dopiero tu piszemy (wszystkie sprawdzenia przeszly)
    os.makedirs(os.path.join(dst_root, "textures"), exist_ok=True)
    if not done_win:
        _write_atomic(os.path.join(dst_root, "data.win"), bytes(data))
    for fn, new in tex_jobs:
        _write_atomic(os.path.join(dst_root, "textures", fn), new)
    log(f"Fonty: poprawek data.win {0 if done_win else len(patches)}, tekstur {len(tex_jobs)}.")
    return {"patched": 0 if done_win else len(patches), "already": already, "textures": len(tex_jobs)}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("game_dir")
    ap.add_argument("--fonts", required=True, help="katalog fixed_fonts/ z eksportu")
    ap.add_argument("--out", default=None, help="zapis do innego katalogu (test); domyslnie do gry")
    a = ap.parse_args()
    try:
        install(a.game_dir, a.fonts, a.out)
    except Exception as e:                                          # noqa: BLE001
        print(f"Blad: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
