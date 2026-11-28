# Where did I spend my yesterday's time?

If you don't remember where you have been yesterday and how much time you spent where – just take a look at your printer's output tray.

Home-Assistant-Add-on, das jeden Morgen eine Statusseite über den Vortag als PDF erstellt, ausdruckt und per E-Mail verschickt.

| Add-on | Beschreibung |
|---|---|
| [Helper Exporter](helper_exporter_addon/) | Exportiert input_number, input_text, input_boolean, input_datetime aus .storage nach YAML |
| [Statusbericht](statusbericht/) | Aufenthaltsorte der Bewohner als Zeitstrahl, Top-3-Orte mit Dauer – Druck per IPP/CUPS und E-Mail |
| [Medikamente](medikamente/) | Medikamentenpläne für mehrere Personen mit eskalierenden Erinnerungen (Push, kritisch, Durchsage, Anruf, WhatsApp, Kontakte), Vorrat, On/Off-Tagebuch, Medikationsplan und Arztbericht – anzeigen, drucken, mailen |

## Installation

Einstellungen → Add-ons → Add-on Store → ⋮ → Repositories → hinzufügen:

```
https://github.com/PWolters/ha-addons
```

Danach erscheinen **Statusbericht** und **Medikamente** im Add-on Store. Details zur Konfiguration in [statusbericht/DOCS.md](statusbericht/DOCS.md) und [medikamente/DOCS.md](medikamente/DOCS.md).
