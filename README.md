# Beosztáskezelő – önálló tesztkörnyezet (v0.1)

Új, magyar nyelvű beosztáskezelő alkalmazás, független backenddel és modern reszponzív felülettel. Az összes kezdeti rekord szintetikus. Nem csatlakozik külső intézményi rendszerhez, nem tartalmaz eredeti kódot, HAR-fájlt, valós munkatársi adatot vagy arculati elemeket.

## Helyi indítás (Windows PowerShell)

```powershell
git clone https://github.com/CVTPRN/beosztaskezelo.git
cd beosztaskezelo
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

Linux/macOS: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000`.

- UI: http://127.0.0.1:8000
- Interaktív API dokumentáció: http://127.0.0.1:8000/docs
- Health: http://127.0.0.1:8000/api/health

A SQLite adatbázis automatikusan készül: `data/demo.sqlite3`. Első indításkor két **helyi, szintetikus tesztfiók** jön létre: `admin` és `dolgozo`; tesztjelszó mindkettőhöz: `Helyi-demo-2026!`. Saját tesztjelszó megadható a DEMO_PASSWORD környezeti változóval az adatbázis első létrehozása előtt. A BEOSZTAS_DB változóval másik fájl választható. A két fiók az eredeti alkalmazástól független, csak a helyi demonstrációhoz használható.

### Fiktív tesztadatok (100 munkatárs)

```powershell
.\.venv\Scripts\python.exe -m scripts.seed_fake            # hozzáadja a meglévő adatbázishoz
.\.venv\Scripts\python.exe -m scripts.seed_fake --reset    # törli az adatbázist és újratölti
```

Véletlenszerűen generált, kitalált nevek és adatok: munkatársak, kompetenciák, előző havi (publikált) és aktuális havi (tervezet) beosztás, kérelmek, felajánlások, preferenciák, értékelések, értesítések, eszközök, dokumentumok. A beosztás az alkalmazás saját szabályellenőrzésén megy át. Belépési fiókok: `dolgozo001` … `dolgozo100`, ugyanazzal a tesztjelszóval. Opciók: `--count`, `--seed`, `--no-accounts`.

## Funkciók

- Havi rácsos beosztás; napi, éjszakai, rövid műszak; hozzáadás, törlés, publikálás, zárolás, határidő.
- Munkatársak, órakeret, aktív/inaktív státusz, pozíciók, kompetenciák és kapacitások.
- Szerveroldali ellenőrzés: egy műszak/nap, kompetencia, kapacitás, havi órakeret, jóváhagyott távollét, egyszerű éjszakai pihenőszabály.
- Egyszerű opcionális tervezetgenerátor a megadott pozícióra, időszakra és létszámra; előnézet és hiánylista.
- Szabadnap, távollét, betegség, műszakigény, túlóra, csereigény, ötlet: létrehozás, elbírálás (kategóriától függően), visszavonás.
- Felajánlás és műszakátvétel tervezetben, tranzakcióval és ütközésvizsgálattal. A csereigény rögzítése működik, kétoldalú csere/jóváhagyási workflow még nincs kész.
- Túlórapreferencia; dokumentumverziózás és tudomásulvétel; eszközök állapota; egyszerű önértékelés/admin értékelés; értesítések; auditnapló.
- Két szerepkör, jelszóhash, adatbázisos munkamenet, CSRF-token, szerveroldali admin ellenőrzés.

## Teszt

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Korlátok és következő lépések

A demo nem egy az egyben az eredeti termék. Nem tartalmaz valós klinikai szabályokat, munkaügyi megfelelőség-ellenőrzést, egyetemi SSO-t, éles felhasználó-kezelést, teljes többirányú cserefolyamatot, teljes értékelési ciklust, betegkísérő-specifikus jogosultságokat, integrációkat, e-mailküldést vagy éles optimalizálót. Az egyszerű tesztgenerátor nem garantálja az intézményi lefedettséget és biztonságot. A szerepkörök és adatmodell saját tervezésűek; ügyfélvalidáció szükséges.

Kizárólag helyi, nem éles környezetben, 127.0.0.1 címen futtasd. Ismert demójelszó, központi hitelesítés, éles jogosultsági és adatvédelmi audit, TLS, biztonsági mentés, monitoring, rate limit és további biztonsági tesztek hiánya miatt nem publikálható éles szolgáltatásként. Az SQLite fájlt és a nyers HAR-fájlokat a Git kizárja; soha ne importálj valós munkatársi adatot ebbe a demóba.

## Architektúra

- `backend/app.py`: FastAPI REST, SQLite sémák, validáció, munkamenetek és üzleti logika
- `frontend/`: build nélküli ES modulok, valódi API-hívásokkal
  - `app.js` – munkamenet, hash-alapú útvonalak (`#/beosztas?honap=2026-12`), menü és számjelvények
  - `views.js` – oldalak, műveletek, 404/403/hiba- és „fejlesztés alatt” képernyők
  - `ui.js` – biztonságos (escape-elő) sablonozás, formázás, értesítések, dialógusok
  - `api.js` – API-kliens, CSRF, magyar hibaüzenetek, lejárt munkamenet kezelése
  - `error.html` – szerveroldali hibaoldal (pl. ismeretlen cím → 404)
- Hibakezelés: az API minden hibát magyar `detail` üzenettel ad vissza; a 422-es válasz mezőnkénti `errors` listát is tartalmaz, az 500-as válasz naplózott hibaazonosítót.
- `tests/`: ideiglenes SQLite adatbázison futó API integrációs tesztek
- `data/`: helyben létrejövő, Gitből kizárt adatbázis

A korábbi statikus prototípus a Git historyban megmaradt.
