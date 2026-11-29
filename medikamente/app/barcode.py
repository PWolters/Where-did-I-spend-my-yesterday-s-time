"""
Auswertung gescannter Codes von Medikamentenpackungen.

Unterstützt werden
- der securPharm-DataMatrix-Code im IFA-Format (Datenbezeichner 9N = PPN,
  1T = Charge, D = Verfall, S = Seriennummer),
- derselbe Code im GS1-Format (AI 01 = NTIN, 17 = Verfall, 10 = Charge),
- der PZN-Strichcode (Code 39, „-12345678“, auch alte siebenstellige PZN),
- EAN/GTIN-13 mit NTIN-Präfix 4150.
"""

import re

TRENNER = re.compile(r"[\x1d\x1e\x04]")


def pzn_gueltig(pzn):
    """Prüfziffer einer achtstelligen PZN (Modulo 11)."""
    if not re.fullmatch(r"\d{8}", pzn or ""):
        return False
    summe = sum(int(z) * (i + 1) for i, z in enumerate(pzn[:7]))
    return summe % 11 % 10 == int(pzn[7]) and summe % 11 != 10


def _verfall(jjmmtt):
    """„280531“ → „05/2028“ (Tag 00 = Monatsende)."""
    if not re.fullmatch(r"\d{6}", jjmmtt or ""):
        return None
    return f"{jjmmtt[2:4]}/20{jjmmtt[:2]}"


def _ifa(text):
    ergebnis = {}
    for teil in TRENNER.split(text):
        teil = teil.strip()
        if teil.startswith("[)>"):
            continue
        if teil.startswith("9N") and len(teil) >= 12 and teil[2:4] == "11":
            ergebnis["pzn"] = teil[4:12]
        elif teil.startswith("1T"):
            ergebnis["charge"] = teil[2:]
        elif re.fullmatch(r"D\d{6}", teil):
            ergebnis["verfall"] = _verfall(teil[1:])
    return ergebnis


def _gs1(text):
    ergebnis = {}
    t = text.lstrip("\x1d")
    if t.startswith("]d2") or t.startswith("]C1"):
        t = t[3:]
    feste = {"01": 14, "17": 6, "11": 6, "15": 6}
    while t:
        ai = t[:2]
        if ai in feste:
            wert, t = t[2:2 + feste[ai]], t[2 + feste[ai]:]
            if ai == "01" and wert.startswith("04150"):
                ergebnis["pzn"] = wert[5:13]
            elif ai == "17":
                ergebnis["verfall"] = _verfall(wert)
        elif ai in ("10", "21"):
            teil = t[2:].split("\x1d", 1)
            if ai == "10":
                ergebnis["charge"] = teil[0]
            t = teil[1] if len(teil) > 1 else ""
        else:
            break
        t = t.lstrip("\x1d")
    return ergebnis


def _gs1_klammern(text):
    """GS1 in lesbarer Form: „(01)04150007667365(17)280531(10)ABC12“"""
    ergebnis = {}
    for ai, wert in re.findall(r"\((\d{2})\)([^(]*)", text):
        if ai == "01" and wert.startswith("04150"):
            ergebnis["pzn"] = wert[5:13]
        elif ai == "17":
            ergebnis["verfall"] = _verfall(wert)
        elif ai == "10":
            ergebnis["charge"] = wert
    return ergebnis


# Lesbare Ersatzzeichen, die manche Leser für Steuerzeichen liefern
STEUERBILDER = {"\u241d": "\x1d", "\u241e": "\x1e", "\u2404": "\x04"}


def auswerten(text):
    """Gibt {"pzn", "verfall", "charge"} zurück oder wirft ValueError."""
    text = str(text or "")
    for bild, zeichen in STEUERBILDER.items():
        text = text.replace(bild, zeichen)
    if text.startswith("(01)"):
        ergebnis = _gs1_klammern(text)
        text = ""
    if not text:
        pass
    elif "9N" in text and ("\x1d" in text or text.startswith("[)>")):
        ergebnis = _ifa(text)
    elif re.match(r"^(\]d2|\]C1|\x1d)?01\d{14}", text):
        ergebnis = _gs1(text)
    else:
        roh = text.strip().upper().replace("PZN", "").replace("-", "").replace(" ", "")
        ergebnis = {}
        if re.fullmatch(r"\d{8}", roh):
            ergebnis["pzn"] = roh
        elif re.fullmatch(r"\d{7}", roh):            # alte PZN7 → PZN8
            ergebnis["pzn"] = "0" + roh
        elif re.fullmatch(r"4150\d{9}", roh):         # NTIN als EAN-13
            ergebnis["pzn"] = roh[4:12]
    pzn = ergebnis.get("pzn")
    if not pzn:
        raise ValueError("In diesem Code steht keine PZN – bitte den Strichcode mit „PZN“ "
                         "oder den quadratischen DataMatrix-Code fotografieren")
    if not pzn_gueltig(pzn):
        raise ValueError(f"PZN {pzn} ist ungültig (Prüfziffer) – bitte noch einmal scannen bzw. die Ziffern prüfen")
    return {"pzn": pzn, "verfall": ergebnis.get("verfall"), "charge": ergebnis.get("charge")}
