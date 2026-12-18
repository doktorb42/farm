# farmLastZ

*English: see [README_EN.md](README_EN.md).*

Bot konta-farmy w Last Z. Gra działa w Sandboxie, w boksie **PEva** (to samo okno co PEva).
Bez modelu językowego i bez czatu: tylko codzienne zadania gry, jak człowiek, który się
loguje i robi wszystko po kolei.

## Mapa projektu

| Folder / plik | Co |
|---|---|
| `main.py`, `farm\`, `peva\`, `tests\` | bot i jego testy |
| `config.json`, `farm_settings.json`, `farm_state.json`, `peva_*.json`, `eye_calibration.json` | ustawienia i stan bota (zostają w głównym folderze) |
| `scan\` | eksport z bazy gry „po fakcie”: raporty, poczta, czaty, `konto.txt`, `nowosci.txt` |
| `tools\` | narzędzia: ikony z gry, czytnik plecaka, dane YOLO, `gamedata_scan`, `porzadki` |
| `yolo\` | dane do YOLO (instrukcja w `yolo\README.md`) |
| `docs\plan_farmy.md` | plan pracy: część A obowiązuje teraz, część B to dziennik sesji |
| `diagnostics\` | logi, raporty dni, zrzuty i nagrania bota |
| `badania\` | eksperymenty z plikami gry; bot z nich nie korzysta |

## Uruchamianie

W folderze `D:\projekty\farmLastZ` jedno polecenie robi wszystko:

```
venv\Scripts\python.exe main.py
```

To uruchamia **panel bota** i obok niego, w tle, **eksport poczty** (`scan.live`): kopia bazy gry
co 5 s → raporty bitew i poczta w `scan\test_output`. Bot z nich korzysta (Saga: wygrana/przegrana
z maila, tarcza: mail „Peace Shield Deactivated”). Zamknięcie panelu kończy też eksport.

| Polecenie | Kiedy |
|---|---|
| `venv\Scripts\python.exe main.py` | zawsze — bot + eksport poczty |
| `venv\Scripts\python.exe main.py --bez-skanu` | sam bot, bez eksportu poczty |
| `venv\Scripts\python.exe main.py --oczy` | samo okno oczu (podgląd, kalibracja) |
| `venv\Scripts\python.exe tools\game_update_check.py --dll badania\dane\xlua_copy\xlua.dll` | gdy w logu jest „game updated” (najpierw skopiuj `xlua.dll` jeszcze raz) — raport zmian gry |
| `venv\Scripts\python.exe -m unittest discover -s tests -t .` | testy |

Pierwsza instalacja: `python -m venv venv`, potem `venv\Scripts\python.exe -m pip install -r requirements.txt winocr`.
Bez plików .bat/.cmd. Nie uruchamiaj PEvy i farmLastZ jednocześnie: oba sterują tym samym oknem gry.

## Skan Sandboxie / raporty Last Z

W `scan/` jest read-only odpowiednik starego `scriptlastz` dla lokalnego boksu
Sandboxie. Kopiuje `config.db` wraz z sidecarami do katalogu tymczasowego, więc
nie zapisuje w danych gry. Uruchom z katalogu projektu:

```
venv\Scripts\python.exe -m scan.sandbox_reports
```

Odczytaną kopię bazy (`scan\test_copy\config_readable.db`) eksportuje
`venv\Scripts\python.exe -m scan.sandbox_reports --test-copy` do `scan\test_output`.

Domyślna ścieżka to `C:\Sandbox\doktorb\PEva\user\current\AppData\LocalLow\ReadyGo\LastZ`;
wynik trafia do `scan\output`. Jeśli PC-owa baza jest zaszyfrowana, skaner
zapisze diagnozę i nie próbuje jej odszyfrowywać. Szczegóły są w `scan\README.md`.

Nie uruchamiaj PEvy i farmLastZ jednocześnie: oba sterują tym samym oknem gry.

## Panel

- **Przycisk u góry** — bot włączony / wyłączony (zapamiętuje między uruchomieniami).
- **Oczy / Teraz / Tarcza** — co bot widzi, co robi w tej chwili, do kiedy jest tarcza.
- **Plan dnia** — każde zadanie, licznik z gry („3/5”, „?/4” = jeszcze nie odczytany) i kiedy było sprawdzane.
  ✅ zrobione, ⏳ do zrobienia, 🔁 powtarzane przez cały dzień, ➖ wyłączone / nie dziś.
- **Zrób teraz wszystko, co otwarte** — cały plan od razu (jak po resecie).
- **Dziennik dnia** — wyniki z dzisiaj (`diagnostics/farm_activity_DATA.log`).
- **Ustawienia** — które zadania, które oddziały zbierają i co, tarcza, SvS, po ilu sekundach bez Twojej myszki bot może ruszać.
- **Raporty dni** — po każdym resecie bot zapisuje, jak skończył się poprzedni dzień
  (`diagnostics/farm_dzien_DATA.txt`): co zrobione, jakie liczniki, czego nie dał rady.
- **Zadania z nagrań** — patrz niżej.
- **Main łupi — bez tarczy 1 h** — gdy Twoje główne konto łupi farmę: przez godzinę czerwony ekran
  nie jest atakiem (bot nie zakłada tarczy, w sobotę też nie). Drugie kliknięcie wyłącza pauzę.
- **Więcej ▾** — oczy (kalibracja), nagrywanie (pokaż botowi, jak coś zrobić), folder diagnostyki.

## Zadania z nagrań (nowe nagrody bez programowania)

1. Więcej ▾ → **Nagrywanie**. Zacznij na bazie i zrób w grze to, co bot ma powtarzać
   (np. odbiór codziennych misji, darmowy rekrut). Zakończ nagrywanie.
2. **Dodaj…** pod planem → wybierz folder `diagnostics\record_…` → nazwa → co ile godzin (24 = raz dziennie).
3. Bot powtarza kliknięcia po kolei. Przy każdym kroku szuka miejsca kliknięcia na trzy sposoby:
   - ten sam fragment ekranu co na nagraniu (porównuje tylko okolicę kliknięcia, szuka też trochę obok —
     inne liczby czy baner gdzie indziej nie przeszkadzają, przesunięty przycisk znajdzie);
   - jeśli obrazek się zmienił (inna nagroda, inna ikonka), a przy kliknięciu był napis („Claim”, „Free”,
     „Collect”…) — klika ten napis tam, gdzie jest teraz (liczby się nie liczą, bo się zmieniają);
   - jeśli coś zasłania (okienko nagrody) — raz je zamyka i szuka dalej.
   Jeśli po 10 s nic się nie zgadza — przerywa, nic nie klika na ślepo, zapisuje zrzut w `diagnostics/routine_…`.
4. Nigdy nie kliknie, gdy obok jest Purchase / Buy / Use / Delete / Worth US$ itp. Nagrania z takim
   przyciskiem nie da się dodać.

Wł./wył. — zadanie zostaje, ale bot go nie robi. **Teraz** — powtórz od razu (gdy puścisz myszkę).

## Jak pracuje

- Po starcie i po każdym nowym dniu gry (reset 00:00 czasu gry = 03:00 w Polsce) robi od razu
  wszystko, co otwarte: eventy → bounty → trucki → zbieranie → prezenty → poczta → datki.
- Potem wraca do zadań co jakiś czas: eventy 15 min (tylko gdy coś zostało), trucki 1 h, bounty 2 h,
  zbieranie 30 min, datki 3 h, prezenty i poczta 4 h, pomoc sojusznikom 2 min.
- Rusza myszą tylko, gdy nie używasz myszki/klawiatury (domyślnie 20 s). Ruszysz myszą — przerywa.
- Okno gry po restarcie się powiększa: po 30 s bot sam przywraca 1280×720.
- Gdy utknie na nieznanym ekranie, po minucie wraca do bazy (zrzut w `diagnostics/stuck_…`);
  przy „Connection error” klika Reconnect.
- Oddział 1 prowadzi rajdy i Furylorda: zbiera dopiero, gdy dzisiejsze rajdy i Furylord są zrobione
  (można wyłączyć w ustawieniach).

## Zasady (wbudowane)

- Stanu **772** nigdy nie plądruje. Podczas SvS — tylko stan wroga z ustawień.
- Plądrowanie trucków i bounty nie zdejmuje tarczy; bot nikogo nie atakuje ani nie skautuje.
- Nie kupuje za diamenty (wyjątek z PEvy: odświeżanie bounty w złote dni, maks. 10 dziennie).
  Datki tylko za Zent. Sklep VIP: tylko darmowe i za Zent (do 2 paliw).
- Nie używa przedmiotów oprócz tarczy 8h. Tarcza: w sobotę cały dzień od resetu i/lub przy ataku
  (czerwony ekran) — nigdy nowa, gdy stara jeszcze trwa.
- Trucki w złote dni (środa, sobota) odświeżane do rangi S.
- Działa tylko na zweryfikowanym oknie gry z boksu PEva (Sandboxie + Survival.exe + PID + HWND).
- Wszystko (zrzuty, dzienniki, nagrania) zostaje lokalnie w `diagnostics/`.

## Pliki

- `farm/` — panel (`app.py`), plan dnia (`plan.py`), zadania (`runner.py`), ustawienia (`settings.py`),
  zadania z nagrań (`replay.py`).
- `peva/` — oczy, okno sandboxa i ręce przeniesione z PEvy (bez mózgu i czatu).
- `farm_settings.json` — ustawienia z panelu; `peva_rules.json` — to samo dla rąk (SvS, tarcza).
- `farm_state.json` — liczniki bieżącego dnia gry.
- `docs/liczniki/` — gdzie gra pisze, ile czego zostało.
- `tech/` — statystyki techów farmy (`stats.json`, z Stat Overview) i obliczenia czasów (`calc.py`): czas budowy = baza / (1 + przyspieszenie); przyspieszenie mierzone z okna gry (Duration vs czas na przycisku), bez pomiaru — sam tech.
- Testy: `python -m unittest discover -s tests -t .`

## Udostępnianie (git)

Nie wysyłaj obecnego `.git` (pierwszy commit „Stan przed porządkami” i punkty kontrolne edytora mogą mieć logi
i eksporty bazy gry). Zrób czystą kopię i nowe repozytorium:

```
venv\Scripts\python.exe tools\export_public.py D:\projekty\farmLastZ_public
```

Skrypt kopiuje tylko kod, testy i dokumentację (lista dozwolonych), pomija `diagnostics\`, `badania\`, kopie bazy,
czaty, CSV, ustawienia i stan; plik z tokenem nie przejdzie.
