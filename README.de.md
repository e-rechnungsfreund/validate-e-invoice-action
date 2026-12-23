# E-Rechnung prüfen (GitHub Action)

[English](README.md)

Prüft ZUGFeRD-, Factur-X- und XRechnung-Dateien (EN 16931, XML oder PDF mit eingebettetem XML) im Workflow. Hilfreich,
wenn Sie E-Rechnungen selbst erzeugen, z. B. mit horstoeko/zugferd, Mustang, node-zugferd oder drafthorse, und jede
Änderung gegen die offiziellen Regeln prüfen wollen.

Jede Datei geht an die öffentliche API von E-Rechnungsfreund (`POST /api/v1/validate/`). Der Schritt schreibt eine
Job-Zusammenfassung mit einer Tabelle je Datei: Regel-ID (verlinkt auf die Prüfregel-Seite mit Erklärung),
Schweregrad und Meldung. Die Meldungen erscheinen zusätzlich als Anmerkungen an der Datei. Es sind die
Originaltexte der Prüfer, je nach Regel auf Deutsch oder Englisch.

## Verwendung

```yaml
name: Validate e-invoices

on:
  push:
  pull_request:

permissions:
  contents: read

jobs:
  validate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      # Optional: die Rechnungen vorher erzeugen, z. B. mit den Tests Ihrer ZUGFeRD-Bibliothek.
      - uses: e-rechnungsfreund/validate-e-invoice-action@v1
        with:
          files: |
            invoices/**/*.xml
            invoices/**/*.pdf
          api-key: ${{ secrets.E_INVOICE_API_KEY }}
          fail-on: error
          language: de
```

1. Im Konto auf [www.e-rechnungsfreund.de](https://www.e-rechnungsfreund.de/de/?mtm_campaign=entwickler-github-action) einen API-Key anlegen (Konto mit
   API-Zugang). Für CI genügt ein Test-Key (Präfix `erf_test_`): Testprüfungen zählen nicht zum Kontingent des Plans,
   haben aber ein eigenes Tageslimit.
2. Den Key als Repository-Secret `E_INVOICE_API_KEY` hinterlegen (Settings > Secrets and variables > Actions). Den
   Key nie in die Workflow-Datei schreiben.
3. Den Workflow oben als `.github/workflows/validate-e-invoices.yml` anlegen.

Pull Requests aus Forks erhalten keine Secrets; der Schritt bricht dann mit „Input 'api-key' is empty“ ab.

## Eingaben

| Eingabe | Pflicht | Standard | Bedeutung |
|---|---|---|---|
| `files` | ja | – | Pfad oder Glob relativ zum Workspace, eine Angabe je Zeile; `**` schließt Unterordner ein |
| `api-key` | ja | – | API-Key, immer aus einem Secret |
| `base-url` | nein | `https://www.e-rechnungsfreund.de` | Adresse der Anwendung |
| `fail-on` | nein | `error` | `error`: Abbruch, wenn eine Datei ungültig ist; `warning`: auch bei Warnungen |
| `timeout` | nein | `120` | Wartezeit in Sekunden auf das Ergebnis einer Datei (1–600) |
| `max-files` | nein | `100` | Abbruch vor dem Senden, wenn mehr Dateien passen (1–1000) |
| `language` | nein | `en` | Sprache der verlinkten Prüfregel-Seiten: `en` oder `de` |

## Ausgaben

`files` (gesendete Dateien), `invalid` (ungültig oder nicht geprüft), `errors` und `warnings` (Anzahl der Meldungen).

## Ergebnis und Exit-Code

| Fall | Schritt |
|---|---|
| Alle Dateien gültig (oder nur Warnungen bei `fail-on: error`) | erfolgreich |
| Eine Datei ist ungültig oder hat Warnungen bei `fail-on: warning` | schlägt fehl |
| Eine Datei ließ sich nicht prüfen (Zeitüberschreitung, keine Rechnung, Serverfehler) | schlägt fehl, Grund in der Zusammenfassung |
| API-Key abgelehnt, kein API-Zugang, Monatskontingent oder Tageslimit für Test-Keys aufgebraucht | bricht sofort ab, ohne weitere Dateien zu senden, mit verständlicher Meldung in der Zusammenfassung |

Meldet die API ein Rate-Limit, wartet die Action einmal (bis zu 60 Sekunden, wie in `Retry-After` angegeben) und
sendet die Datei erneut.

Jede gesendete Datei zählt als eine Prüfung Ihres Kontos (Live-Key) bzw. zum Tageslimit (Test-Key), außer wenn der maßgebliche Prüfer die Datei nicht prüfen konnte und es kein Gesamturteil gibt (bis zu einer Tagesgrenze je Konto). `max-files`
schützt vor einem Muster, das viel mehr Dateien erfasst als gedacht.

## Voraussetzungen

Gedacht für die GitHub-gehosteten Linux-Runner (`ubuntu-latest`). Nutzt das vorinstallierte Python 3 (ab 3.8), nur
die Standardbibliothek, es wird nichts installiert. Andere Runner brauchen `bash` und Python ab 3.8 als `python` oder
`python3` im `PATH`. Windows-Runner werden nicht unterstützt.

## Daten

Die Dateien gehen zur Prüfung an die Anwendung unter `base-url`. Was mit hochgeladenen Dateien geschieht, beschreibt
die [Datenschutzerklärung](https://www.e-rechnungsfreund.de/de/privacy/?mtm_campaign=entwickler-github-action). Für die
Nutzung der API gelten die [AGB](https://www.e-rechnungsfreund.de/de/terms-and-conditions/?mtm_campaign=entwickler-github-action).

## Lizenz

MIT, siehe [LICENSE.md](LICENSE.md).
