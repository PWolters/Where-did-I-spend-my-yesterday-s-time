# Medikamente

Medikamentenplan mit Einnahme-Erinnerungen, die sich steigern, bis jemand
reagiert. Dazu Vorratszählung, ein On/Off-Tagebuch für die Beweglichkeit und
ein PDF-Bericht für die Ärztin oder den Arzt.

> **Wichtig:** Das Add-on ist eine Erinnerungshilfe, kein Medizinprodukt.
> Es läuft nur, solange Home Assistant läuft. Fällt der Server, das Netz oder
> das Handy aus, kommen keine Erinnerungen. Als Rückfallebene empfiehlt sich
> zusätzlich ein unabhängiger Wecker, z. B. die Medikamente-Funktion in Apple
> Health. Dosis, Zeiten und Abstände zum Essen bestimmt der ärztliche Plan.

## Bedienung

Das Add-on erscheint in der Seitenleiste als **Medikamente** und ist so auch
in der Companion-App auf dem iPhone erreichbar. Die Knöpfe sind bewusst groß.

- **Heute** – was jetzt fällig ist (ein Tipp auf **Genommen** bestätigt
  alles Fällige), Beweglichkeit eintragen, Übersicht des Tages, zusätzliche
  Einnahme (Bedarfsdosis) eintragen. Einzelne Einnahmen lassen sich abhaken,
  auslassen oder zurücksetzen.
- **Tagebuch** – die Einträge der letzten 7 Tage.
- **Vorrat** – Medikamente anlegen: Name, Stärke, Einheit, Vorrat,
  Packungsgröße, Abstände zum Essen und Hinweis. **+1 Packung** nach dem
  Einkauf, **Vorrat zählen** zum Korrigieren.
- **Plan** – Einnahmezeiten mit Menge (auch ½ oder ¼) und Wochentagen.
- **Bericht** – PDF für einen Zeitraum, außerdem jede Erinnerungsstufe zum
  Testen.
- **Einstellen** – aus Listen deines Home Assistant wählen: an welches Handy
  die Erinnerungen gehen, deine Person, Sprachausgabe, Lautsprecher (Sonos
  zuerst, erkannt an der Sonos-Integration oder am Label „SONOS“) und die
  Kontakte. Gilt sofort, ohne Neustart.

## Erinnerung und Eskalation

Jede Einnahmezeit wird so lange erinnert, bis sie bestätigt, verschoben oder
ausgelassen ist. Die Minuten zählen ab der geplanten Zeit:

| Stufe | Standard | Was passiert |
|---|---|---|
| 1 Erinnerung | sofort | Push mit **Genommen**, **In 10 Min.** und **Auslassen** |
| 2 Kritisch | 10 Min. | Kritischer Push – klingelt auch im Fokus- und Stumm-Modus, auf iPhone und Watch |
| 3 Durchsage | 20 Min. | Ansage über die gewählten Lautsprecher (nur wenn du zu Hause bist) |
| 4 Anruf | 30 Min. | Anruf über ha-sip: „1“ = genommen, „2“ = später |
| 5 Kontakte | 45 Min. | Kritischer Push an die Kontakte, die **für dich bestätigen** können |

Zwischen den Stufen wird der Push alle `wiederholen_minuten` wiederholt.
Nach `verpasst_nach_minuten` wird die Einnahme als **verpasst** eingetragen.
**Später** verschiebt die ganze Kette um `schlummern_minuten`.

Stufen mit `0` Minuten sind ausgeschaltet. Durchsage, Anruf und Kontakte
laufen nur, wenn die nötigen Optionen ausgefüllt sind.

### WhatsApp

