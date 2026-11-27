"""
Statusbericht – PDF-Erzeugung

Reine Funktionen ohne Home-Assistant-Abhängigkeit:
Zeitabschnitte aus der History berechnen, Top-Orte ermitteln, PDF zeichnen.
"""

from collections import defaultdict
from datetime import datetime, timedelta, timezone

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

UTC = timezone.utc

WOCHENTAGE = ["Montag", "Dienstag", "Mittwoch", "Donnerstag",
              "Freitag", "Samstag", "Sonntag"]

# HA-Zustände der person-Entitäten -> Anzeigename
ZUSTAND_NAMEN = {
    "home": "Zuhause",
    "not_home": "Unterwegs",
    "unknown": "Unbekannt",
    "unavailable": "Unbekannt",
}

# Feste Farben für die Standard-Zustände
STANDARD_FARBEN = {
    "Zuhause": "#2e7d32",
    "Unterwegs": "#9e9e9e",
    "Unbekannt": "#e0e0e0",
}

# Farben für alle weiteren Zonen (werden der Reihe nach vergeben)
PALETTE = ["#1565c0", "#ef6c00", "#6a1b9a", "#00838f", "#c62828",
           "#f9a825", "#4e342e", "#ad1457", "#558b2f", "#283593"]

# Diese Zustände zählen nicht als "Ort" für die Top-3-Liste
NICHT_IN_TOP = {"Unterwegs", "Unbekannt"}


# --------------------------------------------------------------------------
# Hilfsfunktionen (ohne AppDaemon-Abhängigkeit, dadurch einzeln testbar)
# --------------------------------------------------------------------------

def tagesgrenzen(tag, tz):
    """Beginn und Ende des Tages in UTC (berücksichtigt Sommer-/Winterzeit)."""
    start = datetime(tag.year, tag.month, tag.day, tzinfo=tz).astimezone(UTC)
    folgetag = tag + timedelta(days=1)
    ende = datetime(folgetag.year, folgetag.month, folgetag.day,
                    tzinfo=tz).astimezone(UTC)
    return start, ende


