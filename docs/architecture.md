# Alkalmazásarchitektúra

```
frontend/ (ES-modulok, build nélkül)        backend/
  app.js      router, session, navigáció      app.py         FastAPI app, induláskor migráció + seed
  api.js      fetch + CSRF                     config.py      környezeti beállítások, hálózati kitettség ellenőrzése
  ui.js       escape-elő sablon, űrlapok        security.py    PBKDF2, session, CSRF, szerepkörök, aktív státusz
  views.js    útvonaltábla                      errors.py      magyar hibaválaszok
  views/*.js  képernyők                         db.py, models.py, migrate.py, seed.py
                                                api/           HTTP réteg (vékony)
                                                services/      üzleti logika (HTTP-független, unit-tesztelhető)
```

## Rétegek
- **api/** – validáció (Pydantic), jogosultság (`Auth`/`Manager`/`Admin` függőségek), tranzakció (kérésenként egy, a válasz előtt commitolva), audit, értesítés.
- **services/** – tiszta üzleti logika:
  - `calendar` – munkanapok, magyar ünnepek, áthelyezett napok, műszakidőablakok (éjfél/hónap/év határ).
  - `competency` – hierarchia, öröklés, kivételek (`effective = grants ∪ alacsonyabb szintek − kivételek`).
  - `staffing` – min/max feloldás: dátum > ünnep > időszak > hét napja > műszaktípus > pozíció alapérték.
  - `settings` – verziózott szabályok és súlyok sémával.
  - `context` – `PlanningContext`: a hónap és ±7 nap környezete (előző hónap műszakjai a hónaphatár-szabályokhoz), távollétek, igények, munkaidőkeretek.
  - `rules` – **Rule Engine**: egy közös motor validálja a kézi módosítást, a generált javaslatot, a műszakátadást és a publikálást.
  - `scheduler` – CP-SAT modell (lásd lent), diagnosztika, megvalósíthatósági ellenőrzés.
  - `hours` – munkaidőkeret-elszámolás (tervezett, ledolgozott, jóváírt, túlóra, fennmaradó, áthozat).
  - `versions`, `reports` – pillanatképek/diff, dashboard-mutatók, Excel/PDF.

## Optimalizáló motor (CP-SAT)
- Döntési változó: `x[dolgozó, nap, műszak, pozíció]`, csak jogosult kombinációkra (aktív, kompetens, nincs jóváhagyott távollét, a műszak a részlegen engedélyezett).
- Kemény korlátok: napi legfeljebb egy műszak, pihenőidő/éjszaka→nappal (az előző hónap műszakjait is figyelembe véve), max. egymást követő nap, pozíció maximum, órakeret + vállalt túlóra felső határ, zárolt műszakok rögzítve, műszakvezető egyszerre egy pozíción.
- A minimumlétszám *puha* (hiányváltozó), így mindig van diagnosztizálható részmegoldás.
- **1. fázis:** az összes hiány minimalizálása. **2. fázis:** a hiány nem nőhet; súlyozott cél (órakeret, preferenciák, blokkhossz, éjszakai/hétvégi méltányosság, túlóra, feltöltés a maximumig), az 1. fázis megoldásával hintelve.
- Állapotok: `complete_optimal`, `complete`, `incomplete_proven` (az 1. fázis bizonyította, hogy a hiány elkerülhetetlen), `incomplete_timeout`, `infeasible` (pl. zárolt műszakok ellentmondása), `no_solution`, `error`. Csak a teljes futás publikálható normál módon.
- A futás háttérszálon megy; reprodukálható (véletlenmag, munkaszálak, szabály- és súlyverzió rögzítve).

## Munkafolyamat
tervezet → (generálás / kézi szerkesztés, minden módosítás szerveroldalon validálva) → **jóváhagyás** (szabálysértés és hiány nélkül; hiány csak adminisztrátori indoklással) → **publikálás** (órakeret-egyenlegek rögzítése, verzió, értesítés). Publikált hónapban a változás csak jóváhagyott **műszakátadással** vagy vezetői átosztással lehetséges, mindkettő tranzakcióban, új verzióval és auditnaplóval.

## Biztonság
- Localhost az alapértelmezett; nem-localhost cím csak egyedi (≥ 12 karakteres) `DEMO_PASSWORD` mellett indul, és alapjelszóval seedelt DB-t nem tesz ki hálózatra.
- Session cookie (HttpOnly, SameSite=Strict), CSRF token, szerveroldali szerepkör-ellenőrzés minden végponton; inaktív felhasználó/munkavállaló nem jelentkezhet be, munkamenetei törlődnek, és minden kérésnél ellenőrzött.
- Értékelés: a dolgozó csak a saját önértékelését és a vele kifejezetten megosztott vezetői értékelést látja.
- Repóban nincs titok vagy valós személyes adat; `data/`, `.env`, `*.sqlite*` gitignore-olva.

## Bővíthetőség
Az `Institution → Department → Section → Position` hierarchia több osztályt/intézményt is leír; a jelenlegi API egy osztályt kezel (az első `Department`). Több osztályhoz a lekérdezéseket osztály szerint kell szűrni és a szerepköröket osztályhoz kötni.
