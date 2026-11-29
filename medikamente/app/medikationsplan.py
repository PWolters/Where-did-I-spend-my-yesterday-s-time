"""
Medikationsplan als PDF: eine Zeile je Medikament, eine Spalte je Einnahmezeit,
in den Zellen die Menge. Dazu Hinweise (Abstand zum Essen, Wochentage) und
Medikamente ohne feste Zeit („bei Bedarf“). Querformat, große Schrift – zum
Ausdrucken, Mitnehmen und Weitergeben.
"""

import io
from datetime import datetime

import schriften  # noqa: F401  – bettet die Schrift ein, vor allen reportlab-Ausgaben
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from dienst import einheit_plural, zahl

WOCHENTAGE = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]

_styles = getSampleStyleSheet()
H1 = ParagraphStyle("h1", parent=_styles["Heading1"], fontSize=18, spaceAfter=2)
H2 = ParagraphStyle("h2", parent=_styles["Heading2"], fontSize=13, spaceBefore=12, spaceAfter=4)
TEXT = ParagraphStyle("t", parent=_styles["Normal"], fontSize=11, leading=14)
KLEIN = ParagraphStyle("k", parent=TEXT, fontSize=9, leading=11, textColor=colors.HexColor("#555555"))
ZELLE = ParagraphStyle("z", parent=TEXT, fontSize=11, leading=13)
MENGE = ParagraphStyle("m", parent=TEXT, fontSize=14, leading=16, alignment=1)
RECHTS = ParagraphStyle("r", parent=ZELLE, alignment=2)


def _tage_text(tage):
    tage = "".join(sorted(set(tage)))
    if tage == "0123456":
        return ""
    if tage == "01234":
        return "nur Mo–Fr"
    if tage == "56":
        return "nur Sa und So"
    return "nur " + ", ".join(WOCHENTAGE[int(t)] for t in tage)


def zeilen_und_zeiten(db, pers):
    """Zeilen (je Medikament und Wochentag-Muster) und die sortierten Einnahmezeiten."""
    plan = db.plan(pers)
    zeiten = sorted({p["uhrzeit"] for p in plan})
    zeilen = {}
    for p in plan:
        schluessel = (p["medikament_id"], "".join(sorted(p["wochentage"])))
        z = zeilen.setdefault(schluessel, {"medikament_id": p["medikament_id"],
                                           "tage": schluessel[1], "mengen": {}})
        z["mengen"][p["uhrzeit"]] = z["mengen"].get(p["uhrzeit"], 0) + float(p["menge"])
    ergebnis = []
    for z in zeilen.values():
        m = db.medikament(z["medikament_id"])
        ergebnis.append({**z, "medikament": m})
    ergebnis.sort(key=lambda z: (min(z["mengen"]), z["medikament"]["name"].lower()))
    return ergebnis, zeiten


