# Beosztáskezelő v0.2 – sürgősségi osztály (tesztkörnyezet)

Magyar nyelvű webalkalmazás egy **fiktív** sürgősségi osztály havi munkarendjének tervezésére, ellenőrzésére és automatikus generálására (Google OR-Tools CP-SAT).
**Kizárólag kitalált adatokkal működő tesztkörnyezet.** Éles egészségügyi használat előtt az üzleti logika, a munkajogi szabályok, az intézményi minimumfeltételek és az információbiztonság validálása szükséges.

| Komponens | Technológia |
|---|---|
| Backend | Python 3.12+, FastAPI, SQLAlchemy 2, Alembic |
| Adatbázis | SQLite (PostgreSQL-re átállítható: `DATABASE_URL`) |
| Optimalizálás | Google OR-Tools CP-SAT |
| Frontend | Build nélküli ES-modulos SPA (`frontend/`) |
| Riport | openpyxl (Excel), reportlab (PDF) |
| Teszt | pytest (ideiglenes SQLite) + Playwright böngészős ellenőrzés |

## Indítás

### Bash
```bash
./scripts/run.sh                       # első indításkor .venv + függőségek; http://127.0.0.1:8000
```
Az első indítás lefuttatja a migrációkat és létrehozza a fiktív osztályt és a 95 munkavállalót (`data/demo.sqlite3`).
Kézi telepítés: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1`.

Adatbázis újralétrehozása: `.venv/bin/python -m scripts.seed_fake --reset [--demo-activity]`
(a `--demo-activity` a teljes fiktív tesztforgatókönyvet is lejátssza, ~2–3 perc – lásd lent).

### Docker
```bash
docker compose up --build              # csak 127.0.0.1:8000-en érhető el
```
Hálózati elérés: `.env` fájlban (minta: `.env.example`) `BIND_ADDR=0.0.0.0` **és** egyedi, legalább 12 karakteres `DEMO_PASSWORD`. Ezek nélkül az alkalmazás nem indul el nem-localhost címen, és az alapjelszóval létrehozott adatbázist sem hajlandó hálózatra kitenni.

## Tesztfiókok
Jelszó helyi futtatásnál: `Helyi-demo-2026!` (vagy a megadott `DEMO_PASSWORD`).

| Fiók | Szerepkör |
|---|---|
| `admin` | adminisztrátor (teljes konfiguráció, fiókok, auditnapló) |
| `vezeto` | vezető: beosztás szerkesztése, generálás, jóváhagyás, publikálás, kérelmek |
| `dolgozo` (= `dolgozo001`), `dolgozo001`–`dolgozo095` | dolgozó: saját beosztás, igénynaptár, kérelmek, műszakpiac |
| `vezeto2`, `dolgozo096` | csak a `--demo-activity` forgatókönyv után: második vezető, új belépő |

### Tesztforgatókönyv (`--demo-activity`)
A [scripts/demo_scenario.py](scripts/demo_scenario.py) a valódi API-n keresztül, a megfelelő szerepkörrel bejelentkezve hozza létre az adatokat (validáció, értesítések, audit, verziók, órakeret-egyenlegek ugyanúgy keletkeznek, mint kézi használatnál). A hónapok a mai naphoz igazodnak:

| Hónap | Állapot | Mit lehet rajta kipróbálni |
|---|---|---|
| előző | publikált | jóváhagyott/elutasított/visszavont távollétek, befagyasztott órakeret → áthozat, értékelések |
| aktuális | publikált | igénynaptár-adatok, zárolt műszakok, műszakpiac (nyitott felajánlások – egyet a `dolgozo` át is vehet, a többi kompetencia miatt elutasul), átadás jóváhagyásra vár / jóváhagyva / elutasítva, csere minden állapotban, vezetői átosztás, műszakkal ütköző függő szabadság (jóváhagyása hibát ad), inaktivált dolgozó jövőbeli műszakokkal |
| következő | tervezet, nyitott igényleadás | igények minden állapotban (véglegesítve / minimum alatt / mindent vállal / semmi), kérelmek minden típusban és állapotban, egyéni órakeret, létszám-felülírások, áthelyezett nap, két generálási futás (egy alkalmazva), kézi mentés és módosítás – jóváhagyható és publikálható |
| azutáni | üres | igényleadás és generálás a nulláról |

Különleges fiókok: `dolgozo` – a mai napig megtekintett naptár után módosult műszak, elfogadásra váró bejövő és saját kimenő csere, olvasatlan értesítések, félkész (nem véglegesített) igények a következő hónapra; `dolgozo002` – véglegesített igények; `dolgozo096` – új, 50%-os belépő; `vezeto2` – második vezető; `regi.fiok` és az inaktivált dolgozó fiókja – belépés elutasítva. A futás végén a szkript kiírja, kik kaptak egyedi beállítást (egyéni keret, túlóratiltás, kompetencia-kivétel).

## Fő funkciók
- **Szervezet:** részlegek, pozíciók (összevont egységek, pl. F/6+F/ül), min/max létszám (18/29 fő műszakonként), eltérő létszámszabályok dátumra, ünnepnapra, időszakra, a hét napjára, műszaktípusra.
- **Kompetenciák:** Járó < Fekvő < Őrző < Sokktalanító hierarchia (szerkeszthető), dolgozónkénti kivételek; Triázs és Műszakvezető önálló (egy műszakvezető egyszerre egy pozíción).
- **Szabálymotor** (hard/soft, verziózott): max. 6 egymást követő nap, preferált 3, 11 óra pihenő, éjszaka után nem nappal, nincs átfedés; hónaphatáron is ellenőriz.
- **Munkaidőkeret:** munkanap × 8 óra × arány, ünnep/áthelyezett nap, jóváírt távollét, áthozott egyenleg; túlóra csak dolgozói vállalás és engedély esetén.
- **Igénynaptár (v0.3):** naponta több (akár ütköző) műszak jelölhető; szabadnap/szabadság az adott naptári napot érintő összes műszakot tiltja (az előző napról átnyúló éjszakát is), az ütköző jelölések automatikusan törlődnek; óraszámláló (kötelező = keret × szorzó, alapból 1,5 – Munkarendi szabályok), véglegesítés csak a minimum felett; „Mindegyik műszakot vállalom” / „Mindet törlöm”; túlóra 12 óra többszöröse.
- **Dolgozói naptár (v0.3):** heti (alap) és havi nézet, saját/teljes beosztás (tervezetnél csak a saját), mai nap és „legutóbbi megtekintés óta módosult” kiemelés, színkódolt műszakok/távollétek, műszakrészletek kollégákkal, kétoldalú műszakcsere (kolléga elfogadja → vezető jóváhagyja), Google Naptár link és .ics (Apple) export; mobilon időrendi kártyák.
- **CP-SAT generálás:** kétfázisú (1. létszámhiány minimalizálása, 2. súlyozott cél), zárolt műszakok megtartása, diagnosztika hiány esetén, időkorlát, véletlenmag, „bizonyítottan hiányos” vs. „időkorlát miatt hiányos” megkülönböztetés.
- **Szerkesztő:** havi/heti/napi és pozíciónkénti nézet, drag-and-drop, szerveroldali validáció, zárolás, verziók és visszaállítás, jóváhagyás → publikálás.
- **Műszakátadás publikált hónapban:** felajánlás → átvétel → vezetői jóváhagyás (ellenőrzés, tranzakció, új verzió, audit).
- **Dashboard és export:** lefedettség, hiány, szabálysértés, preferenciák, órakeret, túlóra, éjszakai/hétvégi eloszlás, Excel és PDF.

## Konfiguráció
| Változó | Alapérték | Jelentés |
|---|---|---|
| `BIND_ADDR` | `127.0.0.1` | hallgatott/publikált cím; nem-localhost esetén egyedi jelszó kötelező |
| `DEMO_PASSWORD` | – | a seedelt fiókok jelszava (min. 12 karakter hálózati módban) |
| `BEOSZTAS_DB` / `DATABASE_URL` | `data/demo.sqlite3` | adatbázis |
| `COOKIE_SECURE` | `0` | `1` HTTPS mögött |
| `PBKDF2_ITERATIONS` | 310000 | jelszóhash iterációk (tesztekben kisebb) |

Az üzleti szabályok, súlyok, létszámok, kompetenciák a felületen (Adminisztráció menü) módosíthatók, forráskód-módosítás nélkül.

## Tesztek
```bash
.venv/bin/python -m pytest -m "not slow"   # ~1,5 perc
.venv/bin/python -m pytest -m slow         # 95 fős teljes havi generálás (~45 mp)
```

## Dokumentáció
- [docs/architecture.md](docs/architecture.md) – architektúra
- [docs/database.md](docs/database.md) – adatbázis
- [docs/api.md](docs/api.md) – API (élő Swagger: `/docs`)
- [docs/test-report.md](docs/test-report.md) – tesztjelentés, ismert korlátok, feltételezések
