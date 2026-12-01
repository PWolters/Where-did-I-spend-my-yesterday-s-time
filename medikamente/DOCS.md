# Medikamente

Medikamentenpläne für eine oder mehrere Personen im Haushalt – mit
Einnahme-Erinnerungen, die sich steigern, bis jemand reagiert. Dazu
Vorratszählung, ein On/Off-Tagebuch für die Beweglichkeit und ein PDF-Bericht
für die Ärztin oder den Arzt.

> **Wichtig:** Das Add-on ist eine Erinnerungshilfe, kein Medizinprodukt.
> Es läuft nur, solange Home Assistant läuft. Fällt der Server, das Netz oder
> das Handy aus, kommen keine Erinnerungen. Als Rückfallebene empfiehlt sich
> zusätzlich ein unabhängiger Wecker, z. B. die Medikamente-Funktion in Apple
> Health. Dosis, Zeiten und Abstände zum Essen bestimmt der ärztliche Plan.

## Mehrere Personen

Jede Person hat ein eigenes **Profil** mit eigenen Medikamenten, eigenem Plan,
Tagebuch, Bericht und eigenen Einstellungen (Ziele und Eskalationsstufen).
Ein Profil gehört zu einem Home-Assistant-Benutzer: Wer die App öffnet, sieht
**nur sein eigenes Profil**. Beim ersten Öffnen legt jeder Benutzer sein
Profil an. Daten aus einer Version vor 1.4.0 werden als Profil übernommen,
das der erste Benutzer per Knopf **übernehmen** kann.

Damit jede Person ihr eigenes Profil hat, braucht sie einen eigenen
HA-Benutzer (Einstellungen → Personen). Man kann sich gegenseitig als
**Kontakt** eintragen und dann bei der Stufe „Kontakte“ für den anderen
bestätigen, ohne dessen Plan zu sehen.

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
- **Einstellen** – Name, und aus Listen deines Home Assistant: an welches
  Handy die Erinnerungen gehen, deine `person`-Entität, Sprachausgabe,
  Lautsprecher (Sonos zuerst, erkannt an der Sonos-Integration oder am Label
  „SONOS“), Kontakte und WhatsApp. Außerdem die Eskalationsstufen, der Anruf,
  Vorratswarnung und Tagebuch-Abfrage. Gilt sofort, ohne Neustart.

## Packung scannen

Im Reiter **Vorrat** öffnet **📷 Packung scannen** die Kamera. Den Strichcode
mit „PZN“ oder den quadratischen Code (DataMatrix, securPharm) in den Rahmen
halten – sobald er erkannt ist, schließt sich die Kamera von selbst. Steht die
Live-Kamera nicht zur Verfügung, geht es über **Foto aufnehmen** (möglichst
nah, gerade und ohne Spiegelung). Aus dem
quadratischen Code liest die App zusätzlich Verfallsdatum und Charge. Ist kein
Code lesbar, lässt sich die PZN auch eintippen („… oder PZN eintippen“).

- **Bekannte Packung:** Die App zeigt das Medikament; ein Tipp bucht die
  Packung in den Vorrat.
- **Neue PZN:** **📷 Vorderseite fotografieren** – die Texterkennung liest
  Name, Stärke, Darreichungsform und Stückzahl und füllt das Formular vor; bitte
  mit der Packung vergleichen und speichern. Alternativ **Ohne Foto anlegen**
  oder einem vorhandenen Medikament zuordnen – praktisch, wenn die
  Apotheke einen anderen Hersteller ausgibt. Die Packungsgröße wird je PZN
  gemerkt.

Einen frei zugänglichen Dienst, der zu einer PZN den Namen liefert, gibt es
nicht (die Daten sind bei der IFA lizenziert); deshalb kommt der Vorschlag vom
Foto. Die Texterkennung (Tesseract) läuft im Add-on selbst, das Foto geht nicht
ins Internet und wird nicht gespeichert. **📋 PZN kopieren**
legt die PZN in die Zwischenablage; **📄 Beipackzettel suchen** macht das
ebenfalls und öffnet die Beipackzettel-Suche der Apotheken Umschau, wo sie
nur noch eingefügt werden muss. Der Code wird im Browser gelesen (zxing-wasm, im
Add-on enthalten), das Foto verlässt das Gerät nicht.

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

Die Minuten stellt jede Person unter **Einstellen → Eskalation** selbst ein. Der Zeitstrahl
**„So läuft eine Erinnerung ab“** zeigt dabei sofort, wann was passiert.
Zwischen den Stufen wird der Push wiederholt („Wiederholen alle“). Nach
„Verpasst nach“ wird die Einnahme als **verpasst** eingetragen. **Später**
verschiebt die ganze Kette.

