# Beosztáskezelő – fejlesztői prototípus

A megrendelő által megadott referencia alapján, saját forráskóddal újraépített magyar nyelvű felület. Nem az eredeti rendszer, és nincs összekötve vele.

## Indítás

A repó gyökeréből:

```bash
python3 -m http.server 8000
```

Nyisd meg a http://localhost:8000 címet.

## Első ütem

- Nyitóoldal három belépési/jelentkezési lehetőséggel.
- E-mailes belépés és jelszó-helyreállítás vizuális prototípusa.
- Gyakorlati jelentkezés felületi prototípusa, dinamikusan bővíthető hónapintervallumokkal.
- A hitelesítés, beküldés és mentés szándékosan nincs engedélyezve. A személyes adatmezők letiltottak. Kizárólag helyi fejlesztői előnézet.
- Nincsenek átvett logók, eredeti JavaScript-csomagok, valós adatok vagy titkok a nyilvános repositoryban.

## Következő ütem

Ügyfél által jóváhagyott arculati fájlok, jogosult tesztkörnyezet és a belső felület dokumentációja; saját backend, adatmodell, szerepkörök, Microsoft Entra ID integráció és tesztelés. Éles adatkezelés csak külön biztonsági és adatvédelmi ellenőrzés után.