def zeit_lesen(wert):
    """Zeitstempel aus der HA-History (String oder datetime) -> UTC-datetime."""
    if isinstance(wert, datetime):
        dt = wert
    else:
        dt = datetime.fromisoformat(str(wert).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def ortsname(zustand):
    return ZUSTAND_NAMEN.get(zustand, zustand)


def segmente_berechnen(zustaende, start, ende):
    """
    Wandelt die History einer person-Entität in Abschnitte um:
    [(von_utc, bis_utc, ortsname), ...] lückenlos von start bis ende.
    """
    punkte = []
    for z in zustaende:
        t = zeit_lesen(z.get("last_changed") or z.get("last_updated"))
        punkte.append((max(t, start), ortsname(z.get("state", "unknown"))))
    punkte = sorted((p for p in punkte if p[0] < ende), key=lambda p: p[0])

    if not punkte or punkte[0][0] > start:
        punkte.insert(0, (start, "Unbekannt"))

    segmente = []
    for i, (von, name) in enumerate(punkte):
        bis = punkte[i + 1][0] if i + 1 < len(punkte) else ende
        if bis <= von:
            continue
        if segmente and segmente[-1][2] == name:
            segmente[-1] = (segmente[-1][0], bis, name)
        else:
            segmente.append((von, bis, name))
    return segmente


def kurze_aufenthalte_glaetten(segmente, mindestdauer_sek):
    """
    Entfernt Aufenthalte, die nicht länger als mindestdauer_sek sind.

    - Liegt davor und danach derselbe Ort, wird die Zeit diesem Ort
      zugeschlagen und die drei Abschnitte werden zu einem verschmolzen
      (z. B. Büro 2 Std. – Bäckerei 4 Min. – Büro 3 Std. → Büro 5 Std. 04 Min.).
    - Sind die Orte davor und danach verschieden, bekommt der vorherige Ort
      die Zeit (am Tagesanfang der folgende).

    Die kürzesten Abschnitte werden zuerst bearbeitet, weil durch das
    Verschmelzen längere Abschnitte entstehen können.
    """
    if mindestdauer_sek <= 0 or len(segmente) < 2:
        return list(segmente)

    seg = [list(s) for s in segmente]          # [von, bis, name]

    def dauer(s):
        return (s[1] - s[0]).total_seconds()

    while len(seg) > 1:
        kurze = [i for i, s in enumerate(seg) if dauer(s) <= mindestdauer_sek]
        if not kurze:
            break
        i = min(kurze, key=lambda k: dauer(seg[k]))
        vorher = seg[i - 1] if i > 0 else None
        nachher = seg[i + 1] if i + 1 < len(seg) else None

        if vorher and nachher and vorher[2] == nachher[2]:
            vorher[1] = nachher[1]               # umschließender Ort übernimmt alles
            del seg[i:i + 2]
        elif vorher:
            vorher[1] = seg[i][1]
            del seg[i]
        else:
            nachher[0] = seg[i][0]
            del seg[i]

    return [tuple(s) for s in seg]


def top_orte(segmente, anzahl=3):
    """Die Orte mit der längsten Gesamtdauer: [(name, sekunden), ...]"""
    summe = defaultdict(float)
    for von, bis, name in segmente:
        if name not in NICHT_IN_TOP:
            summe[name] += (bis - von).total_seconds()
    return sorted(summe.items(), key=lambda x: x[1], reverse=True)[:anzahl]


def dauer_text(sekunden):
    minuten = int(round(sekunden / 60))
    h, m = divmod(minuten, 60)
    if h == 0:
        return f"{m} Min."
    return f"{h} Std. {m:02d} Min."


def farben_zuordnen(alle_orte, eigene_farben=None):
    """Jeder Ort bekommt eine feste Farbe (eigene > Standard > Palette)."""
    zuordnung = dict(STANDARD_FARBEN)
    zuordnung.update(eigene_farben or {})
    frei = [f for f in PALETTE if f not in zuordnung.values()]
    for name in sorted(alle_orte):
        if name not in zuordnung:
            zuordnung[name] = frei.pop(0) if frei else "#607d8b"
    return zuordnung


def textfarbe_fuer(hexfarbe):
    """Weiß oder Schwarz, je nach Helligkeit des Hintergrunds."""
    c = colors.HexColor(hexfarbe)
    helligkeit = 0.299 * c.red + 0.587 * c.green + 0.114 * c.blue
    return colors.black if helligkeit > 0.6 else colors.white


def pdf_erzeugen(pfad, tag, tz, personen, farben, erstellt=None):
    """
    personen: [{"name": "Peter", "segmente": [...]}, ...]
    farben:   {"Zuhause": "#2e7d32", ...}
    """
    erstellt = erstellt or datetime.now(tz)
    start, ende = tagesgrenzen(tag, tz)
    tageslaenge = (ende - start).total_seconds()

    breite, hoehe = A4
    rand = 18 * mm
    c = canvas.Canvas(pfad, pagesize=A4)
    c.setTitle(f"Statusbericht {tag.isoformat()}")
    c.setAuthor("Home Assistant")

    # Kopf
    y = hoehe - rand
    c.setFont("Helvetica-Bold", 20)
    c.drawString(rand, y - 6 * mm, "Statusbericht")
    c.setFont("Helvetica", 12)
    c.drawRightString(breite - rand, y - 6 * mm,
                      f"{WOCHENTAGE[tag.weekday()]}, {tag.strftime('%d.%m.%Y')}")
    y -= 10 * mm
    c.setStrokeColor(colors.HexColor("#424242"))
    c.setLineWidth(0.8)
    c.line(rand, y, breite - rand, y)

    # Abschnitt: Aufenthaltsorte
    y -= 10 * mm
    c.setFont("Helvetica-Bold", 13)
    c.setFillColor(colors.black)
    c.drawString(rand, y, "Wo waren die Bewohner?")

    namensbreite = 30 * mm
    x0 = rand + namensbreite
    x1 = breite - rand
    balkenbreite = x1 - x0
    balkenhoehe = 9 * mm
    abstand = 13 * mm

    def x_von(dt):
        return x0 + balkenbreite * (dt - start).total_seconds() / tageslaenge

    # Stundenmarken (Ortszeit, alle 3 Stunden)
    marken = []
    for h in range(0, 24, 3):
        t = datetime(tag.year, tag.month, tag.day, h, tzinfo=tz).astimezone(UTC)
        marken.append((x_von(t), f"{h:02d}"))
    marken.append((x1, "24"))

    y -= 9 * mm
    c.setFont("Helvetica", 8)
    c.setFillColor(colors.HexColor("#616161"))
    for x, txt in marken:
        c.drawCentredString(x, y, txt)
    y -= 3 * mm

    c.setDash(1, 2)
    oberkante = y
    for person in personen:
        y -= balkenhoehe

        # Hilfslinien nur in den Lücken zwischen den Balken
        c.setStrokeColor(colors.HexColor("#bdbdbd"))
        c.setLineWidth(0.3)
        c.setDash(1, 2)
        for x, _ in marken[1:-1]:
            c.line(x, y + balkenhoehe, x, oberkante)
        c.setDash()
        c.setFont("Helvetica-Bold", 10)
        c.setFillColor(colors.black)
        c.drawString(rand, y + balkenhoehe / 2 - 3.5, person["name"][:18])

        for von, bis, name in person["segmente"]:
            xa, xb = x_von(von), x_von(bis)
            farbe = farben.get(name, "#607d8b")
            c.setFillColor(colors.HexColor(farbe))
            c.rect(xa, y, xb - xa, balkenhoehe, stroke=0, fill=1)
            if xb - xa > 16 * mm:
                c.setFillColor(textfarbe_fuer(farbe))
                c.setFont("Helvetica", 7.5)
                text = name
                while c.stringWidth(text, "Helvetica", 7.5) > (xb - xa - 3 * mm) and len(text) > 3:
                    text = text[:-2] + "…"
                c.drawCentredString((xa + xb) / 2, y + balkenhoehe / 2 - 2.6, text)

        c.setStrokeColor(colors.HexColor("#424242"))
        c.setLineWidth(0.5)
        c.rect(x0, y, balkenbreite, balkenhoehe, stroke=1, fill=0)
        oberkante = y
        y -= abstand - balkenhoehe
    c.setDash()

    # Legende
    benutzt = []
    for person in personen:
        for _, _, name in person["segmente"]:
            if name not in benutzt:
                benutzt.append(name)
    y -= 2 * mm
    lx = x0
    c.setFont("Helvetica", 8.5)
    for name in benutzt:
        w = 4 * mm + c.stringWidth(name, "Helvetica", 8.5) + 6 * mm
        if lx + w > x1:
            lx = x0
            y -= 5 * mm
        c.setFillColor(colors.HexColor(farben.get(name, "#607d8b")))
        c.rect(lx, y - 1, 3 * mm, 3 * mm, stroke=0, fill=1)
        c.setFillColor(colors.black)
        c.drawString(lx + 4 * mm, y, name)
        lx += w

    # Abschnitt: Top 3
    y -= 14 * mm
    c.setFont("Helvetica-Bold", 13)
    c.drawString(rand, y, "Längste Aufenthalte")
    y -= 8 * mm

    for person in personen:
        c.setFont("Helvetica-Bold", 10.5)
        c.setFillColor(colors.black)
        c.drawString(rand, y, person["name"])
        y -= 5.5 * mm
        top = top_orte(person["segmente"])
        if not top:
            c.setFont("Helvetica-Oblique", 10)
            c.drawString(rand + 6 * mm, y, "keine Ortsdaten")
            y -= 5.5 * mm
        for i, (name, sek) in enumerate(top, start=1):
            c.setFillColor(colors.HexColor(farben.get(name, "#607d8b")))
            c.rect(rand + 6 * mm, y - 0.5, 3 * mm, 3 * mm, stroke=0, fill=1)
            c.setFillColor(colors.black)
            c.setFont("Helvetica", 10)
            c.drawString(rand + 11 * mm, y, f"{i}.  {name}")
            c.drawRightString(rand + 95 * mm, y, dauer_text(sek))
            y -= 5.5 * mm
        y -= 3 * mm

    # Fuß
    c.setFont("Helvetica", 7.5)
    c.setFillColor(colors.HexColor("#757575"))
    c.drawString(rand, rand - 6 * mm,
                 f"Erstellt am {erstellt.strftime('%d.%m.%Y um %H:%M')} Uhr · Home Assistant")
    c.showPage()
    c.save()