Mit der Integration [ha-whatsapp](https://github.com/FaserF/ha-whatsapp)
(`whatsapp.send_message`) kann das Add-on zusätzlich per WhatsApp erinnern.
Eingestellt wird das im Reiter **Einstellen**:

- **Meine Nummer** und **WhatsApp an mich**: gleich mit der ersten oder ab
  der kritischen Erinnerung.
- **Kontakte per WhatsApp**: Name und Nummer; sie bekommen bei der Stufe
  „Kontakte“ eine Nachricht und später Bescheid, ob bestätigt oder verpasst.
- Nummern international eingeben, z. B. `+49171…`.
- Sind mehrere WhatsApp-Konten eingerichtet, wählst du aus, über welches gesendet wird.

Bestätigt wird mit der Antwort **genommen** (auch „erledigt“), verschoben mit
**später**. Ausgewertet werden nur kurze Antworten (bis drei Wörter) von
Nummern, die in den letzten 4 Stunden zu dieser Einnahme erinnert wurden.
Optional lassen sich Knöpfe verwenden – nicht jede WhatsApp-Version zeigt sie,
dann kommt automatisch die normale Nachricht.

Ist die Integration mit deinem eigenen WhatsApp-Konto verknüpft, sind
Nachrichten „an dich selbst“ stumm. Dann WhatsApp besser nur für Kontakte
nutzen oder der Integration eine eigene Nummer geben.

### Abstand zum Essen

Steht beim Medikament „vorher nichts essen“, kommt vorher ein Hinweis
(„Jetzt nichts mehr essen“). Bei „danach nichts essen“ steht der Hinweis in
der Erinnerung, und nach Ablauf der Zeit kommt **Essen wieder möglich**.

### Kritische Hinweise auf dem iPhone

Damit Stufe 2 auch im Stumm-Modus klingelt, muss die Companion-App kritische
Hinweise senden dürfen: iPhone-Einstellungen → Mitteilungen → Home Assistant
→ **Kritische Hinweise** an. Mit **Erinnerungen testen → Kritischer Push**
lässt es sich prüfen.

## Konfiguration

Mitteilungsziel, Person, Sprachausgabe, Lautsprecher und Kontakte werden im
Reiter **Einstellen** der Weboberfläche gewählt. In der Add-on-Konfiguration
stehen die Zeiten und der Anruf:

| Option | Bedeutung |
|---|---|
| `name` | Dein Name für Ansagen, Anrufe und Kontakt-Mitteilungen |
| `vorab_erinnerung` | Hinweis „jetzt nichts mehr essen“ vor der Einnahme |
| `stufe_kritisch_minuten` | Ab wann der Push kritisch wird (0 = nie) |
| `wiederholen_minuten` | Abstand der Wiederholungen (0 = nicht wiederholen) |
| `stufe_durchsage_minuten` | Ab wann angesagt wird (0 = nie) |
| `durchsage_nur_zuhause` | Ansage nur, wenn die gewählte Person zu Hause ist |
| `tts_sprache` | z. B. `de-DE` |
| `stufe_anruf_minuten` | Ab wann angerufen wird (0 = nie) |
| `anruf_modus` | `aus`, `ha_sip` (direkt) oder `skript` (eigenes Skript) |
| `ha_sip_addon` | Slug des ha-sip-Add-ons, meist `c7744bff_ha-sip` |
| `anruf_nummer` | Zielnummer im ha-sip-Format, z. B. `sip:+49171…@dein-anbieter` |
| `anruf_skript` | Bei `skript`: z. B. `script.anruf`. Erhält die Variablen `nachricht`, `prioritaet`, `geplant`, `medikamente` |
| `stufe_kontakte_minuten` | Ab wann Kontakte informiert werden (0 = nie) |
| `verpasst_nach_minuten` | Danach gilt die Einnahme als verpasst |
| `schlummern_minuten` | Dauer von „Später“ |
| `puenktlich_minuten` | Toleranz für „pünktlich“ im Bericht |
| `vorrat_warnung_tage` | Täglicher Hinweis, wenn ein Vorrat nur noch so viele Tage reicht (0 = aus) |
| `vorrat_uhrzeit` | Uhrzeit dieses Hinweises |
| `tagebuch_abfrage_stunden` | Alle x Stunden fragen „Wie geht es dir?“ mit Knöpfen ON/OFF/Überbewegungen (0 = aus) |
| `tagebuch_von`, `tagebuch_bis` | Zeitfenster für diese Abfrage |

## On/Off-Tagebuch

Vier Zustände: **ON** (gut beweglich), **OFF** (unbeweglich), **ON mit
Überbewegungen** (Dyskinesien) und **Schlaf**, jeweils mit optionaler Notiz.
Ein Eintrag gilt bis zum nächsten, höchstens 3 Stunden. Eintragen geht über
die Weboberfläche, über die Knöpfe der Tagebuch-Abfrage und per Automation.

## Bericht für den Arzt

Das PDF enthält den aktuellen Plan, die Einnahmetreue (pünktlich, verspätet
mit Ø Verspätung, ausgelassen, verpasst, zusätzlich), die Anteile ON/OFF/
Überbewegungen, eine Tagesübersicht (Beweglichkeit als farbiger Balken,
Einnahmen als Marken), alle Einnahmen einzeln und die Notizen.

**PDF anzeigen** zeigt den Bericht in der App. Über **Teilen** lässt er sich
per Mail verschicken, in „Dateien“ sichern oder drucken.

## In Home Assistant

### Sensoren

| Entität | Inhalt |
|---|---|
| `sensor.medikamente_naechste_einnahme` | Zeitpunkt der nächsten Einnahme, Attribut `medikamente` |
| `sensor.medikamente_offen` | Anzahl fälliger, unbestätigter Einnahmen, Attribute `seit`, `stufe` |
| `sensor.medikamente_heute` | Heute genommen, Attribute `geplant`, `ausgelassen`, `verpasst` |
| `sensor.medikament_<name>_vorrat` | Vorrat je Medikament, Attribute `reichweite_tage`, `leer_am` |
| `sensor.medikamente_beweglichkeit` | Letzter Tagebuch-Zustand |

### Ereignisse

`medikamente_erinnerung` (mit `stufe`), `medikamente_genommen`,
`medikamente_ausgelassen`, `medikamente_verpasst`,
`medikamente_vorrat_niedrig`, `medikamente_tagebuch` – z. B. um bei
Stufe 3 zusätzlich das Licht blinken zu lassen.

### Befehle per `hassio.addon_stdin`

Damit lässt sich die Einnahme auch per Taster, KNX oder Sprachbefehl bestätigen:

```yaml
action: hassio.addon_stdin
data:
  addon: <slug>_medikamente    # steht auf der Info-Seite des Add-ons
  input: genommen              # alles Fällige (und die nächsten 30 Min.)
```

Weitere Befehle:

```yaml
input: {aktion: spaeter}
input: {aktion: ausgelassen, geplant: "2026-11-28T08:00"}
input: {aktion: tagebuch, zustand: off, notiz: "Treppe schwer"}   # on | off | dyskinesie | schlaf
```

## Daten

Unter **Einstellen → Daten zurücksetzen** lässt sich der Verlauf löschen
(z. B. nach dem Ausprobieren) – Medikamente, Plan und Einstellungen bleiben,
der Vorrat wird auf Wunsch um die gelöschten Einnahmen wieder aufgefüllt.
„Alles löschen“ entfernt zusätzlich Medikamente und Plan.

Alle Daten liegen lokal in `/data/medikamente.db` (SQLite) und sind in den
Sicherungen des Add-ons enthalten. Nichts verlässt Home Assistant.
