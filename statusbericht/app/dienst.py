"""
Statusbericht-Dienst: Daten holen, PDF erzeugen, drucken, mailen, aufräumen.
"""

import asyncio
import json
import logging
import os
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import bericht
import drucken
import mail

_LOGGER = logging.getLogger("statusbericht")

ORDNER = os.environ.get("BERICHT_ORDNER", "/share/statusbericht")
AUSWAHL_DATEI = os.environ.get("AUSWAHL_DATEI", "/data/auswahl.json")
DATEINAME = re.compile(r"^statusbericht_(\d{4}-\d{2}-\d{2})\.pdf$")


def dateiname(tag):
    return f"statusbericht_{tag.isoformat()}.pdf"


class Dienst:

    def __init__(self, optionen, ha, session):
        self.optionen = optionen
        self.ha = ha
        self.session = session
        self.tz = ZoneInfo("Europe/Berlin")
        self._sperre = asyncio.Lock()
        self.letzter_lauf = None          # {"zeit", "tag", "ok", "meldung"}
        self.auswahl = self._auswahl_laden()   # gewählte person-Entitäten, leer = alle
        os.makedirs(ORDNER, exist_ok=True)

    async def starten(self):
        try:
            cfg = await self.ha.konfiguration()
            self.tz = ZoneInfo(cfg.get("time_zone") or "Europe/Berlin")
        except Exception as e:
            _LOGGER.warning("Zeitzone aus HA nicht lesbar, nutze Europe/Berlin: %s", e)
        _LOGGER.info("Zeitzone: %s, Berichtsordner: %s", self.tz, ORDNER)

    # --- Personenauswahl (in der Weboberfläche gepflegt) ----------------

    def _auswahl_laden(self):
        try:
            with open(AUSWAHL_DATEI, encoding="utf-8") as f:
                return list(json.load(f).get("personen", []))
        except FileNotFoundError:
            return []
        except Exception as e:
            _LOGGER.warning("Personenauswahl nicht lesbar: %s", e)
            return []

    def auswahl_speichern(self, personen):
        self.auswahl = [p for p in personen if str(p).startswith("person.")]
        tmp = AUSWAHL_DATEI + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"personen": self.auswahl}, f, ensure_ascii=False, indent=2)
        os.replace(tmp, AUSWAHL_DATEI)
        _LOGGER.info("Personenauswahl gespeichert: %s",
                     ", ".join(self.auswahl) or "alle Personen")

    async def personen_liste(self):
        """Alle person-Entitäten mit Anzeigename und Auswahlstatus."""
        liste = []
        for z in await self.ha.zustaende():
            eid = z["entity_id"]
            if eid.startswith("person."):
                liste.append({
                    "entity_id": eid,
                    "name": z.get("attributes", {}).get("friendly_name") or eid,
                    "gewaehlt": (not self.auswahl) or eid in self.auswahl,
                })
        return sorted(liste, key=lambda p: p["name"].lower())

    # --- Hilfen -----------------------------------------------------------

    def heute(self):
        return datetime.now(self.tz).date()

    def gestern(self):
        return self.heute() - timedelta(days=1)

    def pfad(self, tag):
        return os.path.join(ORDNER, dateiname(tag))

    def berichte(self):
        """Alle vorhandenen Berichte, neueste zuerst."""
        liste = []
        for name in os.listdir(ORDNER):
            m = DATEINAME.match(name)
            if m:
                pfad = os.path.join(ORDNER, name)
                liste.append({
                    "datei": name,
                    "datum": m.group(1),
                    "groesse": os.path.getsize(pfad),
                    "erstellt": datetime.fromtimestamp(os.path.getmtime(pfad), self.tz)
                                        .strftime("%d.%m.%Y %H:%M"),
                })
        return sorted(liste, key=lambda x: x["datum"], reverse=True)

    # --- Ablauf -----------------------------------------------------------

    async def erstellen(self, tag: date, drucken_an=None, mailen_an=None):
        """
        Erstellt den Bericht für `tag`. drucken_an/mailen_an:
        None = laut Konfiguration, True/False = erzwingen.
        """
        if drucken_an is None:
            drucken_an = self.optionen.get("drucken", False)
        if mailen_an is None:
            mailen_an = self.optionen.get("mail", False)

        async with self._sperre:
            ergebnis = {"tag": tag.isoformat(), "datei": dateiname(tag),
                        "gedruckt": False, "gemailt": False, "fehler": []}
            try:
                await self._pdf_erzeugen(tag)
            except Exception as e:
                _LOGGER.exception("Bericht für %s fehlgeschlagen", tag)
                ergebnis["fehler"].append(f"Erstellen: {e}")
                return await self._abschluss(ergebnis)

            if drucken_an:
                try:
                    await self.drucken(tag)
                    ergebnis["gedruckt"] = True
                except Exception as e:
                    _LOGGER.error("Drucken fehlgeschlagen: %s", e)
                    ergebnis["fehler"].append(f"Drucken: {e}")

            if mailen_an:
                try:
                    await self.mailen(tag)
                    ergebnis["gemailt"] = True
                except Exception as e:
                    _LOGGER.error("Mailversand fehlgeschlagen: %s", e)
                    ergebnis["fehler"].append(f"E-Mail: {e}")

            return await self._abschluss(ergebnis)

    async def _abschluss(self, ergebnis):
        ok = not ergebnis["fehler"]
        self.letzter_lauf = {
            "zeit": datetime.now(self.tz).strftime("%d.%m.%Y %H:%M"),
            "tag": ergebnis["tag"],
            "ok": ok,
            "meldung": "; ".join(ergebnis["fehler"]) if not ok else "erfolgreich",
        }
        await self.ha.event_ausloesen(
            "statusbericht_fertig" if ok else "statusbericht_fehler", ergebnis)
        return ergebnis

    async def _pdf_erzeugen(self, tag):
        start, ende = bericht.tagesgrenzen(tag, self.tz)

        vorhanden = await self.ha.personen()
        personen_ids = [p for p in self.auswahl if p in vorhanden] or vorhanden
        if not personen_ids:
            raise RuntimeError("Keine person-Entitäten gefunden")

        historie = await self.ha.history(personen_ids, start, ende)
        mindestdauer = int(self.optionen.get("mindestdauer_minuten") or 0) * 60
        personen = []
        for eid in personen_ids:
            personen.append({
                "name": await self.ha.anzeigename(eid),
                "segmente": bericht.kurze_aufenthalte_glaetten(
                    bericht.segmente_berechnen(historie.get(eid, []), start, ende),
                    mindestdauer),
            })

        eigene = {f["ort"]: f["farbe"] for f in self.optionen.get("farben") or []}
        alle_orte = {s[2] for p in personen for s in p["segmente"]}
        farben = bericht.farben_zuordnen(alle_orte, eigene)

        pfad = self.pfad(tag)
        tmp = pfad + ".tmp"
        await asyncio.to_thread(bericht.pdf_erzeugen, tmp, tag, self.tz, personen, farben)
        os.replace(tmp, pfad)
        _LOGGER.info("Bericht erstellt: %s", pfad)
        return pfad

    async def drucken(self, tag):
        pfad = self.pfad(tag)
        if not os.path.exists(pfad):
            raise FileNotFoundError(f"Bericht {dateiname(tag)} nicht vorhanden")
        return await drucken.drucken(self.session, self.optionen, pfad,
                                     f"Statusbericht {tag.strftime('%d.%m.%Y')}")

    async def mailen(self, tag):
        pfad = self.pfad(tag)
        if not os.path.exists(pfad):
            raise FileNotFoundError(f"Bericht {dateiname(tag)} nicht vorhanden")
        wochentag = bericht.WOCHENTAGE[tag.weekday()]
        return await mail.senden(
            self.optionen,
            f"Statusbericht {tag.strftime('%d.%m.%Y')}",
            f"Hallo,\n\nanbei der Statusbericht für {wochentag}, den "
            f"{tag.strftime('%d.%m.%Y')}.\n\n– Home Assistant",
            pfad)

    async def drucker_pruefen(self):
        return await drucken.drucker_info(self.session, self.optionen)

    def aufraeumen(self):
        tage = int(self.optionen.get("aufbewahrung_tage") or 0)
        if tage <= 0:
            return 0
        grenze = (self.heute() - timedelta(days=tage)).isoformat()
        geloescht = 0
        for b in self.berichte():
            if b["datum"] < grenze:
                os.remove(os.path.join(ORDNER, b["datei"]))
                geloescht += 1
        if geloescht:
            _LOGGER.info("%d alte Berichte gelöscht", geloescht)
        return geloescht

    # --- Zeitplan ---------------------------------------------------------

    async def zeitplan(self):
        stunde, minute = (int(x) for x in self.optionen.get("uhrzeit", "05:30").split(":"))
        while True:
            jetzt = datetime.now(self.tz)
            naechster = jetzt.replace(hour=stunde, minute=minute, second=0, microsecond=0)
            if naechster <= jetzt:
                naechster += timedelta(days=1)
                # bei Zeitumstellung neu auf Ortszeit setzen
                naechster = naechster.replace(hour=stunde, minute=minute)
            warten = (naechster.astimezone(bericht.UTC) - jetzt.astimezone(bericht.UTC)).total_seconds()
            _LOGGER.info("Nächster Bericht: %s", naechster.strftime("%d.%m.%Y %H:%M"))
            await asyncio.sleep(max(warten, 1))
            try:
                await self.erstellen(self.gestern())
                self.aufraeumen()
            except Exception:
                _LOGGER.exception("Fehler im Zeitplan")
            await asyncio.sleep(61)
