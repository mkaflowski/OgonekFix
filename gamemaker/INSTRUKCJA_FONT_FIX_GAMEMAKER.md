# Polskie znaki w grach GameMaker (sprite-fonty)

Część GameMaker aplikacji **OgonekFix** (`tools/ogonekfix/`). Wzorzec: UFO 50 (`game_specific/gamemaker/ufo50/`). Narzędzie: `fix_gm_polish_fonts.py`,
wejście dla człowieka: `tools/ogonekfix/napraw_fonty.bat` (rozpoznaje `data.win`).

## Jak działa font w tych grach

`font_add_sprite_ext(sprite, mapa, prop, sep)`: n-ta klatka sprite'a = n-ty znak mapy.
Mapy (`fontMapNoJP`, `fontMapFull`, `fontMapBasic`) są napisami w `data.win`. Tekstury
leżą w `textures/*.yytex` (`2zoq` = BZ2 + własny wariant QOI `fioq`, opis w `gm_tex.py`).
Zwykłego fontu TTF tu nie ma (TTF-y w `fonts/` to tylko japoński).

## Co robi narzędzie

1. Znajduje fonty w kodzie (dekoder bytecode GML w `gm_data.py`) — sprite + mapa.
2. W mapach podmienia nieużywane akcenty zachodnie na polskie litery (ta sama długość
   w bajtach UTF-8, więc tablica napisów nie zmienia rozmiaru): À→Ą Ã→Ć Ä→Ę Å→Ł Æ→Ń
   Ò→Ś Õ→Ź Ö→Ż oraz à→ą á→ć â→ę ã→ł ä→ń å→ś æ→ź è→ż. Ó/ó zostają w mapie.
3. Każdy font dostaje zapas wierszy u góry (akcenty) i u dołu (ogonek): wysokość sprite'a
   rośnie, `origin_y` = zapas, istniejące klatki przesuwa się w miejscu (TPAG `ty += zapas`).
   Tekst w grze nie zmienia położenia, ale linie robią się wyższe o zapas.
4. Glify Ą Ć Ę Ł Ń Ó Ś Ź Ż (i małe) składa z liter bazowych kroju + znak rysowany
   geometrycznie (`gm_glyphs.py`): kolor wypełnienia z wnętrza litery, obrys gdy krój ma
   obrys, tło komórki dla fontów z tłem. Nowe klatki trafiają w wolne miejsce strony tekstury.
5. Wynik: `fixed_fonts/gm_fonts_patch.json` (poprawki bajtowe `data.win` o tym samym rozmiarze
   pliku + odcisk oryginału) i `fixed_fonts/textures/*.yytex`; podgląd w `fixed_preview/`.

Pominięte: `*_JP`, `sFontAlien` (obcy alfabet), fonty cyfrowe. Fonty „ozdobne" (Grimstone,
Handwriting) mają w małych literach znaki zastępcze — polskie wersaliki działają.

## Użycie

```
python tools/ogonekfix/fix_game_fonts.py "E:\Gry\UFO 50" --auto --export-dir game_specific/gamemaker/ufo50/fixed_fonts
python tools/ogonekfix/gamemaker/patch_fixed_fonts_gm.py "E:\Gry\UFO 50" --fonts game_specific/gamemaker/ufo50/fixed_fonts [--out KATALOG_TESTOWY]
```

`patch_fixed_fonts_gm.install(game_dir, fonts_dir)` jest biblioteką dla instalatorów: sprawdza
odcisk `data.win` i tekstur, oczekiwane stare bajty każdej poprawki, rozpoznaje „już
zainstalowane", zapisuje dopiero po przejściu wszystkich sprawdzeń (`.tmp` + `os.replace`).

## Czego NIE sprawdzono

- Działania w samej grze (uruchomienie i wygląd w menu/dialogach) — tylko podglądy z pamięci
  i test instalatora na kopii plików.
- Wpływu wyższych linii na ciasne pola UI i na teksty z `_lim`/`_wc`.
- Mapa Basic dla `fontDotMatrix` (indeksy podstawowej mapy); ogonki/ukośniki w fontach
  o nietypowych bazach — oceniać wzrokowo w `fixed_preview/`.
