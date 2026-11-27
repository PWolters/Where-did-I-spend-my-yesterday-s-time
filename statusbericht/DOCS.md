# Statusbericht

Erstellt jeden Morgen eine Statusseite über den Vortag als PDF, druckt sie aus
und verschickt sie auf Wunsch per E-Mail.

## Inhalt des Berichts

- **Wo waren die Bewohner?** – je Person ein Zeitstrahl von 0 bis 24 Uhr,
  jeder Ort (Zone) in eigener Farbe
- **Längste Aufenthalte** – je Person die drei Orte mit der größten
  Gesamtdauer („Unterwegs“ und „Unbekannt“ zählen nicht als Ort)

Die Namen kommen aus den Anzeigenamen der `person`-Entitäten, die Orte aus
den Namen eurer Zonen.

## Konfiguration

| Option | Bedeutung |
|---|---|
| `uhrzeit` | Wann der Bericht für den Vortag erstellt wird, z. B. `05:30` |
| `mindestdauer_minuten` | Kürzere Stationen ausblenden: Zeit geht an den umschließenden Ort, sonst an den vorherigen. `0` = aus |
| `farben` | Eigene Farben, z. B. `ort: Büro`, `farbe: "#1565c0"` |
| `drucken` | Automatisch drucken |
| `druckmodus` | `ipp` = direkt an den Drucker, `cups` = über CUPS-Server |
| `drucker_uri` | Für `ipp`, z. B. `ipp://192.168.1.50/ipp/print` |
| `cups_server` / `cups_drucker` | Für `cups`, z. B. `192.168.1.10:631` / `LaserJet` |
| `mail` | Automatisch per E-Mail verschicken |
| `mail_empfaenger` | Liste der Empfänger |
| `smtp_*` | Zugangsdaten des Mailservers |
| `absender` | Absenderadresse – Pflicht, wenn der SMTP-Benutzer keine E-Mail-Adresse ist |
| `aufbewahrung_tage` | Ältere Berichte löschen, `0` = nie |

### Bewohner

Welche Personen im Bericht erscheinen, wählst du in der Weboberfläche unter
**Bewohner** aus der Liste deiner `person`-Entitäten. Sind alle angehakt,
kommen neu angelegte Personen automatisch dazu.

### Drucker

Im Modus `ipp` wird das PDF direkt an den Drucker geschickt. Mit
**Drucker prüfen** in der Weboberfläche siehst du, ob der Drucker PDF annimmt.
Falls nicht, einen CUPS-Server verwenden (Modus `cups`).

## Ablage

Die Berichte liegen unter `/share/statusbericht/` (über die Samba-Freigabe
`share` erreichbar) als `statusbericht_JJJJ-MM-TT.pdf`.

## Weboberfläche

In der Seitenleiste unter **Statusbericht**: Bericht für ein beliebiges Datum
erstellen, Archiv ansehen, erneut drucken oder mailen, Drucker prüfen.

## Aus Automationen steuern

Den Add-on-Slug findest du in der Adresszeile der Add-on-Seite
(z. B. `a1b2c3d4_statusbericht` oder `local_statusbericht`).

```yaml
action: hassio.addon_stdin
data:
  addon: local_statusbericht
  input:
    aktion: erstellen        # erstellen | drucken | mailen
    datum: "2026-11-26"      # optional, Standard = gestern
    drucken: true            # optional, nur bei "erstellen"
    mailen: false            # optional, nur bei "erstellen"
```

## Events

Nach jedem Lauf löst das Add-on in Home Assistant ein Event aus:

- `statusbericht_fertig` – mit `tag`, `datei`, `gedruckt`, `gemailt`
- `statusbericht_fehler` – zusätzlich mit `fehler` (Liste)

Beispiel für eine Benachrichtigung bei Fehlern:

```yaml
triggers:
  - trigger: event
    event_type: statusbericht_fehler
actions:
  - action: notify.notify
    data:
      title: Statusbericht fehlgeschlagen
      message: "{{ trigger.event.data.fehler | join(', ') }}"
```