def erstellen(db, pers, name="", jetzt=None):
    """Erzeugt den Medikationsplan einer Person und gibt die PDF-Bytes zurück."""
    jetzt = jetzt or datetime.now()
    puffer = io.BytesIO()
    seite = landscape(A4)
    doc = SimpleDocTemplate(puffer, pagesize=seite, leftMargin=14 * mm, rightMargin=14 * mm,
                            topMargin=12 * mm, bottomMargin=14 * mm,
                            title=f"Medikationsplan {name}".strip(),
                            author=name or "Home Assistant")
    breite = seite[0] - 28 * mm
    teile = [
        Paragraph(f"Medikationsplan{' – ' + name if name else ''}", H1),
        Paragraph(f"Stand: {jetzt.strftime('%d.%m.%Y')}", TEXT),
        Spacer(1, 4 * mm),
    ]

    zeilen, zeiten = zeilen_und_zeiten(db, pers)
    if zeilen:
        # Bei sehr vielen Einnahmezeiten werden die Spalten schmaler
        zeit_breite = max(16 * mm, min(24 * mm, (breite - 150 * mm) / max(len(zeiten), 1)))
        hinweis_breite = breite - 64 * mm - 28 * mm - zeit_breite * len(zeiten)
        kopf = ["Medikament", "Stärke"] + list(zeiten) + ["Hinweise"]
        daten = [kopf]
        for z in zeilen:
            m = z["medikament"]
            hinweise = []
            tage = _tage_text(z["tage"])
            if tage:
                hinweise.append(f"<b>{tage}</b>")
            if m["essen_vorher_min"]:
                hinweise.append(f"{m['essen_vorher_min']} Min. vorher nichts essen")
            if m["essen_nachher_min"]:
                hinweise.append(f"{m['essen_nachher_min']} Min. danach nichts essen")
            if m["hinweis"]:
                hinweise.append(m["hinweis"])
            zellen = []
            for zeit in zeiten:
                menge = z["mengen"].get(zeit)
                zellen.append(Paragraph(zahl(menge), MENGE) if menge else
                              Paragraph('<font color="#bbbbbb">–</font>', MENGE))
            daten.append([Paragraph(f"<b>{m['name']}</b><br/>"
                                    f"<font size=9 color='#555555'>{m['einheit']}</font>", ZELLE),
                          Paragraph(m["staerke"] or "", RECHTS)] + zellen +
                         [Paragraph("<br/>".join(hinweise), ZELLE)])
        t = Table(daten, colWidths=[64 * mm, 28 * mm] + [zeit_breite] * len(zeiten) +
                  [max(hinweis_breite, 40 * mm)], repeatRows=1)
        stil = [
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, 0), 10),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e3f2fd")),
            ("ALIGN", (1, 0), (1, 0), "RIGHT"),                 # „Stärke“
            ("ALIGN", (2, 0), (1 + len(zeiten), 0), "CENTER"),  # Uhrzeiten
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#b0bec5")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]
        for i in range(1, len(daten)):
            if i % 2 == 0:
                stil.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#fafafa")))
        t.setStyle(TableStyle(stil))
        teile.append(t)
        teile.append(Spacer(1, 2 * mm))
        teile.append(Paragraph("Zahlen = Anzahl je Einnahme (z. B. ½ = eine halbe Tablette).", KLEIN))
    else:
        teile.append(Paragraph("Es sind keine Einnahmezeiten hinterlegt.", TEXT))

    # Aktive Medikamente ohne feste Zeit
    geplant = {z["medikament_id"] for z in zeilen}
    bedarf = [m for m in db.medikamente(pers, nur_aktive=True) if m["id"] not in geplant]
    if bedarf:
        teile.append(Paragraph("Bei Bedarf / ohne feste Zeit", H2))
        daten = [["Medikament", "Stärke", "Hinweise"]]
        for m in bedarf:
            hinweise = [h for h in (
                f"{m['essen_vorher_min']} Min. vorher nichts essen" if m["essen_vorher_min"] else "",
                f"{m['essen_nachher_min']} Min. danach nichts essen" if m["essen_nachher_min"] else "",
                m["hinweis"]) if h]
            daten.append([Paragraph(f"<b>{m['name']}</b> ({einheit_plural(m['einheit'], 2)})", ZELLE),
                          Paragraph(m["staerke"] or "", ZELLE),
                          Paragraph("<br/>".join(hinweise), ZELLE)])
        t = Table(daten, colWidths=[90 * mm, 30 * mm, breite - 120 * mm])
        t.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eeeeee")),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cfd8dc")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        teile.append(t)

    def fusszeile(canvas, doc_):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#777777"))
        canvas.drawString(14 * mm, 8 * mm, "Selbst geführter Plan (Home Assistant · Add-on "
                                           "Medikamente) – ersetzt nicht den ärztlichen Medikationsplan")
        canvas.drawRightString(seite[0] - 14 * mm, 8 * mm, f"Seite {doc_.page}")
        canvas.restoreState()

    doc.build(teile, onFirstPage=fusszeile, onLaterPages=fusszeile)
    return puffer.getvalue()


def dateiname(name, jetzt):
    from dienst import slug
    return f"medikationsplan_{slug(name or 'plan')}_{jetzt.strftime('%Y-%m-%d')}.pdf"
