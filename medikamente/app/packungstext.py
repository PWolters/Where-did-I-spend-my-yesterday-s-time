"""Texterkennung auf einem Foto der Packungsvorderseite.

Liest mit Tesseract (lokal im Add-on, nichts geht ins Internet) den Text und
leitet daraus einen Vorschlag für Name, Stärke, Darreichungsform und Stückzahl
ab. Das Ergebnis ist ausdrücklich nur ein Vorschlag – der Mensch prüft.
"""
import asyncio
import io
import logging
import re
import shutil

from PIL import Image, ImageOps

_LOGGER = logging.getLogger(__name__)

# Darreichungsformen auf Packungen → Einheit in der App
FORMEN = [
    (r"retard[- ]?tabletten|filmtabletten|tabletten|tabl\.?|tbl\.?|dragees?|"
     r"brausetabletten|schmelztabletten|kautabletten|lutschtabletten|"
     r"sublingualtabletten|tabs?", "Tablette"),
    (r"hartkapseln|weichkapseln|retardkapseln|kapseln|kps\.?|caps", "Kapsel"),
    (r"tropfen|trpf\.?", "Tropfen"),
    (r"pflaster|transdermale pflaster", "Pflaster"),
    (r"beutel|granulat|sachets?", "Beutel"),
    (r"z[äa]pfchen|suppositorien", "Zäpfchen"),
    (r"h[üu]be|sprühstöße|einzeldosen|dosen", "Hub"),
]
FORM_MUSTER = "|".join(f"(?:{m})" for m, _ in FORMEN)

ZAHL = r"\d+(?:[.,]\d+)?"
EINH = r"(?:mg|µg|μg|ug|mcg|g|ml|i\.\s?e\.|ie|%)"
# 100 mg/25 mg · 100/25 mg · 100 mg · 0,25 mg/Stunde
STAERKE = re.compile(
    rf"(?<![\w.,])({ZAHL})\s*({EINH})?\s*/\s*(?:[A-Za-zÄÖÜäöüß-]{{3,}}\s+)?({ZAHL})\s*({EINH})(?![a-zäöü])"
    rf"|(?<![\w.,])({ZAHL})\s*({EINH})(?![a-zäöü])", re.I)
# „100 Tabletten“, „N3 100 St“, „100 Stück“
STUECK = re.compile(rf"(?<![\d.,])(\d{{1,4}})\s*(?:st(?:ü|u)ck|st\.?(?![a-z])|{FORM_MUSTER})(?![a-zäöü])",
                    re.I)
# Wörter, die nie zum Handelsnamen gehören
FUELL = re.compile(r"^(?:pzn|rp|verschreibungspflichtig|apothekenpflichtig|arzneimittel|zum einnehmen|"
                   r"wirkstoff|wirkstoffe|enthält|n[123]|ch\.?-?b\.?|verw\.?|bis|lot|exp|"
                   r"packungsbeilage|beachten|kinder|unzugänglich|aufbewahren)$", re.I)


def verfuegbar():
    return shutil.which("tesseract") is not None


def _bild_vorbereiten(daten):
    bild = Image.open(io.BytesIO(daten))
    bild = ImageOps.exif_transpose(bild)          # Handyfotos richtig herum drehen
    bild = bild.convert("L")
    faktor = 2200 / max(bild.size)
    if faktor < 1 or faktor > 1.6:
        bild = bild.resize((round(bild.width * faktor), round(bild.height * faktor)), Image.LANCZOS)
    return ImageOps.autocontrast(bild, cutoff=1)