Stufen mit `0` Minuten sind ausgeschaltet. Durchsage, Anruf und Kontakte
laufen nur, wenn die nötigen Felder ausgefüllt sind. Der Anruf geht direkt
über ha-sip (Nummer im ha-sip-Format, z. B. `sip:+49171…@anbieter`) oder über
ein eigenes Skript, das die Variablen `nachricht`, `prioritaet`, `person`,
`geplant` und `medikamente` erhält.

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

Beim Medikament wird wie im Beipackzettel eingetragen, wann es im Bezug zur
Mahlzeit genommen wird – z. B. „30 Minuten **vor** oder 1 Stunde **nach** der
Mahlzeit“ (30 und 60). So steht es dann auch im Medikationsplan, im Bericht
und in der Erinnerung.

Daraus ergibt sich, wann nicht gegessen werden soll: Bei „nach der Mahlzeit“
kommt vorher ein Hinweis („Jetzt nichts mehr essen“). Bei „vor der Mahlzeit“
nennt die Erinnerung, ab wann die nächste Mahlzeit möglich ist, und nach
Ablauf der Zeit kommt **Essen wieder möglich**.

**Ärzte und Rezepte:** Unter *Vorrat → Ärzte & Rezepte* die Ärzte anlegen
(E-Mail-Adresse für Rezeptanforderungen, Telefon, Anrede, Zusatztext wie
„Bitte als E-Rezept auf die Karte“) und beim Medikament unter **Verschreibt**
zuordnen; optional einen **Mindestbestand** in Stück eintragen.
Reicht ein Medikament nur noch so lange wie unter *Einstellen → Vorrat*
eingestellt (Standard 7 Tage) oder liegt es unter dem Mindestbestand, schickt
das Add-on ab der Hinweis-Uhrzeit (bis 20 Uhr) eine **Rezeptanforderung per
E-Mail** an diesen Arzt – mit allen seinen Medikamenten, die in den nächsten
Tagen (Standard 10) auslaufen. Eine Kopie geht an die eigene E-Mail (Profil),
Antworten der Praxis ebenfalls. Angeforderte Medikamente werden nicht erneut
angefordert, bis der Vorrat wieder aufgefüllt ist. Hat der Arzt keine
E-Mail-Adresse, kommt stattdessen eine Push-Nachricht zum Anrufen. Mit
**📧 Rezept anfordern** geht es auch von Hand, mit Auswahl und Vorschau.
Voraussetzung: SMTP-Server in der Add-on-Konfiguration.

**Urlaub und Vertretung:** Beim Arzt lassen sich Urlaubszeiten (Praxis
geschlossen) und eine Vertretung eintragen. Beginnt der Urlaub innerhalb der
Vorlauf-Tage, wird schon jetzt alles angefordert, was bis Urlaubsende plus die
eingestellte Reserve knapp würde – mit Begründung in der Mail. Während des
Urlaubs geht die Anforderung an die Vertretung; ohne deren E-Mail kommt eine
Push-Nachricht zum Anrufen (Vertretung bzw. Bereitschaftsdienst 116 117).

**Master:** Der Eigentümer der Home-Assistant-Installation (der Benutzer, der
HA eingerichtet hat) ist Master. Er sieht oben „👑 Ansicht von“ und kann damit
jedes Profil öffnen und alles darin ändern – Medikamente, Plan, Vorrat,
Einnahmen, Tagebuch, Einstellungen, PDFs. Ein Hinweis zeigt, wessen Daten
gerade offen sind. Alle anderen sehen und ändern nur ihr eigenes Profil.

**Medikationsplan (PDF)** enthält außerdem:
- **Summen:** Stück am Tag je Medikament (Spalte „Summe“), je Uhrzeit (Zeile
  unten) und in der Ecke alle Stück am Tag zusammen.
- **Vorrat und Nachbestellung:** Restmenge, voraussichtliche Reichweite (nach
  Plan) und – falls gescannt – den PZN-Strichcode, den die Apotheke direkt
  einlesen kann. Knappe Medikamente sind rot.
- **Code für Praxis und Apotheke:** ein DataMatrix-Code im Format des
  bundeseinheitlichen Medikationsplans (BMP, Schema 2.5). Praxis- und
  Apothekensoftware mit Medikationsplan-Modul kann damit den Plan einlesen.
  Das Format verlangt Vor-, Nachname und Geburtsdatum – unter *Einstellen →
  Profil* eintragen, sonst entfällt der Code. Ohne Arzneimitteldatenbank
  stehen darin die eigenen Angaben (Name, Stärke, PZN falls gescannt);
  bei mehr als vier Einnahmezeiten am Tag als Freitext mit Uhrzeiten.
- **QR-Code zur App:** öffnet die Medikamenten-App in Home Assistant (nutzt
  die externe bzw. interne URL aus den HA-Netzwerkeinstellungen).

