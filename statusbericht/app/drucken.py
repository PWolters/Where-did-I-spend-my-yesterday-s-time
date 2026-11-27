"""
Drucken – direkt per IPP (ohne CUPS) oder über einen CUPS-Server mit `lp`.
"""

import asyncio
import logging
import struct
from urllib.parse import urlsplit

import aiohttp

_LOGGER = logging.getLogger("statusbericht.drucken")

# IPP-Operationen
PRINT_JOB = 0x0002
GET_PRINTER_ATTRIBUTES = 0x000B

# IPP-Tags
TAG_OPERATION = 0x01
TAG_JOB = 0x02
TAG_ENDE = 0x03
TAG_PRINTER = 0x04
TAG_INTEGER = 0x21
TAG_BOOLEAN = 0x22
TAG_ENUM = 0x23
TAG_NAME = 0x42
TAG_KEYWORD = 0x44
TAG_URI = 0x45
TAG_CHARSET = 0x47
TAG_LANGUAGE = 0x48
TAG_MIME = 0x49

DRUCKER_ZUSTAND = {3: "bereit", 4: "druckt", 5: "angehalten"}


# --------------------------------------------------------------------------
# IPP-Kodierung
# --------------------------------------------------------------------------

def _attribut(tag, name, werte):
    if not isinstance(werte, (list, tuple)):
        werte = [werte]
    daten = b""
    for i, wert in enumerate(werte):
        n = name.encode() if i == 0 else b""
        if isinstance(wert, bool):
            v = b"\x01" if wert else b"\x00"
        elif isinstance(wert, int):
            v = struct.pack(">i", wert)
        else:
            v = str(wert).encode("utf-8")
        daten += struct.pack(">BH", tag, len(n)) + n + struct.pack(">H", len(v)) + v
    return daten


def ipp_anfrage(operation, anfrage_id, attribute, dokument=b""):
    """attribute: Liste aus (tag, name, wert) für die Operation-Gruppe."""
    daten = struct.pack(">BBHI", 2, 0, operation, anfrage_id)
    daten += bytes([TAG_OPERATION])
    for tag, name, wert in attribute:
        daten += _attribut(tag, name, wert)
    daten += bytes([TAG_ENDE])
    return daten + dokument


def ipp_antwort_lesen(daten):
    """Gibt (status, {name: wert oder [werte]}) zurück (alle Gruppen zusammengefasst)."""
    if len(daten) < 8:
        raise ValueError("IPP-Antwort zu kurz")
    _, _, status, _ = struct.unpack(">BBHI", daten[:8])
    pos = 8
    attribute = {}
    letzter_name = None
    while pos < len(daten):
        tag = daten[pos]
        pos += 1
        if tag == TAG_ENDE:
            break
        if tag <= 0x0F:          # Beginn einer neuen Attributgruppe
            continue
        nlen = struct.unpack(">H", daten[pos:pos + 2])[0]
        pos += 2
        name = daten[pos:pos + nlen].decode("utf-8", "replace")
        pos += nlen
        vlen = struct.unpack(">H", daten[pos:pos + 2])[0]
        pos += 2
        roh = daten[pos:pos + vlen]
        pos += vlen

        if tag in (TAG_INTEGER, TAG_ENUM) and vlen == 4:
            wert = struct.unpack(">i", roh)[0]
        elif tag == TAG_BOOLEAN and vlen == 1:
            wert = roh != b"\x00"
        elif 0x40 <= tag <= 0x5F:
            wert = roh.decode("utf-8", "replace")
        else:
            wert = roh.hex()

        if name:
            letzter_name = name
            attribute[name] = wert
        elif letzter_name:       # weiterer Wert desselben Attributs
            bisher = attribute[letzter_name]
            if not isinstance(bisher, list):
                bisher = [bisher]
            bisher.append(wert)
            attribute[letzter_name] = bisher
    return status, attribute


def _http_url(drucker_uri):
    teile = urlsplit(drucker_uri)
    if teile.scheme not in ("ipp", "ipps", "http", "https"):
        raise ValueError(f"Ungültige Drucker-URI: {drucker_uri}")
    schema = "https" if teile.scheme in ("ipps", "https") else "http"
    port = teile.port or 631
    return f"{schema}://{teile.hostname}:{port}{teile.path or '/ipp/print'}"


async def _ipp_senden(session, drucker_uri, nutzlast, timeout=120):
    # Drucker nutzen meist selbstsignierte Zertifikate -> keine Prüfung im LAN
    async with session.post(_http_url(drucker_uri), data=nutzlast,
                            headers={"Content-Type": "application/ipp"},
                            ssl=False,
                            timeout=aiohttp.ClientTimeout(total=timeout)) as r:
        if r.status != 200:
            raise RuntimeError(f"Drucker antwortet mit HTTP {r.status}")
        return ipp_antwort_lesen(await r.read())


