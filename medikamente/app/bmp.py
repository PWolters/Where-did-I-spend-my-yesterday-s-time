"""Code im Format des bundeseinheitlichen Medikationsplans (BMP, § 31a SGB V).

Der 2D-Code (DataMatrix) enthält den Plan als XML im „Ultrakurzformat“ nach
Anlage 3 der BMP-Vereinbarung (Schema bmp_V2.5). Praxis- und Apothekensoftware
mit Medikationsplan-Modul kann ihn einlesen, statt alles abzutippen.

Einschränkungen, weil die App kein ärztliches Programm ist:
- Ohne Arzneimitteldatenbank: Handelsname und PZN (falls gescannt) kommen aus
  den eigenen Angaben; Wirkstoffe (Element W) gibt es nicht.
- Mehr als vier Einnahmezeiten am Tag passen nicht ins Schema morgens/mittags/
  abends/nachts – dann steht die Dosierung als Freitext, die Uhrzeiten im Hinweis.
"""
import re
import uuid
import warnings
from datetime import datetime
from xml.sax.saxutils import quoteattr

# morgens < 11 Uhr, mittags < 15 Uhr, abends < 21 Uhr, sonst nachts
FENSTER = (("m", 4 * 60, 11 * 60), ("d", 11 * 60, 15 * 60), ("v", 15 * 60, 21 * 60))
FORM_KURZ = {"Tablette": "Tabl", "Kapsel": "Kaps", "Tropfen": "Tropf", "Hub": "Spray",
             "Pflaster": "Pflast", "Beutel": "Beutel", "Zäpfchen": "Supp", "ml": "Lösung"}


def _latin1(text, laenge):
    """In ISO-8859-1 darstellbar machen und kürzen."""
    text = re.sub(r"(\d)½", r"\1,5", text or "")
    text = text.replace("–", "-").replace("—", "-").replace("„", '"').replace("“", '"') \
        .replace("½", "1/2").replace("¼", "1/4").replace("¾", "3/4").replace("×", "x")
    text = text.encode("iso-8859-1", "replace").decode("iso-8859-1").replace("?", "")
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= laenge else text[:laenge - 1].rstrip() + "."


def _dosis(menge):
    """Menge im Format des Schemas: 1 · 0,5 · 1/2 · 1,5 · 12"""
    for wert, text in ((0.5, "1/2"), (0.25, "1/4"), (0.75, "3/4")):
        if abs(menge - wert) < 1e-6:
            return text
    if abs(menge - round(menge)) < 1e-6:
        return str(int(round(menge)))
    return f"{menge:.2f}".rstrip("0").replace(".", ",")


def _minuten(uhrzeit):
    h, m = uhrzeit.split(":")
    return int(h) * 60 + int(m)


def _slot(uhrzeit):
    t = _minuten(uhrzeit)
    for slot, von, bis in FENSTER:
        if von <= t < bis:
            return slot
    return "h"


def _zeiten(mengen):
    """„8, 21 Uhr“ bzw. „7:30, 21 Uhr“"""
    return ", ".join(z.lstrip("0").replace(":00", "") or "0" for z in sorted(mengen)) + " Uhr"


def _attr(**werte):
    return "".join(f" {k}={quoteattr(str(v))}" for k, v in werte.items() if v not in (None, ""))


def medikament_xml(m, mengen, tage_text, mahlzeit, pzn):
    """Ein Element M. mengen = {"08:00": 1.0, …}; leer = bei Bedarf."""
    attr = {}
    if pzn:
        attr["p"] = str(int(pzn))
    attr["a"] = _latin1(f"{m['name']} {m['staerke'] or ''}", 50)
    attr["fd"] = FORM_KURZ.get(m["einheit"], _latin1(m["einheit"], 7))
    hinweise = []
    if mengen:
        slots = {}
        for zeit, menge in mengen.items():
            slots.setdefault(_slot(zeit), []).append(menge)
        if all(len(v) == 1 for v in slots.values()):
            for slot in "mdvh":
                if slot in slots:
                    attr[slot] = _dosis(slots[slot][0])
            hinweise.append(_zeiten(mengen))
        else:
            werte = set(mengen.values())
            attr["t"] = _latin1(f"{len(mengen)}x tgl. je {_dosis(werte.pop())}" if len(werte) == 1
                                else f"{len(mengen)}x täglich", 20)
            hinweise.append(_zeiten(mengen))
        attr["dud"] = _latin1(m["einheit"], 20)
    else:
        attr["t"] = "bei Bedarf"
    if tage_text:
        hinweise.insert(0, tage_text)
    if mahlzeit:
        hinweise.append(mahlzeit.replace(" der Mahlzeit", " d. Mahlzeit"))
    if m.get("aut_idem"):
        hinweise.append("aut idem")
    if m.get("hinweis"):
        hinweise.append(m["hinweis"])
    attr["i"] = _latin1("; ".join(hinweise), 80)
    return "<M" + _attr(**attr) + "/>"


def plan_xml(vorname, nachname, geburtsdatum, aussteller, jetzt, regel, bedarf):
    """Komplettes BMP-XML (ohne Prolog, ohne Leerraum zwischen Elementen)."""
    b = geburtsdatum.replace("-", "")
    teile = ['<MP v="025"' + _attr(U=uuid.uuid4().hex.upper(), l="de-DE") + ">",
             "<P" + _attr(g=_latin1(vorname, 45), f=_latin1(nachname, 45), b=b) + "/>",
             "<A" + _attr(n=_latin1(aussteller, 80), t=jetzt.strftime("%Y-%m-%dT%H:%M:%S")) + "/>"]
    if regel:
        teile.append("<S>" + "".join(regel) + "</S>")
    if bedarf:
        teile.append('<S c="411">' + "".join(bedarf) + "</S>")
    teile.append("</MP>")
    return "".join(teile)


def datamatrix_zeichnung(text, kante):
    """DataMatrix (ECC 200, ISO-8859-1 ohne ECI) als reportlab-Zeichnung."""
    from pystrich.datamatrix import DataMatrixEncoder
    from reportlab.graphics.shapes import Drawing, Rect
    from reportlab.lib import colors
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")   # Latin-1 ohne ECI ist hier gewollt (BMP-Vorgabe)
        enc = DataMatrixEncoder(text, quiet_zone=0)
    matrix = [list(z) for z in enc.init_renderer().matrix]   # mit Suchmuster und Taktspuren
    n = len(matrix)
    modul = kante / n
    d = Drawing(kante, kante)
    for y, zeile in enumerate(matrix):
        x0 = None
        for x, wert in enumerate(zeile + [0]):
            if wert and x0 is None:
                x0 = x
            elif not wert and x0 is not None:
                d.add(Rect(x0 * modul, kante - (y + 1) * modul, (x - x0) * modul, modul,
                           fillColor=colors.black, strokeColor=None, strokeWidth=0))
                x0 = None
    return d


def geburtsdatum_pruefen(text):
    text = (text or "").strip()
    if not text:
        return ""
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError as e:
        raise ValueError("Geburtsdatum bitte als TT.MM.JJJJ auswählen") from e
    return text