**Foto der Tablette / Kapsel:** Beim Medikament (Vorrat → Bearbeiten) lässt
sich ein Foto aufnehmen. Es erscheint bei „Jetzt einnehmen“, in der Tagesliste,
im Vorrat (antippen = groß) und klein im Medikationsplan. Die Fotos liegen im
Add-on (`/data/fotos`) und sind in der Home-Assistant-Sicherung enthalten.

Unter **Heute** zeigt die Karte **Essen**, ob gerade gegessen werden darf und
bis wann, mit einer Zeitachse für den Tag. Sie rechnet mit den **tatsächlichen**
Einnahmezeiten: Wird die 15-Uhr-Tablette erst um 15:20 genommen, verschiebt
sich die Pause danach entsprechend. Noch offene Einnahmen zählen nach Plan
(schraffiert); ist eine überfällig, gilt „jetzt“, bis sie genommen ist.

### Kritische Hinweise auf dem iPhone

Damit Stufe 2 auch im Stumm-Modus klingelt, muss die Companion-App kritische
Hinweise senden dürfen: iPhone-Einstellungen → Mitteilungen → Home Assistant
→ **Kritische Hinweise** an. Mit **Erinnerungen testen → Kritischer Push**
lässt es sich prüfen.

**Ton und Lautstärke** des kritischen Push stellt jede Person unter
*Eskalation* ein. Eingetragen wird der Dateiname eines Tons der Companion-App
(`default` = Dreiklang), z. B. einer der mitgelieferten Töne oder – nach
*Companion-App → Einstellungen → Benachrichtigungen → Töne → System →
Systemtöne importieren* und einem Neustart des iPhones – ein iPhone-Systemton.
Eigene WAV-Dateien lassen sich dort ebenfalls importieren. **▶ Ausprobieren**
schickt einen kritischen Test-Push mit dem eingetragenen Ton.

## Konfiguration

Fast alles wird je Person im Reiter **Einstellen** gepflegt. In der
Add-on-Konfiguration stehen nur Werte, die für alle gelten:

| Option | Bedeutung |
|---|---|
| `ha_sip_addon` | Slug des ha-sip-Add-ons, meist `c7744bff_ha-sip` |
| `tts_sprache` | Sprache der Ansagen und Anrufe, z. B. `de-DE` |
| `puenktlich_minuten` | Toleranz für „pünktlich“ im Bericht (Standard: 5 Minuten vor oder nach der geplanten Zeit) |
| `druckmodus` | `aus`, `ipp` (direkt an den Drucker) oder `cups` |
| `drucker_uri` | Bei `ipp`, z. B. `ipp://192.168.1.50/ipp/print` |
| `cups_server`, `cups_drucker` | Bei `cups`: Host:Port und Name der Warteschlange |
| `smtp_server`, `smtp_port`, `smtp_verschluesselung` | Mailserver für den Versand (leer = kein Mailversand) |
| `smtp_benutzer`, `smtp_passwort` | Anmeldung am Mailserver |
| `absender` | Absenderadresse; leer = SMTP-Benutzer, falls das eine Adresse ist |
| `log_level` | Ausführlichkeit des Protokolls |

## On/Off-Tagebuch

Drei Zustände: **ON** (gut beweglich), **OFF** (unbeweglich) und **ON mit
Überbewegungen** (Dyskinesien), jeweils mit optionaler Notiz. Ein Eintrag gilt
bis zum nächsten, höchstens 3 Stunden.

**Schlaf** wird als Zeitraum erfasst: Der Knopf heißt „😴 Eingeschlafen“ bzw.
„☀️ Aufgewacht“. Die Uhrzeit ist beim Eintragen vorbelegt und änderbar; im
Reiter Tagebuch lassen sich Schlafphasen nachträglich bearbeiten oder löschen.
Wer während einer Schlafphase ON/OFF/Überbewegungen einträgt, ist wach – die
Phase endet dann automatisch. Eintragen geht über
die Weboberfläche, über die Knöpfe der Tagebuch-Abfrage und per Automation.

## Bericht für den Arzt

Das PDF enthält den aktuellen Plan, die Einnahmetreue (pünktlich, verspätet
mit Ø Verspätung, ausgelassen, verpasst, zusätzlich), die Anteile ON/OFF/
Überbewegungen, eine Tagesübersicht (Beweglichkeit als farbiger Balken,
Einnahmen als Marken), alle Einnahmen einzeln und die Notizen.

## Medikationsplan

Unter **Bericht → Medikationsplan anzeigen** (oder im Reiter **Plan** über
**Drucken / Senden**) entsteht ein Medikationsplan im Querformat: eine Zeile
je Medikament, eine Spalte je Einnahmezeit, in den Zellen die Menge, dazu
Hinweise (Abstand zum Essen, „nur Mo–Fr“ usw.) und Medikamente ohne feste
Zeit unter „Bei Bedarf“.