def _basis_attribute(drucker_uri):
    return [
        (TAG_CHARSET, "attributes-charset", "utf-8"),
        (TAG_LANGUAGE, "attributes-natural-language", "de"),
        (TAG_URI, "printer-uri", drucker_uri),
        (TAG_NAME, "requesting-user-name", "homeassistant"),
    ]


async def ipp_drucken(session, drucker_uri, pfad, titel):
    with open(pfad, "rb") as f:
        dokument = f.read()
    attr = _basis_attribute(drucker_uri) + [
        (TAG_NAME, "job-name", titel[:255]),
        (TAG_MIME, "document-format", "application/pdf"),
    ]
    status, antwort = await _ipp_senden(session, drucker_uri,
                                        ipp_anfrage(PRINT_JOB, 1, attr, dokument))
    if status >= 0x0100:
        meldung = antwort.get("status-message", "")
        raise RuntimeError(f"Drucker lehnt Auftrag ab (IPP-Status 0x{status:04x}) {meldung}".strip())
    job = antwort.get("job-id")
    _LOGGER.info("Druckauftrag %s an %s gesendet", job, drucker_uri)
    return job


async def ipp_drucker_info(session, drucker_uri):
    attr = _basis_attribute(drucker_uri) + [
        (TAG_KEYWORD, "requested-attributes", [
            "printer-make-and-model", "printer-state", "printer-state-reasons",
            "document-format-supported", "printer-info", "printer-location",
        ]),
    ]
    status, antwort = await _ipp_senden(session, drucker_uri,
                                        ipp_anfrage(GET_PRINTER_ATTRIBUTES, 1, attr),
                                        timeout=15)
    if status >= 0x0100:
        raise RuntimeError(f"Drucker-Abfrage fehlgeschlagen (IPP-Status 0x{status:04x})")

    formate = antwort.get("document-format-supported", [])
    if not isinstance(formate, list):
        formate = [formate]
    gruende = antwort.get("printer-state-reasons", [])
    if not isinstance(gruende, list):
        gruende = [gruende]
    return {
        "modell": antwort.get("printer-make-and-model", "unbekannt"),
        "zustand": DRUCKER_ZUSTAND.get(antwort.get("printer-state"),
                                       str(antwort.get("printer-state"))),
        "meldungen": [g for g in gruende if g != "none"],
        "formate": formate,
        "pdf_moeglich": "application/pdf" in formate,
    }


# --------------------------------------------------------------------------
# CUPS
# --------------------------------------------------------------------------

async def cups_drucken(server, drucker, pfad, titel):
    befehl = ["lp", "-h", server, "-d", drucker, "-t", titel, pfad]
    proc = await asyncio.create_subprocess_exec(
        *befehl, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out, err = await asyncio.wait_for(proc.communicate(), timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"lp fehlgeschlagen: {err.decode().strip() or out.decode().strip()}")
    _LOGGER.info("CUPS: %s", out.decode().strip())
    return out.decode().strip()


async def cups_drucker_info(server, drucker):
    proc = await asyncio.create_subprocess_exec(
        "lpstat", "-h", server, "-p", drucker,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out, err = await asyncio.wait_for(proc.communicate(), timeout=15)
    if proc.returncode != 0:
        raise RuntimeError(err.decode().strip() or "lpstat fehlgeschlagen")
    return {"modell": drucker, "zustand": out.decode().strip(),
            "meldungen": [], "formate": [], "pdf_moeglich": True}


# --------------------------------------------------------------------------
# Einheitliche Schnittstelle
# --------------------------------------------------------------------------

async def drucken(session, optionen, pfad, titel):
    if optionen.get("druckmodus") == "cups":
        if not optionen.get("cups_server") or not optionen.get("cups_drucker"):
            raise RuntimeError("CUPS-Server oder Druckername nicht konfiguriert")
        return await cups_drucken(optionen["cups_server"], optionen["cups_drucker"], pfad, titel)
    if not optionen.get("drucker_uri"):
        raise RuntimeError("Drucker-URI nicht konfiguriert")
    return await ipp_drucken(session, optionen["drucker_uri"], pfad, titel)


async def drucker_info(session, optionen):
    if optionen.get("druckmodus") == "cups":
        return await cups_drucker_info(optionen.get("cups_server", ""),
                                       optionen.get("cups_drucker", ""))
    return await ipp_drucker_info(session, optionen.get("drucker_uri", ""))