async def _tesseract(bild, psm=11):
    puffer = io.BytesIO()
    bild.save(puffer, "PNG")
    proz = await asyncio.create_subprocess_exec(
        "tesseract", "stdin", "stdout", "-l", "deu+eng", "--psm", str(psm), "tsv",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    aus, fehler = await asyncio.wait_for(proz.communicate(puffer.getvalue()), timeout=90)
    if proz.returncode != 0:
        raise RuntimeError(fehler.decode(errors="replace")[-300:])
    woerter = []
    for zeile in aus.decode(errors="replace").splitlines()[1:]:
        t = zeile.split("\t")
        if len(t) < 12 or not t[11].strip():
            continue
        try:
            konf = float(t[10])
        except ValueError:
            continue
        if konf < 30:
            continue
        woerter.append({"block": int(t[2]), "absatz": int(t[3]), "zeile": int(t[4]),
                        "x": int(t[6]), "y": int(t[7]), "b": int(t[8]), "h": int(t[9]),
                        "konf": konf, "text": t[11].strip()})
    return woerter


def _zeilen(woerter):
    """Wörter zu Zeilen gruppieren; jede Zeile mit mittlerer Schrifthöhe."""
    gruppen = {}
    for w in woerter:
        gruppen.setdefault((w["block"], w["absatz"], w["zeile"]), []).append(w)
    zeilen = []
    for ws in gruppen.values():
        ws.sort(key=lambda w: w["x"])
        hoehen = sorted(w["h"] for w in ws if re.search(r"[A-Za-zÄÖÜäöüß]", w["text"]))
        if not hoehen:
            hoehen = sorted(w["h"] for w in ws)
        zeilen.append({"text": " ".join(w["text"] for w in ws),
                       "h": hoehen[len(hoehen) // 2], "y": min(w["y"] for w in ws),
                       "konf": sum(w["konf"] for w in ws) / len(ws)})
    zeilen.sort(key=lambda z: z["y"])
    return zeilen


def _zahl(text):
    return text.replace(",", ".")


def _schoen(z):
    z = _zahl(z)
    return z[:-2] if z.endswith(".0") else z


def _einheit_norm(e):
    e = (e or "").lower().replace(" ", "")
    return {"ug": "µg", "μg": "µg", "mcg": "µg", "i.e.": "I.E.", "ie": "I.E."}.get(e, e)


def _staerke(text):
    for m in STAERKE.finditer(text):
        if m.group(3):
            a, ea, b, eb = m.group(1), _einheit_norm(m.group(2)), m.group(3), _einheit_norm(m.group(4))
            if ea and ea != eb:
                return f"{_schoen(a)} {ea}/{_schoen(b)} {eb}", m
            return f"{_schoen(a)}/{_schoen(b)} {eb}", m
        e = _einheit_norm(m.group(6))
        if e in ("ml", "%", "g"):     # eher Packungsinhalt bzw. Konzentration als Stärke je Stück
            continue
        return f"{_schoen(m.group(5))} {e}", m
    return "", None


def _form(text):
    for muster, einheit in FORMEN:
        if re.search(rf"(?<![a-zäöü])(?:{muster})(?![a-zäöü])", text, re.I):
            return einheit
    return ""


def _name_saeubern(text):
    text = STUECK.sub(" ", text)
    text = STAERKE.sub(" ", text)
    text = re.sub(rf"(?<![a-zäöü])(?:{FORM_MUSTER})(?![a-zäöü])", " ", text, flags=re.I)
    text = re.sub(r"[®™©|_*•“”\"„]", " ", text)
    teile = [t for t in re.split(r"\s+", text) if t and not FUELL.match(t) and not re.fullmatch(r"[.,/%-]+", t)]
    name = " ".join(teile).strip(" –.,:;/")
    name = re.sub(r"^-+", "", name)
    return re.sub(r"\s+-\s*", "-", name) if re.search(r"\w-\s+\w", name) else name


def auswerten(woerter):
    """Aus erkannten Wörtern einen Vorschlag machen."""
    zeilen = [z for z in _zeilen(woerter) if len(re.sub(r"[^A-Za-zÄÖÜäöüß]", "", z["text"])) >= 2]
    gesamt = "\n".join(z["text"] for z in zeilen)
    vorschlag = {"name": "", "staerke": "", "einheit": "", "packung": "", "text": gesamt}

    # Stückzahl: größte plausible Angabe „100 Tabletten“ (Zahlen wie „1 Tablette täglich“ fallen raus)
    stueck = [int(m.group(1)) for m in STUECK.finditer(gesamt) if 5 <= int(m.group(1)) <= 1000]
    if stueck:
        vorschlag["packung"] = str(max(stueck))

    # Name: die Zeile mit der größten Schrift, die nach Wörtern aussieht
    kandidaten = []
    for z in zeilen:
        name = _name_saeubern(z["text"])
        buchst = len(re.sub(r"[^A-Za-zÄÖÜäöüß]", "", name))
        if buchst < 3 or z["konf"] < 55:
            continue
        kandidaten.append((z["h"] * min(1.0, buchst / 6), z, name))
    if kandidaten:
        kandidaten.sort(key=lambda k: -k[0])
        _, z, name = kandidaten[0]
        # Zweite Zeile ähnlich großer Schrift direkt darunter gehört oft dazu („Levodopa/Carbidopa“ / „-ratiopharm“)
        for _, z2, n2 in kandidaten[1:]:
            if (abs(z2["h"] - z["h"]) <= 0.35 * z["h"] and 0 < z2["y"] - z["y"] <= 2.2 * z["h"]
                    and len(name) + len(n2) <= 50 and not re.match(r"\d", n2)):
                name = f"{name}{'' if name.endswith('-') or n2.startswith('-') else ' '}{n2}"
                break
        name = name.rstrip("-")
        vorschlag["name"] = name[:60]
        # Stärke und Form zuerst in der Nähe des Namens suchen, sonst im ganzen Text
        nah = "\n".join(x["text"] for x in zeilen if -0.5 * z["h"] <= x["y"] - z["y"] <= 6 * z["h"])
        vorschlag["staerke"] = _staerke(nah)[0] or _staerke(gesamt)[0]
        vorschlag["einheit"] = _form(nah) or _form(gesamt)
    else:
        vorschlag["staerke"] = _staerke(gesamt)[0]
        vorschlag["einheit"] = _form(gesamt)
    return vorschlag


async def erkennen(daten):
    """Foto (JPEG/PNG-Bytes) → Vorschlag. Probiert bei schwachem Ergebnis auch gedrehte Fassungen."""
    if not verfuegbar():
        raise ValueError("Texterkennung (Tesseract) ist im Add-on nicht installiert")
    try:
        bild = _bild_vorbereiten(daten)
    except Exception as e:
        raise ValueError(f"Foto konnte nicht gelesen werden: {e}") from e
    bestes, punkte = None, -1
    for winkel in (0, 90, 270, 180):
        woerter = await _tesseract(bild.rotate(winkel, expand=True) if winkel else bild)
        gut = sum(len(w["text"]) for w in woerter if w["konf"] >= 70)
        if gut > punkte:
            bestes, punkte = woerter, gut
        if gut >= 40:          # genug sicher erkannter Text – Drehung passt
            break
    vorschlag = auswerten(bestes or [])
    _LOGGER.info("Packungstext erkannt: %s | %s | %s | %s", vorschlag["name"], vorschlag["staerke"],
                 vorschlag["einheit"], vorschlag["packung"])
    if not (vorschlag["name"] or vorschlag["staerke"]):
        raise ValueError("Auf dem Foto war kein Text lesbar – bitte die Vorderseite gerade, "
                         "nah und ohne Spiegelung fotografieren")
    return vorschlag
