# Mail-Thread-Merger

Macht aus mehreren `.eml`-Dateien einer E-Mail-Konversation **eine** PDF:
Alle in den Antworten mitzitierten Nachrichten werden einzeln erkannt,
Dubletten entfernt und alles chronologisch sortiert. Die PDF lässt sich
herunterladen oder direkt in Paperless-ngx ablegen.

Typischer Fall: Drei Antworten auf denselben Vorgang, jede zitiert den ganzen
bisherigen Verlauf. Zusammen sind das 20 „Mails“, tatsächlich aber nur 9
verschiedene Nachrichten. Die PDF enthält genau diese 9, jede einmal.

## Bedienung

Das Add-on erscheint in der Seitenleiste als **Mail-Merger**.

1. Alle `.eml`-Dateien einer Konversation in das Feld ziehen (oder antippen
   und auswählen). Die Reihenfolge ist egal.
2. **Verarbeiten** – eine Tabelle zeigt die erkannten Nachrichten mit Datum,
   Absender und Betreff.
3. **PDF herunterladen** oder **In Paperless-ngx ablegen**.

`.eml`-Dateien bekommt man z. B. in Tobit David oder Outlook per Rechtsklick
→ Speichern unter / Exportieren.

## Optionen

| Option | Bedeutung |
| --- | --- |
| Paperless-ngx-Adresse | z. B. `http://192.168.1.10:8000`. Leer = nur PDF-Download |
| Paperless-API-Token | In Paperless unter Profil → API-Token |
| Tag | Tag, mit dem die PDF abgelegt wird (Standard `Mail-Thread`) |
| Dokumenttyp | Optional |

## Was erkannt wird

- **Outlook-Zitatköpfe** auf Deutsch, Englisch und Niederländisch
  (`Von/Gesendet/An/Betreff`, `From/Sent/To/Subject`,
  `Van/Verzonden/Aan/Onderwerp`, jeweils optional mit `Cc`)
- **Tobit-David-Zitatblöcke**, sowohl mit `Von`/`An` in eigenen Zeilen als
  auch mit Tabulator (`Von⇥Name`, `An (2)`, optionale `Cc`-Zeile)
- Datumsangaben in allen drei Sprachen, auch mit AM/PM und als `TT.MM.JJJJ`

Die oberste Nachricht jeder Datei wird immer aus den echten Mail-Headern
gelesen; deren Uhrzeit (UTC) wird auf deutsche Zeit umgerechnet.

Andere Zitatformate, etwa Gmails „Am … schrieb …“, werden nicht zerlegt –
der zitierte Text bleibt dann bei der Nachricht stehen, in der er steht.

## Dubletten

Dieselbe Nachricht steckt in mehreren Dateien oft in leicht anderer Fassung:
mal mit Mailadresse, mal nur mit Namen, anders umbrochen, mit anderer
Signatur. Sie gilt als Dublette, wenn der Text weitgehend übereinstimmt und
die Zeitstempel höchstens 10 Minuten auseinanderliegen. Behalten wird dann
die Originalfassung aus den Mail-Headern.

Signaturen werden nach der Grußformel gekürzt (Deutsch, Schweizer
Schreibweise, Niederländisch, Englisch). Die Original-Mails bleiben
unverändert.

## Direkter Zugriff ohne Seitenleiste

Neben der Seitenleiste ist die Oberfläche auf **Port 8099** erreichbar, z. B.
um sie über einen Reverse Proxy in ein Dashboard einzubetten.

> **Achtung:** Über diesen Port gibt es **keine Anmeldung**. Wer die Adresse
> kennt, kann Mails hochladen und – falls eingerichtet – in Paperless
> ablegen. Wer das nicht braucht, lässt den Port unter **Konfiguration →
> Netzwerk** leer.

---

Gefällt dir das Add-on? Über ein Bier freue ich mich: [![Buy me a beer](https://img.buymeacoffee.com/button-api/?text=Buy%20me%20a%20beer&emoji=%F0%9F%8D%BA&slug=don_pedrito&button_colour=FFDD00&font_colour=000000&font_family=Cookie&outline_colour=000000&coffee_colour=ffffff)](https://www.buymeacoffee.com/don_pedrito)
