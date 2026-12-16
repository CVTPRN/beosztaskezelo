# Tesztjelentés – v0.2

Futtatás: 2026-12-16, Python 3.14, OR-Tools 9.15, SQLite. Minden teszt saját ideiglenes SQLite-másolaton fut (`tests/conftest.py`), a fejlesztői adatbázist nem érinti.

| Készlet | Tesztek | Eredmény |
|---|---|---|
| `test_legacy_flows.py` – a v0.1 eredeti forgatókönyvei az új API-n | 10 | ✅ |
| `test_rules_and_competencies.py` – hierarchia, kivételek, konfigurálható hierarchia, műszakvezető, összevont pozíció, létszám-felülírások, pihenőidő / éjszaka→nappal, egymást követő napok hónaphatáron, hónaphatáron átnyúló éjszaka, részmunkaidő + túlóra, távollét-jóváírás, inaktív dolgozó, zárolt műszak, szabályverziózás | 15 | ✅ |
| `test_security.py` – inaktív belépés és munkamenet-érvénytelenítés, kérésenkénti aktív-ellenőrzés, fiókok, szerepkörök, CSRF, jelszócsere, hálózati kitettség, értékelés-láthatóság | 8 | ✅ |
| `test_scheduler.py` – 95 fős teljes havi generálás (`slow`), diagnosztizált hiányos futás, bizonyítottan megoldhatatlan triázs, zárolt műszakok megtartása, publikált hónap tiltása, súlyok, megvalósíthatóság | 7 | ✅ |
| `test_handover_wishes_reports.py` – átadás publikált hónapban vezetői jóváhagyással, átvevő validálása + átosztás, igényhatáridő és szabadság-szinkron, riportok / exportok, verziók / visszaállítás | 5 | ✅ |
| `test_migrations.py` – upgrade/downgrade, séma = ORM (üres diff), v0.1 DB félretétele | 2 | ✅ |
| **Összesen** | **47** | **47 sikeres** (`not slow`: 46 ≈ 93 mp; `slow`: 1 ≈ 46 mp) |

### 95 fős generálás (2027. január, 60 mp)
Állapot `complete`, 0 létszámhiány, 0 kötelező és 0 ajánlás-sértés, 1199 műszak, keret-eltérés −4…+4 óra, 0 túlóra, éjszakák dolgozónként 2–9; modellépítés 1,2 mp, 60 946 döntési változó. 30 mp-es korláttal is teljes megoldás született (az 1. fázis időkeretét 40%-ról 60%-ra emeltük; korábban terhelt gépen 30 mp alatt 6 fő-műszak hiány maradt, helyesen `incomplete_timeout` állapottal és diagnosztikával).

### Böngészős (end-to-end) ellenőrzés – Playwright, headless Chromium
Kézzel futtatott forgatókönyvek valódi szerveren (`scripts/ui_smoke.py`; nem része a pytest-készletnek, mert Playwrightot és böngészőt igényel):
- Mind a 27 útvonal betöltése `admin`, `vezeto`, `dolgozo` szerepkörrel: 0 konzolhiba, 0 hibaoldal; a menü szerepkörönként helyes.
- Vezető: generálás a felületről → alkalmazás (1199 műszak, v2) → drag-and-drop áthelyezés, amelyet a szerver kompetenciahiány miatt helyesen elutasított → napi és pozíciónézet → dashboard 100% lefedettség.
- Jóváhagyás → publikálás → dolgozói felajánlás a Műszakpiacon → kolléga átvétele („jóváhagyásra vár”) → vezetői jóváhagyás a Kérelmekben: a műszak átkerült, a hónap publikált maradt, új verzió (v5) és auditbejegyzések keletkeztek.

## Ismert korlátok
- A műszakidők nem kezelik a nyári időszámítás-váltást (12 órás falióra-műszakként számolunk).
- Az ünnepnapok és áthelyezett munkanapok tesztalapértékek; a valós naptárt évente az intézménynek kell ellenőriznie.
- Kétoldalú műszakcsere nincs: a csereigény rögzíthető, a rendezés vezetői átosztással történik.
- Az `INFEASIBLE` állapot a puha minimumlétszám miatt ritka (főleg ellentmondó zárolt műszakoknál fordul elő); a hiányt a diagnosztika jelzi.
- Egyetlen osztályt kezel az API (a modell több osztályra/intézményre bővíthető).
- A böngészős E2E nincs a CI-képes pytest-készletben. Docker-image buildet ebben a környezetben nem futtattunk; a `docker compose config` érvényes.
- Valós idejű többfelhasználós szerkesztés nincs (az utolsó mentés érvényes; minden mentést a szerver újravalidál).

## Feltételezések
- A munkarendi értékek (6/3 nap, 11 óra pihenő, 8 órás napi alap, 48 óra túlóra-plafon, 6 óra kerekítési tűrés, ±24 óra áthozat) megrendelői tesztbeállítások, nem munkajogilag validált értékek.
- A jóváhagyott szabadság, betegszabadság és egyéb távollét jóváírt óra; a szabadnap nem jóváírt, de jóváhagyva kötelező korlát.
- A 12 órás műszakok miatti keret-eltérés a tűrésen belül nem túlóra, hanem áthozott egyenleg.
- Egy dolgozó naponta legfeljebb egy műszakot vállalhat.
- Minden adat fiktív; a felhasználónevek és nevek generáltak.