Jedes Medikament hat in der Tabelle eine Nummer im Kreis. Darunter zeigt eine
Zeitachse **„Einnahmen und Essenszeiten“** über jeder Einnahme die Nummern der
Medikamente, die dann genommen werden; grün sind die
Zeiten, in denen gegessen werden kann, rot die Abstände zu den Einnahmen
(aus „vor/nach der Mahlzeit“). Die freien Zeiten stehen zusätzlich als
Uhrzeiten darunter, z. B. „bis 06:15 · 07:45–08:15 · ab 21:45“. Weichen
Wochentage voneinander ab, bekommt jede Variante eine eigene Zeile.

## Anzeigen, Teilen, Drucken, Mailen

Bericht und Medikationsplan werden gleich behandelt: Sie erscheinen in der
App und lassen sich von dort

- **teilen** (iPhone-Teilen-Menü: Mail, Dateien, AirPrint …),
- **drucken** – direkt per IPP oder über CUPS, wenn in der Add-on-Konfiguration
  `druckmodus` gesetzt ist,
- **mailen** – über den SMTP-Server aus der Add-on-Konfiguration an die unter
  **Einstellen → E-Mail-Empfänger** gespeicherten Adressen (z. B. die Praxis)
  oder eine weitere Adresse.

## In Home Assistant

### Sensoren

| Entität | Inhalt |
|---|---|
Je Person (`<person>` = Profilname, z. B. `peter`):

| Entität | Inhalt |
|---|---|
| `sensor.medikamente_<person>_naechste_einnahme` | Zeitpunkt der nächsten Einnahme, Attribut `medikamente` |
| `sensor.medikamente_<person>_offen` | Anzahl fälliger, unbestätigter Einnahmen, Attribute `seit`, `stufe` |
| `sensor.medikamente_<person>_essen` | `möglich` / `nicht essen`, Attribute `bis`, `voraussichtlich`, `sperrzeiten` – nach tatsächlichen Einnahmezeiten |
| `sensor.medikamente_<person>_heute` | Heute genommen, Attribute `geplant`, `ausgelassen`, `verpasst` |
| `sensor.medikament_<person>_<medikament>_vorrat` | Vorrat je Medikament, Attribute `reichweite_tage`, `leer_am` |
| `sensor.medikamente_<person>_beweglichkeit` | Letzter Tagebuch-Zustand |

### Ereignisse

`medikamente_erinnerung` (mit `stufe`), `medikamente_genommen`,
`medikamente_ausgelassen`, `medikamente_verpasst`,
`medikamente_vorrat_niedrig`, `medikamente_tagebuch` – jeweils mit `person`,
z. B. um bei Stufe 3 zusätzlich das Licht blinken zu lassen.

### Befehle per `hassio.addon_stdin`

Damit lässt sich die Einnahme auch per Taster, KNX oder Sprachbefehl bestätigen:

```yaml
action: hassio.addon_stdin
data:
  addon: <slug>_medikamente    # steht auf der Info-Seite des Add-ons
  input:
    aktion: genommen           # alles Fällige (und die nächsten 30 Min.)
    person: Peter              # Profilname; nur bei einem einzigen Profil entbehrlich
```

Weitere Befehle:

```yaml
input: {aktion: spaeter, person: Peter}
input: {aktion: ausgelassen, person: Peter, geplant: "2026-11-28T08:00"}
input: {aktion: tagebuch, person: Peter, zustand: off, notiz: "Treppe schwer"}   # on | off | dyskinesie | eingeschlafen | aufgewacht
```

## Daten

Unter **Einstellen → Daten zurücksetzen** lässt sich der Verlauf des eigenen Profils löschen
(z. B. nach dem Ausprobieren) – Medikamente, Plan und Einstellungen bleiben,
der Vorrat wird auf Wunsch um die gelöschten Einnahmen wieder aufgefüllt.
„Alles löschen“ entfernt zusätzlich Medikamente und Plan.

Alle Daten liegen lokal in `/data/medikamente.db` (SQLite) und sind in den
Sicherungen des Add-ons enthalten. Nichts verlässt Home Assistant.

---

Gefällt dir das Add-on? Über ein Bier freue ich mich: [![Buy me a beer](https://img.buymeacoffee.com/button-api/?text=Buy%20me%20a%20beer&emoji=%F0%9F%8D%BA&slug=don_pedrito&button_colour=FFDD00&font_colour=000000&font_family=Cookie&outline_colour=000000&coffee_colour=ffffff)](https://www.buymeacoffee.com/don_pedrito)
