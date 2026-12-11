# Flight Deal Radar

Privates Radar für die günstigsten Flüge nach Südostasien (2 Personen, September 2027, 10–18 Tage).

- **Webseite:** GitHub Pages (`docs/`), passwortgeschützt. Alle Daten liegen nur verschlüsselt im Repository (AES-256-GCM, Schlüssel aus eurem Passwort).
- **Suche:** GitHub Actions (`.github/workflows/search.yml`) prüft alle 3 Stunden, ob laut Einstellung eine Suche fällig ist (Standard: 1× täglich), auch wenn kein Browser offen ist. „Jetzt suchen“ startet denselben Lauf sofort.
- **Datenquellen (echt, keine erfundenen Preise):**
  - Aviasales Data API über Travelpayouts – kostenlos, zwischengespeicherte Preise echter Suchen.
  - Google Flights über SerpApi – Live-Preise, Free-Plan 250 Abfragen/Monat (das Radar hält sich an ein einstellbares Budget).
  - Nicht abgefragt (keine API für Privatleute): Skyscanner, Kayak, Momondo, Kiwi, ITA Matrix. Jede Karte hat fertige Prüflinks.

## Einrichtung (einmalig)

1. **Secrets anlegen:** Repository → Settings → Secrets and variables → Actions → *New repository secret*
   - `APP_PASSWORD` – euer gemeinsames Passwort für die Webseite
   - `TRAVELPAYOUTS_TOKEN` – Travelpayouts → Profil → API token
   - `SERPAPI_KEY` – serpapi.com → Dashboard → Your Private API Key
   - optional `NTFY_TOPIC` – ein geheimer Name für Push-Nachrichten über die ntfy-App
2. **Pages einschalten:** Settings → Pages → Source: *GitHub Actions*.
3. **Ersten Lauf starten:** Actions → *Flugsuche* → *Run workflow*.
4. **„Jetzt suchen“ freischalten:** github.com → Settings → Developer settings → Fine-grained tokens → *Generate new token*, nur dieses Repository, Rechte *Actions: Read and write* und *Contents: Read and write*. Das Token auf der Webseite unter Einstellungen eintragen; es wird mit dem Passwort verschlüsselt gespeichert.

Deal-Alarme kommen als GitHub-Issue (GitHub schickt dazu eine E-Mail) und optional per ntfy-Push.

## Aufbau

```
radar/sources/   Flugquellen (je Quelle eine Datei, neue Quellen hier ergänzen)
radar/search.py  Suchplanung: Flughäfen im Umkreis, flexible Daten, Open Jaw, getrennte Tickets, Live-Prüfung
radar/analysis.py Deal-Score, Preisverlauf, Auswertungen
radar/run.py     Ein Suchlauf: lesen, suchen, bewerten, verschlüsselt speichern, benachrichtigen
docs/            Webseite (statisch, entschlüsselt im Browser)
tests/           Offline-Tests mit nachgebauten API-Antworten
```
