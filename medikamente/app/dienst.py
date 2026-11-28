"""
Medikamente-Dienst: Einnahmen anlegen, erinnern, eskalieren, bestätigen,
Vorrat zählen, Tagebuch abfragen und Sensoren in Home Assistant pflegen.
"""

import asyncio
import json
import logging
import os
import re
from datetime import datetime, timedelta
from urllib.parse import quote
from zoneinfo import ZoneInfo

from db import ZUSTAENDE

_LOGGER = logging.getLogger("medikamente")

# Aktionskennungen in den Mitteilungen der Companion-App
AKTION = re.compile(r"^MEDI_(OK|OKK|SPAETER|SKIP)_(\d{4}-\d{2}-\d{2}T\d{2}:\d{2})$")
AKTION_TAGEBUCH = re.compile(r"^MEDI_TB_(on|off|dyskinesie|schlaf)$")

STUFEN = {
    1: "Erinnerung",
    2: "Kritische Erinnerung",
    3: "Durchsage",
    4: "Anruf",
    5: "Kontakte benachrichtigt",
}

TAKT_SEKUNDEN = 20

# In der Weboberfläche gewählte Einstellungen (Auswahllisten aus Home Assistant)
EINSTELLUNGEN_DATEI = os.environ.get("EINSTELLUNGEN_DATEI", "/data/einstellungen.json")
AUSWAHL_FELDER = {
    "benachrichtigen": "",
    "person": "",
    "durchsage_lautsprecher": [],
    "tts_entity": "",
    "kontakte": [],
    "whatsapp_ich": "",            # eigene Nummer, z. B. +49171…
    "whatsapp_ich_stufe": 0,       # 0 = aus, 1 = mit der Erinnerung, 2 = ab kritisch
    "whatsapp_kontakte": [],       # [{"name": "Barra", "nummer": "+49…"}]
    "whatsapp_knoepfe": False,     # Knöpfe statt Antwort-Text (nicht jede WhatsApp-Version)
    "whatsapp_konto": "",          # entry_id, falls mehrere WhatsApp-Konten eingerichtet sind
}

# Antworten per WhatsApp, die als Bestätigung bzw. „später“ gelten
WA_GENOMMEN = {"genommen", "erledigt", "eingenommen"}
WA_SPAETER = {"später", "spaeter"}
WA_FENSTER_STUNDEN = 4


def wa_nummer(text):
    """Telefonnummer oder WhatsApp-ID → nur Ziffern mit Ländervorwahl."""
    t = str(text or "").split("@")[0].split(":")[0].strip()
    ziffern = re.sub(r"\D", "", t)
    if t.startswith("00"):
        ziffern = ziffern[2:]
    return ziffern


def zahl(wert):
    """1.0 → "1", 0.5 → "½", 1.5 → "1½" """
    wert = float(wert)
    ganz = int(wert)
    rest = round(wert - ganz, 2)
    brueche = {0.25: "¼", 0.5: "½", 0.75: "¾"}
    if rest == 0:
        return str(ganz)
    if rest in brueche:
        return (str(ganz) if ganz else "") + brueche[rest]
    return f"{wert:g}".replace(".", ",")


def einheit_plural(einheit, menge):
    if float(menge) <= 1:
        return einheit
    plural = {"Tablette": "Tabletten", "Kapsel": "Kapseln", "Tropfen": "Tropfen",
              "Hub": "Hübe", "Pflaster": "Pflaster", "Beutel": "Beutel",
              "Ampulle": "Ampullen", "Zäpfchen": "Zäpfchen"}
    return plural.get(einheit, einheit)


def menge_text(menge, einheit):
    return f"{zahl(menge)} {einheit_plural(einheit, menge)}".strip()


def menge_gesprochen(menge, einheit):
    """Menge für die Sprachausgabe, z. B. „eine halbe Tablette“."""
    m = round(float(menge), 2)
    weiblich = einheit in ("Tablette", "Kapsel", "Ampulle")
    woerter = {0.25: "ein Viertel", 0.5: "eine halbe" if weiblich else "ein halb",
               0.75: "drei Viertel", 1: "eine" if weiblich else "ein", 1.5: "eineinhalb",
               2: "zwei", 2.5: "zweieinhalb", 3: "drei", 4: "vier"}
    wort = woerter.get(m, f"{m:g}".replace(".", ","))
    return f"{wort} {einheit_plural(einheit, menge)}"


def slug(text):
    t = text.lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        t = t.replace(a, b)
    return re.sub(r"[^a-z0-9]+", "_", t).strip("_") or "medikament"


class Dienst:

    def __init__(self, optionen, ha, db):
        self.o = dict(optionen)
        self.o.update(self._einstellungen_laden(optionen))
        self.ha = ha
        self.db = db
        self.tz = ZoneInfo("Europe/Berlin")
        self.sperre = asyncio.Lock()
        self.addon_slug = "local_medikamente"
        self._sensor_auffrischen = datetime.min
        self._wa_wartet = {}       # Nummer → {geplant, rolle, zeit}

    async def starten(self):
        try:
            cfg = await self.ha.konfiguration()
            self.tz = ZoneInfo(cfg.get("time_zone") or "Europe/Berlin")
        except Exception as e:
            _LOGGER.warning("Zeitzone aus HA nicht lesbar, nutze Europe/Berlin: %s", e)
        self.addon_slug = await self.ha.addon_slug()
        _LOGGER.info("Zeitzone: %s, Add-on: %s, Mitteilungen an %s",
                     self.tz, self.addon_slug, self.o.get("benachrichtigen"))

    # --- Einstellungen aus der Weboberfläche ------------------------------

    @staticmethod
    def _einstellungen_laden(optionen):
        """Gespeicherte Auswahl laden. Fehlt die Datei, werden Werte aus den
        Add-on-Optionen älterer Versionen übernommen."""
        werte = {k: optionen.get(k, v) for k, v in AUSWAHL_FELDER.items()}
        try:
            with open(EINSTELLUNGEN_DATEI, encoding="utf-8") as f:
                gespeichert = json.load(f)
            werte.update({k: v for k, v in gespeichert.items() if k in AUSWAHL_FELDER})
        except FileNotFoundError:
            pass
        except Exception as e:
            _LOGGER.warning("Einstellungen nicht lesbar: %s", e)
        return werte

    def einstellungen(self):
        return {k: self.o.get(k, v) for k, v in AUSWAHL_FELDER.items()}

    def einstellungen_speichern(self, werte):
        neu = self.einstellungen()
        for k, standard in AUSWAHL_FELDER.items():
            if k not in werte:
                continue
            wert = werte[k]
            if k == "whatsapp_kontakte":
                if not isinstance(wert, list):
                    raise ValueError("WhatsApp-Kontakte müssen eine Liste sein")
                liste = []
                for eintrag in wert:
                    nummer = str((eintrag or {}).get("nummer") or "").strip()
                    if not nummer:
                        continue
                    if not _wa_gueltig(nummer):
                        raise ValueError(f"WhatsApp-Nummer bitte international, z. B. +49171…: {nummer}")
                    liste.append({"name": str(eintrag.get("name") or "").strip()[:40],
                                  "nummer": nummer})
                neu[k] = liste
                continue
            if isinstance(standard, bool):
                neu[k] = bool(wert)
                continue
            if isinstance(standard, int):
                neu[k] = int(wert or 0)
                if neu[k] not in (0, 1, 2):
                    raise ValueError("Ungültige WhatsApp-Stufe")
                continue
            if isinstance(standard, list):
                if not isinstance(wert, list):
                    raise ValueError(f"{k} muss eine Liste sein")
                wert = [str(x) for x in wert if str(x).strip()]
            else:
                wert = str(wert or "").strip()
            neu[k] = wert
        if neu["benachrichtigen"] and not neu["benachrichtigen"].startswith("notify."):
            raise ValueError("Ungültiger Benachrichtigungsdienst")
        if any(not k.startswith("notify.") for k in neu["kontakte"]):
            raise ValueError("Ungültiger Kontakt")
        if any(not m.startswith("media_player.") for m in neu["durchsage_lautsprecher"]):
            raise ValueError("Ungültiger Lautsprecher")
        if neu["whatsapp_ich"] and not _wa_gueltig(neu["whatsapp_ich"]):
            raise ValueError("Eigene WhatsApp-Nummer bitte international, z. B. +49171…")
        tmp = EINSTELLUNGEN_DATEI + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(neu, f, ensure_ascii=False, indent=2)
        os.replace(tmp, EINSTELLUNGEN_DATEI)
        self.o.update(neu)
        _LOGGER.info("Einstellungen gespeichert: %s", json.dumps(neu, ensure_ascii=False))
        return neu

    async def auswahllisten(self):
        """Notify-Dienste, Lautsprecher, Personen und TTS-Dienste aus Home Assistant."""
        zustaende = await self.ha.zustaende()
        namen = {z["entity_id"]: z.get("attributes", {}).get("friendly_name") or z["entity_id"]
                 for z in zustaende}

        sonos = set()
        try:
            # Kompakte Liste (ei = entity_id, pl = platform, lb = labels) – das volle
            # Register kann viele MB groß sein.
            antwort = await self.ha.ws_befehl("config/entity_registry/list_for_display")
            eintraege = antwort.get("entities", []) if isinstance(antwort, dict) else antwort or []
            for e in eintraege:
                eid = e.get("ei") or e.get("entity_id")
                plattform = e.get("pl") or e.get("platform")
                labels = [str(x).lower() for x in (e.get("lb") or e.get("labels") or [])]
                if eid and (plattform == "sonos" or "sonos" in labels):
                    sonos.add(eid)
        except Exception as e:
            _LOGGER.warning("Entitätsregister nicht lesbar (Sonos-Erkennung): %s", e)

        lautsprecher = sorted(
            ({"id": eid, "name": namen[eid], "sonos": eid in sonos}
             for eid in namen if eid.startswith("media_player.")),
            key=lambda x: (not x["sonos"], x["name"].lower()))

        notify = []
        whatsapp = False
        for domain in await self.ha.dienste():
            if domain.get("domain") == "whatsapp":
                whatsapp = "send_message" in (domain.get("services") or {})
            if domain.get("domain") != "notify":
                continue
            for dienst in sorted(domain.get("services") or {}):
                if dienst in ("notify", "persistent_notification", "send_message"):
                    continue
                notify.append({"id": f"notify.{dienst}", "name": _notify_name(dienst),
                               "app": dienst.startswith("mobile_app_")})
        notify.sort(key=lambda x: (not x["app"], x["name"].lower()))

        konten = []
        if whatsapp:
            try:
                for e in await self.ha.ws_befehl("config_entries/get", domain="whatsapp"):
                    konten.append({"id": e.get("entry_id"), "name": e.get("title") or e.get("entry_id"),
                                   "aktiv": e.get("state") == "loaded"})
            except Exception as e:
                _LOGGER.warning("WhatsApp-Konten nicht lesbar: %s", e)

        return {
            "notify": notify,
            "whatsapp_konten": konten,
            "lautsprecher": lautsprecher,
            "personen": sorted(({"id": e, "name": n} for e, n in namen.items()
                                if e.startswith("person.")), key=lambda x: x["name"].lower()),
            "whatsapp": whatsapp,
            "tts": sorted(({"id": e, "name": n} for e, n in namen.items()
                           if e.startswith("tts.")), key=lambda x: x["name"].lower()),
        }

    # --- Zeit -------------------------------------------------------------

    def jetzt(self):
        return datetime.now(self.tz).replace(microsecond=0)

    def text(self, dt):
        return dt.strftime("%Y-%m-%dT%H:%M:%S")

    def lokal(self, text):
        return datetime.fromisoformat(text).replace(tzinfo=self.tz)

    @staticmethod
    def uhr(text):
        return text[11:16]

    # --- Einnahmen anlegen ------------------------------------------------

    def einnahmen_erzeugen(self, jetzt):
        heute = jetzt.date()
        tag = str(heute.weekday())
        for eintrag in self.db.plan():
            if tag not in eintrag["wochentage"]:
                continue
            geplant = f"{heute.isoformat()}T{eintrag['uhrzeit']}"
            # Nur Einnahmen nach dem Anlegen/Ändern des Planeintrags erinnern
            if geplant + ":00" <= eintrag["erstellt"]:
                continue
            self.db.einnahme_anlegen(geplant, eintrag)

    # --- Texte ------------------------------------------------------------

    def _medikamentliste(self, zeilen):
        return [f"{menge_text(z['menge'], z['einheit'])} {z['name']}" for z in zeilen]

    def _essen_hinweise(self, zeilen):
        nachher = vorher = 0
        hinweise = []
        for z in zeilen:
            m = self.db.medikament(z["medikament_id"]) or {}
            nachher = max(nachher, int(m.get("essen_nachher_min") or 0))
            vorher = max(vorher, int(m.get("essen_vorher_min") or 0))
            if m.get("hinweis"):
                hinweise.append(f"{m['name']}: {m['hinweis']}")
        return vorher, nachher, hinweise

    def _erinnerungstext(self, zeilen):
        teile = self._medikamentliste(zeilen)
        _, nachher, hinweise = self._essen_hinweise(zeilen)
        if nachher:
            teile.append(f"Danach {nachher} Min. nichts essen.")
        teile.extend(hinweise)
        return "\n".join(teile)

    def _gesprochen(self, zeilen):
        liste = [f"{menge_gesprochen(z['menge'], z['einheit'])} {z['name']}" for z in zeilen]
        if len(liste) > 1:
            return ", ".join(liste[:-1]) + " und " + liste[-1]
        return liste[0]

    def _anrede(self):
        name = (self.o.get("name") or "").strip()
        return f"{name}, " if name else ""

    def _panel_url(self):
        # Seitenleisten-Eintrag des Add-ons: Pfad = Slug (z. B. /abc123_medikamente).
        # Der alte Pfad /hassio/ingress/<slug> führt in der Companion-App zu
        # „Verbindung wurde getrennt“.
        return f"/{self.addon_slug}"

    # --- Mitteilungen -----------------------------------------------------

    def _notify_dienst(self, ziel):
        domain, _, dienst = ziel.partition(".")
        return dienst if domain == "notify" else ziel

    async def push(self, ziel, titel, text, tag, aktionen=None, kritisch=False,
                   zeitkritisch=True):
        if not ziel:
            _LOGGER.warning("Keine Mitteilung gesendet – in den Einstellungen ist kein "
                            "Benachrichtigungsdienst gewählt (%s)", titel)
            return False
        daten = {"tag": tag, "group": "medikamente", "url": self._panel_url(),
                 "clickAction": self._panel_url()}
        if aktionen:
            daten["actions"] = [{"action": a, "title": t} for a, t in aktionen]
        if kritisch:
            daten["push"] = {"sound": {"name": "default", "critical": 1, "volume": 1.0},
                             "interruption-level": "critical"}
            daten["ttl"] = 0
            daten["priority"] = "high"
            daten["channel"] = "alarm_stream"
        elif zeitkritisch:
            daten["push"] = {"interruption-level": "time-sensitive"}
            daten["ttl"] = 0
            daten["priority"] = "high"
        return await self.ha.dienst_sicher("notify", self._notify_dienst(ziel),
                                           {"title": titel, "message": text, "data": daten})

    async def push_loeschen(self, ziel, tag):
        if not ziel:
            return
        await self.ha.dienst_sicher("notify", self._notify_dienst(ziel),
                                    {"message": "clear_notification", "data": {"tag": tag}})

    def _aktionen(self, geplant, kontakt=False):
        if kontakt:
            name = (self.o.get("name") or "").strip()
            return [(f"MEDI_OKK_{geplant}", f"Für {name} bestätigen" if name else "Bestätigen")]
        return [(f"MEDI_OK_{geplant}", "✅ Genommen"),
                (f"MEDI_SPAETER_{geplant}", f"⏰ In {self.o.get('schlummern_minuten', 10)} Min."),
                (f"MEDI_SKIP_{geplant}", "Auslassen")]

    # --- Eskalationsstufen ------------------------------------------------

    def _stufen(self):
        """Aktive Stufen als Liste (nummer, minuten)."""
        o = self.o
        stufen = [(1, 0)]
        if o.get("stufe_kritisch_minuten"):
            stufen.append((2, int(o["stufe_kritisch_minuten"])))
        if o.get("stufe_durchsage_minuten") and o.get("durchsage_lautsprecher") \
                and o.get("tts_entity"):
            stufen.append((3, int(o["stufe_durchsage_minuten"])))
        if o.get("stufe_anruf_minuten") and o.get("anruf_modus", "aus") != "aus":
            stufen.append((4, int(o["stufe_anruf_minuten"])))
        if o.get("stufe_kontakte_minuten") and (o.get("kontakte") or o.get("whatsapp_kontakte")):
            stufen.append((5, int(o["stufe_kontakte_minuten"])))
        return stufen

    async def _stufe_ausfuehren(self, nr, geplant, zeilen):
        titel = f"💊 Medikamente {self.uhr(geplant)}"
        text = self._erinnerungstext(zeilen)
        tag = f"medi_{geplant}"
        ziel = self.o.get("benachrichtigen", "")
        if nr == 1:
            await self.push(ziel, titel, text, tag, self._aktionen(geplant))
        elif nr == 2:
            await self.push(ziel, titel, "Noch nicht bestätigt!\n" + text, tag,
                            self._aktionen(geplant), kritisch=True)
        elif nr == 3:
            await self._durchsage(geplant, zeilen)
        elif nr == 4:
            await self._anruf(geplant, zeilen)
        elif nr == 5:
            await self._kontakte(geplant, zeilen)
        if nr == int(self.o.get("whatsapp_ich_stufe") or 0) and self.o.get("whatsapp_ich"):
            await self._whatsapp_ich(geplant, zeilen)
        await self.ha.event_ausloesen("medikamente_erinnerung", {
            "geplant": geplant, "stufe": nr, "stufe_name": STUFEN[nr],
            "medikamente": self._medikamentliste(zeilen)})
        _LOGGER.info("Einnahme %s: %s", geplant, STUFEN[nr])

    async def _durchsage(self, geplant, zeilen):
        o = self.o
        person = (o.get("person") or "").strip()
        if o.get("durchsage_nur_zuhause") and person:
            try:
                if (await self.ha.zustand(person)).get("state") != "home":
                    _LOGGER.info("Durchsage übersprungen – %s ist nicht zu Hause", person)
                    return
            except Exception as e:
                _LOGGER.warning("Zustand von %s nicht lesbar: %s", person, e)
        satz = (f"{self._anrede()}es ist Zeit für deine Medikamente von "
                f"{self.uhr(geplant)} Uhr: {self._gesprochen(zeilen)}. "
                f"Bitte bestätige die Einnahme.")
        tts = o.get("tts_entity") or ""
        sprache = o.get("tts_sprache") or "de-DE"
        medium = f"media-source://tts/{tts}?message={quote(satz)}&language={quote(sprache)}"
        await self.ha.dienst_sicher("media_player", "play_media", {
            "entity_id": o["durchsage_lautsprecher"],
            "media_content_id": medium,
            "media_content_type": "music",
            "announce": True,
        })

    async def _anruf(self, geplant, zeilen):
        o = self.o
        satz = (f"Hallo {o.get('name') or ''}. Hier ist Home Assistant. Deine Medikamente von "
                f"{self.uhr(geplant)} Uhr sind noch nicht bestätigt: "
                f"{self._gesprochen(zeilen)}. Drücke die 1, wenn du sie genommen hast. "
                f"Drücke die 2, wenn ich dich in {o.get('schlummern_minuten', 10)} "
                f"Minuten noch einmal erinnern soll.")
        if o.get("anruf_modus") == "skript":
            skript = (o.get("anruf_skript") or "").strip()
            if not skript:
                _LOGGER.error("Anruf: kein Skript eingetragen")
                return
            await self.ha.dienst_sicher("script", "turn_on", {
                "entity_id": skript,
                "variables": {"nachricht": satz, "prioritaet": "critical",
                              "geplant": geplant,
                              "medikamente": self._medikamentliste(zeilen)}})
            return
        nummer = (o.get("anruf_nummer") or "").strip()
        if not nummer:
            _LOGGER.error("Anruf: keine Nummer eingetragen")
            return

        def stdin(aktion):
            return {"domain": "hassio", "service": "addon_stdin",
                    "service_data": {"addon": self.addon_slug,
                                     "input": {"aktion": aktion, "geplant": geplant,
                                               "quelle": "anruf"}}}

        await self.ha.dienst_sicher("hassio", "addon_stdin", {
            "addon": o.get("ha_sip_addon") or "c7744bff_ha-sip",
            "input": {
                "command": "dial",
                "number": nummer,
                "ring_timeout": 45,
                "menu": {
                    "message": satz,
                    "language": (o.get("tts_sprache") or "de-DE")[:2],
                    "timeout": 30,
                    "choices": {
                        "1": {"message": "Danke. Die Einnahme ist bestätigt. Tschüss.",
                              "action": stdin("genommen"), "post_action": "hangup"},
                        "2": {"message": "Alles klar, ich erinnere dich gleich noch einmal.",
                              "action": stdin("spaeter"), "post_action": "hangup"},
                    },
                },
            },
        })

    async def _kontakte(self, geplant, zeilen):
        name = (self.o.get("name") or "").strip() or "Die Einnahme"
        minuten = int((self.jetzt() - self.lokal(geplant)).total_seconds() // 60)
        text = (f"{name} hat die Medikamente von {self.uhr(geplant)} Uhr seit {minuten} Min. "
                f"nicht bestätigt:\n" + "\n".join(self._medikamentliste(zeilen)))
        for kontakt in self.o.get("kontakte") or []:
            await self.push(kontakt, "⚠️ Medikamente nicht bestätigt", text,
                            f"medi_k_{geplant}", self._aktionen(geplant, kontakt=True),
                            kritisch=True)
        for k in self.o.get("whatsapp_kontakte") or []:
            anrede = f"Hallo {k['name']}, " if k.get("name") else ""
            await self.whatsapp(
                k["nummer"], f"⚠️ {anrede}{text}", geplant, rolle="kontakt",
                hinweis="Antworte mit *genommen*, sobald die Medikamente genommen sind.",
                knoepfe=[(f"MEDI_OKK_{geplant}", "✅ Genommen")])

    # --- WhatsApp ---------------------------------------------------------

    async def whatsapp(self, nummer, text, geplant=None, rolle=None, hinweis="", knoepfe=None):
        """Sendet über die WhatsApp-Integration (FaserF/ha-whatsapp).
        Mit geplant/rolle wird gemerkt, dass von dieser Nummer eine Antwort kommen darf."""
        nummer = str(nummer).strip()
        if "@g.us" not in nummer:
            nummer = "+" + wa_nummer(nummer)      # „+49 171 …“ → „+49171…“
        konto = {"account": self.o["whatsapp_konto"]} if self.o.get("whatsapp_konto") else {}
        if knoepfe and self.o.get("whatsapp_knoepfe"):
            ok = await self.ha.dienst_sicher("whatsapp", "send_buttons", {
                **konto, "target": nummer, "message": text, "footer": "Medikamente",
                "buttons": [{"id": i, "displayText": t} for i, t in knoepfe]})
            if not ok:       # Knöpfe nicht unterstützt → normale Nachricht
                ok = await self.ha.dienst_sicher("whatsapp", "send_message", {
                    **konto, "target": nummer, "message": text + (f"\n\n{hinweis}" if hinweis else "")})
        else:
            ok = await self.ha.dienst_sicher("whatsapp", "send_message", {
                **konto, "target": nummer, "message": text + (f"\n\n{hinweis}" if hinweis else "")})
        if ok and geplant and rolle:
            self._wa_wartet[wa_nummer(nummer)] = {"geplant": geplant, "rolle": rolle,
                                                  "ziel": nummer, "zeit": self.jetzt()}
        return ok

    async def _whatsapp_ich(self, geplant, zeilen):
        _, nachher, _ = self._essen_hinweise(zeilen)
        text = (f"💊 *Medikamente {self.uhr(geplant)} Uhr*\n"
                + "\n".join(self._medikamentliste(zeilen))
                + (f"\nDanach {nachher} Min. nichts essen." if nachher else ""))
        await self.whatsapp(self.o["whatsapp_ich"], text, geplant, rolle="ich",
                            hinweis="Antworte mit *genommen* oder *später*.",
                            knoepfe=[(f"MEDI_OK_{geplant}", "✅ Genommen"),
                                     (f"MEDI_SPAETER_{geplant}", "⏰ Später")])

    async def _whatsapp_kontakte_info(self, text):
        for k in self.o.get("whatsapp_kontakte") or []:
            await self.whatsapp(k["nummer"], text)

    async def whatsapp_antwort(self, daten):
        """Antwort aus whatsapp_message_received auswerten."""
        nummer = wa_nummer(daten.get("from"))
        wartet = self._wa_wartet.get(nummer)
        if not wartet:
            return
        if self.jetzt() - wartet["zeit"] > timedelta(hours=WA_FENSTER_STUNDEN):
            self._wa_wartet.pop(nummer, None)
            return
        befehl = None
        geplant = wartet["geplant"]
        knopf = str(daten.get("buttonId") or daten.get("selectedId") or "")
        m = AKTION.match(knopf)
        if m:
            befehl, geplant = ("genommen" if m.group(1) in ("OK", "OKK") else
                               "spaeter" if m.group(1) == "SPAETER" else None), m.group(2)
        else:
            inhalt = re.sub(r"[^\wäöüß]", " ", str(daten.get("content") or "").lower()).split()
            if len(inhalt) <= 3:
                if WA_GENOMMEN & set(inhalt):
                    befehl = "genommen"
                elif WA_SPAETER & set(inhalt) and wartet["rolle"] == "ich":
                    befehl = "spaeter"
        if not befehl:
            return
        if not self.db.termin_offen(geplant):
            await self.whatsapp(wartet["ziel"], f"Die Medikamente von {self.uhr(geplant)} Uhr "
                                                   f"sind bereits erledigt.")
            self._wa_wartet.pop(nummer, None)
            return
        quelle = "whatsapp" if wartet["rolle"] == "ich" else "kontakt"
        if befehl == "genommen":
            await self.genommen(geplant, quelle)
            await self.whatsapp(wartet["ziel"], f"✅ Bestätigt: Medikamente von "
                                                f"{self.uhr(geplant)} Uhr.")
            for n in [n for n, w in self._wa_wartet.items() if w["geplant"] == geplant]:
                self._wa_wartet.pop(n, None)
        else:
            await self.spaeter(geplant, quelle)
            await self.whatsapp(wartet["ziel"], f"⏰ Ok, ich erinnere in "
                                                   f"{self.o.get('schlummern_minuten', 10)} Min. noch einmal.")

    # --- Takt -------------------------------------------------------------

    async def takt(self):
        while True:
            try:
                async with self.sperre:
                    await self._takt_einmal()
            except Exception:
                _LOGGER.exception("Fehler im Takt")
            await asyncio.sleep(TAKT_SEKUNDEN)

    async def _takt_einmal(self):
        jetzt = self.jetzt()
        jetzt_t = self.text(jetzt)
        self.einnahmen_erzeugen(jetzt)

        await self._vorab(jetzt)

        # Fällige, offene Einnahmen je Zeitpunkt eskalieren
        gruppen = {}
        for z in self.db.offene_bis(jetzt_t):
            gruppen.setdefault(z["geplant"], []).append(z)
        for geplant, zeilen in gruppen.items():
            await self._eskalieren(jetzt, geplant, zeilen)

        for t in self.db.faellige_termine(jetzt_t):
            self.db.termin_erledigt(t["id"])
            if self.lokal(t["zeit"]) > jetzt - timedelta(minutes=30):
                await self.push(self.o.get("benachrichtigen", ""), t["titel"], t["text"],
                                f"medi_termin_{t['id']}", zeitkritisch=False)

        await self._vorrat_pruefen(jetzt)
        await self._tagebuch_abfragen(jetzt)
        if jetzt.hour == 3 and jetzt.minute == 0:
            self.db.aufraeumen(self.text(jetzt - timedelta(days=14)))
        await self.sensoren(jetzt)

    async def _eskalieren(self, jetzt, geplant, zeilen):
        o = self.o
        geplant_dt = self.lokal(geplant)
        # Nach der Höchstdauer als verpasst abschließen
        if jetzt - geplant_dt >= timedelta(minutes=int(o.get("verpasst_nach_minuten", 120))):
            await self._verpasst(geplant, zeilen)
            return

        start = self.lokal(max(z["start"] or geplant for z in zeilen))
        if jetzt < start:
            return                      # „Später“ läuft noch
        vergangen = (jetzt - start).total_seconds() / 60
        stufe = min(z["stufe"] for z in zeilen)
        neu = [nr for nr, minuten in self._stufen() if nr > stufe and vergangen >= minuten]
        jetzt_t = self.text(jetzt)
        for nr in neu:
            await self._stufe_ausfuehren(nr, geplant, zeilen)
        if neu:
            self.db.ausfuehren("UPDATE einnahmen SET stufe = ?, letzte_meldung = ? "
                               "WHERE geplant = ? AND status = 'offen'",
                               max(neu), jetzt_t, geplant)
            return

        # Erinnerung wiederholen, solange nichts bestätigt ist
        wdh = int(o.get("wiederholen_minuten") or 0)
        letzte = max((z["letzte_meldung"] for z in zeilen if z["letzte_meldung"]), default=None)
        if wdh and letzte and jetzt - self.lokal(letzte) >= timedelta(minutes=wdh):
            kritisch = stufe >= 2
            text = self._erinnerungstext(zeilen)
            if kritisch:
                text = "Noch nicht bestätigt!\n" + text
            await self.push(o.get("benachrichtigen", ""), f"💊 Medikamente {self.uhr(geplant)}", text,
                            f"medi_{geplant}", self._aktionen(geplant), kritisch=kritisch)
            self.db.ausfuehren("UPDATE einnahmen SET letzte_meldung = ? "
                               "WHERE geplant = ? AND status = 'offen'", jetzt_t, geplant)

    async def _verpasst(self, geplant, zeilen):
        self.db.ausfuehren("UPDATE einnahmen SET status = 'verpasst' "
                           "WHERE geplant = ? AND status = 'offen'", geplant)
        await self._mitteilungen_loeschen(geplant, zeilen)
        await self.push(self.o.get("benachrichtigen", ""), f"Medikamente {self.uhr(geplant)} verpasst",
                        "Nicht bestätigt – als verpasst eingetragen. Bei Unsicherheit, ob "
                        "nachgenommen werden soll, bitte an den ärztlichen Plan halten.\n"
                        + "\n".join(self._medikamentliste(zeilen)),
                        f"medi_{geplant}", zeitkritisch=False)
        if max(z["stufe"] for z in zeilen) >= 5:
            name = (self.o.get("name") or "").strip() or "Die Einnahme"
            await self._whatsapp_kontakte_info(
                f"❌ {name}: Medikamente von {self.uhr(geplant)} Uhr wurden nicht bestätigt "
                f"und sind als verpasst eingetragen.")
        await self.ha.event_ausloesen("medikamente_verpasst", {
            "geplant": geplant, "medikamente": self._medikamentliste(zeilen)})
        _LOGGER.warning("Einnahme %s als verpasst eingetragen", geplant)

    async def _mitteilungen_loeschen(self, geplant, zeilen):
        await self.push_loeschen(self.o.get("benachrichtigen", ""), f"medi_{geplant}")
        if max(z["stufe"] for z in zeilen) >= 5:
            for kontakt in self.o.get("kontakte") or []:
                await self.push_loeschen(kontakt, f"medi_k_{geplant}")

    async def _vorab(self, jetzt):
        """Hinweis vor der Einnahme, ab wann nichts mehr gegessen werden soll."""
        if not self.o.get("vorab_erinnerung"):
            return
        bis = self.text(jetzt + timedelta(hours=3))
        gruppen = {}
        for z in self.db.alle("SELECT * FROM einnahmen WHERE status = 'offen' AND geplant > ? "
                              "AND geplant <= ?", self.text(jetzt), bis):
            gruppen.setdefault(z["geplant"], []).append(z)
        for geplant, zeilen in gruppen.items():
            vorher, _, _ = self._essen_hinweise(zeilen)
            if not vorher:
                continue
            zeitpunkt = self.lokal(geplant) - timedelta(minutes=vorher)
            schluessel = f"vorab_{geplant}"
            if zeitpunkt <= jetzt < zeitpunkt + timedelta(minutes=10) \
                    and not self.db.schon_gesendet(schluessel):
                self.db.als_gesendet(schluessel, self.text(jetzt))
                await self.push(self.o.get("benachrichtigen", ""), "🍽️ Jetzt nichts mehr essen",
                                f"Um {self.uhr(geplant)} Uhr sind die Medikamente dran:\n"
                                + "\n".join(self._medikamentliste(zeilen)),
                                f"medi_vorab_{geplant}", zeitkritisch=False)

    # --- Bestätigen -------------------------------------------------------

    async def genommen(self, geplant=None, quelle="web"):
        """Bestätigt die Einnahme zu einem Zeitpunkt – ohne Angabe alle fälligen."""
        async with self.sperre:
            jetzt = self.jetzt()
            jetzt_t = self.text(jetzt)
            if geplant:
                zeilen = self.db.termin_offen(geplant)
            else:
                # alles Fällige plus das, was in den nächsten 30 Minuten ansteht
                zeilen = self.db.offene_bis(self.text(jetzt + timedelta(minutes=30)))
            if not zeilen:
                return 0
            gruppen = {}
            for z in zeilen:
                gruppen.setdefault(z["geplant"], []).append(z)
            for g, gz in gruppen.items():
                for z in gz:
                    self.db.ausfuehren("UPDATE einnahmen SET status = 'genommen', zeitpunkt = ?, "
                                       "quelle = ? WHERE id = ?", jetzt_t, quelle, z["id"])
                    self.db.vorrat_aendern(z["medikament_id"], -float(z["menge"]))
                await self._mitteilungen_loeschen(g, gz)
                _, nachher, _ = self._essen_hinweise(gz)
                if nachher:
                    self.db.termin_anlegen(self.text(jetzt + timedelta(minutes=nachher)), "essen",
                                           "🍽️ Essen wieder möglich",
                                           f"Die Medikamente von {self.uhr(g)} Uhr hast du vor "
                                           f"{nachher} Min. genommen.")
                if max(z["stufe"] for z in gz) >= 5:
                    name = (self.o.get("name") or "").strip() or "Die Einnahme"
                    for kontakt in self.o.get("kontakte") or []:
                        await self.push(kontakt, "✅ Medikamente genommen",
                                        f"{name}: Medikamente von {self.uhr(g)} Uhr bestätigt.",
                                        f"medi_k_ok_{g}", zeitkritisch=False)
                    if quelle != "kontakt":
                        await self._whatsapp_kontakte_info(
                            f"✅ {name}: Medikamente von {self.uhr(g)} Uhr bestätigt.")
                await self.ha.event_ausloesen("medikamente_genommen", {
                    "geplant": g, "quelle": quelle,
                    "verspaetung_minuten": int((jetzt - self.lokal(g)).total_seconds() // 60),
                    "medikamente": self._medikamentliste(gz)})
                _LOGGER.info("Einnahme %s bestätigt (%s)", g, quelle)
            await self.sensoren(jetzt, erzwingen=True)
            return len(zeilen)

    async def einzeln(self, einnahme_id, status, quelle="web"):
        """Status einer einzelnen Einnahme setzen (genommen / ausgelassen / offen)."""
        async with self.sperre:
            z = self.db.eine("SELECT * FROM einnahmen WHERE id = ?", einnahme_id)
            if not z:
                raise ValueError("Einnahme nicht gefunden")
            jetzt = self.jetzt()
            alt = z["status"]
            if status == alt:
                return
            if alt == "genommen":
                self.db.vorrat_aendern(z["medikament_id"], float(z["menge"]))
            if status == "genommen":
                self.db.vorrat_aendern(z["medikament_id"], -float(z["menge"]))
            if status == "offen":
                # Wieder offen: Erinnerung beginnt neu bei Stufe 1 statt sofort
                # mit der nächsten Eskalationsstufe weiterzumachen.
                self.db.ausfuehren("UPDATE einnahmen SET status = 'offen', zeitpunkt = NULL, "
                                   "quelle = ?, stufe = 0, letzte_meldung = NULL, start = ? "
                                   "WHERE id = ?", quelle, self.text(jetzt), einnahme_id)
                _LOGGER.info("Einnahme %s (%s) wieder offen (%s)", z["geplant"], z["name"], quelle)
            else:
                self.db.ausfuehren("UPDATE einnahmen SET status = ?, zeitpunkt = ?, quelle = ? "
                                   "WHERE id = ?", status, self.text(jetzt), quelle, einnahme_id)
                _LOGGER.info("Einnahme %s (%s): %s (%s)", z["geplant"], z["name"], status, quelle)
            if z["geplant"] and not self.db.termin_offen(z["geplant"]):
                await self._mitteilungen_loeschen(z["geplant"], [z])
            await self.sensoren(jetzt, erzwingen=True)

    async def spaeter(self, geplant=None, quelle="web"):
        async with self.sperre:
            jetzt = self.jetzt()
            minuten = int(self.o.get("schlummern_minuten") or 10)
            start = self.text(jetzt + timedelta(minutes=minuten))
            if geplant:
                zeilen = self.db.termin_offen(geplant)
            else:
                zeilen = self.db.offene_bis(self.text(jetzt))
            for g in {z["geplant"] for z in zeilen}:
                self.db.ausfuehren("UPDATE einnahmen SET start = ?, stufe = 0, "
                                   "letzte_meldung = NULL WHERE geplant = ? AND status = 'offen'",
                                   start, g)
                await self._mitteilungen_loeschen(g, [z for z in zeilen if z["geplant"] == g])
                _LOGGER.info("Einnahme %s: später erinnern (%d Min., %s)", g, minuten, quelle)
            return len(zeilen)

    async def auslassen(self, geplant, quelle="web"):
        async with self.sperre:
            zeilen = self.db.termin_offen(geplant)
            self.db.ausfuehren("UPDATE einnahmen SET status = 'ausgelassen', zeitpunkt = ?, "
                               "quelle = ? WHERE geplant = ? AND status = 'offen'",
                               self.text(self.jetzt()), quelle, geplant)
            if zeilen:
                await self._mitteilungen_loeschen(geplant, zeilen)
                await self.ha.event_ausloesen("medikamente_ausgelassen", {
                    "geplant": geplant, "medikamente": self._medikamentliste(zeilen)})
            return len(zeilen)

    async def zusaetzlich(self, medikament_id, menge, notiz="", quelle="web"):
        """Einnahme außerhalb des Plans (z. B. Bedarfsdosis)."""
        m = self.db.medikament(medikament_id)
        if not m:
            raise ValueError("Medikament nicht gefunden")
        async with self.sperre:
            jetzt = self.text(self.jetzt())
            self.db.ausfuehren(
                "INSERT INTO einnahmen (geplant, plan_id, medikament_id, name, menge, einheit, "
                "status, zeitpunkt, quelle) VALUES (NULL, NULL, ?, ?, ?, ?, 'genommen', ?, ?)",
                medikament_id, (m["name"] + " " + m["staerke"]).strip(), menge, m["einheit"],
                jetzt, quelle)
            self.db.vorrat_aendern(medikament_id, -float(menge))
            if notiz:
                self.db.tagebuch_eintragen(jetzt, "notiz", f"Zusätzlich {m['name']}: {notiz}")
        await self.ha.event_ausloesen("medikamente_genommen", {
            "geplant": None, "quelle": quelle, "zusaetzlich": True,
            "medikamente": [f"{menge_text(menge, m['einheit'])} {m['name']}"]})

    async def tagebuch(self, zustand, notiz="", quelle="web"):
        if zustand not in ZUSTAENDE and zustand != "notiz":
            raise ValueError(f"Unbekannter Zustand: {zustand}")
        jetzt = self.jetzt()
        self.db.tagebuch_eintragen(self.text(jetzt), zustand, notiz)
        await self.ha.event_ausloesen("medikamente_tagebuch",
                                      {"zustand": zustand, "notiz": notiz, "quelle": quelle})
        await self.push_loeschen(self.o.get("benachrichtigen", ""), "medi_tagebuch")
        await self.sensoren(jetzt, erzwingen=True)

    # --- Zurücksetzen -----------------------------------------------------

    async def zuruecksetzen(self, alles=False, vorrat_zurueck=True):
        """Löscht Einnahmen, Tagebuch und Merker (z. B. nach Tests).
        alles=True löscht zusätzlich Medikamente und Plan."""
        async with self.sperre:
            jetzt = self.jetzt()
            offen = self.db.alle("SELECT * FROM einnahmen WHERE status = 'offen' "
                                 "AND geplant <= ?", self.text(jetzt))
            gruppen = {}
            for z in offen:
                gruppen.setdefault(z["geplant"], []).append(z)
            for g, zeilen in gruppen.items():
                await self._mitteilungen_loeschen(g, zeilen)

            zurueck = 0
            if vorrat_zurueck and not alles:
                for z in self.db.alle("SELECT medikament_id, SUM(menge) AS summe FROM einnahmen "
                                      "WHERE status = 'genommen' GROUP BY medikament_id"):
                    self.db.vorrat_aendern(z["medikament_id"], float(z["summe"]))
                    zurueck += 1

            anzahl = {
                "einnahmen": self.db.ausfuehren("DELETE FROM einnahmen"),
                "tagebuch": self.db.ausfuehren("DELETE FROM tagebuch"),
            }
            self.db.ausfuehren("DELETE FROM termine")
            self.db.ausfuehren("DELETE FROM gesendet")
            if alles:
                anzahl["plan"] = self.db.ausfuehren("DELETE FROM plan")
                anzahl["medikamente"] = self.db.ausfuehren("DELETE FROM medikamente")
            else:
                # Sonst würden die heutigen, schon vergangenen Zeiten sofort neu erinnert
                self.db.ausfuehren("UPDATE plan SET erstellt = ?", self.text(jetzt))
            self._wa_wartet.clear()
            self.ha._zustaende_cache.clear()
            _LOGGER.warning("Daten zurückgesetzt (%s): %s, Vorrat zurückgebucht für %d Medikamente",
                            "alles" if alles else "Verlauf", anzahl, zurueck)
        await self.sensoren(erzwingen=True)
        return anzahl

    # --- Ereignisse aus HA ------------------------------------------------

    async def ereignis(self, typ, daten):
        if typ == "whatsapp_message_received":
            await self.whatsapp_antwort(daten)
            return
        if typ != "mobile_app_notification_action":
            return
        aktion = str(daten.get("action") or "")
        m = AKTION.match(aktion)
        if m:
            art, geplant = m.groups()
            if art in ("OK", "OKK"):
                await self.genommen(geplant, "push" if art == "OK" else "kontakt")
            elif art == "SPAETER":
                await self.spaeter(geplant, "push")
            elif art == "SKIP":
                await self.auslassen(geplant, "push")
            return
        m = AKTION_TAGEBUCH.match(aktion)
        if m:
            await self.tagebuch(m.group(1), quelle="push")

    # --- Vorrat -----------------------------------------------------------

    def verbrauch_pro_tag(self):
        verbrauch = {}
        for p in self.db.plan():
            tage = len(set(p["wochentage"]) & set("0123456"))
            verbrauch[p["medikament_id"]] = verbrauch.get(p["medikament_id"], 0) \
                + float(p["menge"]) * tage / 7
        return verbrauch

    def vorrat_uebersicht(self):
        verbrauch = self.verbrauch_pro_tag()
        liste = []
        for m in self.db.medikamente(nur_aktive=True):
            pro_tag = verbrauch.get(m["id"], 0)
            reichweite = None
            if m["vorrat"] is not None and pro_tag > 0:
                reichweite = round(float(m["vorrat"]) / pro_tag, 1)
            liste.append({**m, "pro_tag": round(pro_tag, 2), "reichweite": reichweite,
                          "leer_am": (self.jetzt().date() + timedelta(days=int(reichweite))).isoformat()
                          if reichweite is not None else None})
        return liste

    async def _vorrat_pruefen(self, jetzt):
        grenze = int(self.o.get("vorrat_warnung_tage") or 0)
        if not grenze:
            return
        uhrzeit = self.o.get("vorrat_uhrzeit") or "09:00"
        schluessel = f"vorrat_{jetzt.date().isoformat()}"
        if jetzt.strftime("%H:%M") < uhrzeit or self.db.schon_gesendet(schluessel):
            return
        knapp = [v for v in self.vorrat_uebersicht()
                 if v["reichweite"] is not None and v["reichweite"] <= grenze]
        self.db.als_gesendet(schluessel, self.text(jetzt))
        # Nur innerhalb einer Stunde nach der Uhrzeit melden (nicht nach Neustart am Abend)
        if not knapp or jetzt.strftime("%H:%M") > _plus_stunde(uhrzeit):
            return
        zeilen = [f"{v['name']} {v['staerke']}".strip()
                  + f": noch {zahl(v['vorrat'])} {einheit_plural(v['einheit'], v['vorrat'])}"
                  f" (≈ {int(v['reichweite'])} Tage)" for v in knapp]
        await self.push(self.o.get("benachrichtigen", ""), "📦 Medikamente nachbestellen",
                        "\n".join(zeilen), "medi_vorrat", zeitkritisch=False)
        await self.ha.event_ausloesen("medikamente_vorrat_niedrig", {
            "medikamente": [{"name": v["name"], "vorrat": v["vorrat"],
                             "reichweite_tage": v["reichweite"]} for v in knapp]})

    # --- Tagebuch-Abfrage -------------------------------------------------

    async def _tagebuch_abfragen(self, jetzt):
        stunden = int(self.o.get("tagebuch_abfrage_stunden") or 0)
        if not stunden:
            return
        von = self.o.get("tagebuch_von") or "08:00"
        bis = self.o.get("tagebuch_bis") or "21:00"
        h, m = (int(x) for x in von.split(":"))
        zeit = jetzt.replace(hour=h, minute=m, second=0)
        while zeit.strftime("%H:%M") <= bis and zeit.date() == jetzt.date():
            if zeit <= jetzt < zeit + timedelta(minutes=5):
                schluessel = f"tb_{self.text(zeit)}"
                if not self.db.schon_gesendet(schluessel):
                    self.db.als_gesendet(schluessel, self.text(jetzt))
                    await self.push(self.o.get("benachrichtigen", ""), "Wie geht es dir gerade?",
                                    "Beweglichkeit fürs Tagebuch eintragen",
                                    "medi_tagebuch",
                                    [("MEDI_TB_on", "🟢 ON – gut beweglich"),
                                     ("MEDI_TB_off", "🔴 OFF – unbeweglich"),
                                     ("MEDI_TB_dyskinesie", "🟠 Überbewegungen")],
                                    zeitkritisch=False)
                break
            zeit += timedelta(hours=stunden)

    # --- Übersicht & Sensoren ---------------------------------------------

    def heute(self):
        jetzt = self.jetzt()
        tag = jetzt.date().isoformat()
        morgen = (jetzt.date() + timedelta(days=1)).isoformat()
        zeilen = self.db.einnahmen_zeitraum(tag, morgen)
        gruppen = []
        for z in zeilen:
            schluessel = z["geplant"] or z["zeitpunkt"]
            if not gruppen or gruppen[-1]["zeit"] != schluessel or z["geplant"] is None:
                gruppen.append({"zeit": schluessel, "geplant": z["geplant"], "einnahmen": []})
            gruppen[-1]["einnahmen"].append(z)
        for g in gruppen:
            stati = {e["status"] for e in g["einnahmen"]}
            g["status"] = "offen" if "offen" in stati else \
                ("genommen" if stati == {"genommen"} else sorted(stati)[0])
            g["faellig"] = g["geplant"] is not None and g["geplant"] <= self.text(jetzt)[:16] \
                and g["status"] == "offen"
            if g["geplant"]:
                _, nachher, hinweise = self._essen_hinweise(g["einnahmen"])
                vorher, _, _ = self._essen_hinweise(g["einnahmen"])
                g["essen_vorher"], g["essen_nachher"], g["hinweise"] = vorher, nachher, hinweise
        return gruppen

    def naechste(self, jetzt):
        z = self.db.eine("SELECT geplant FROM einnahmen WHERE status = 'offen' "
                         "ORDER BY geplant LIMIT 1")
        if z:
            return z["geplant"], self.db.termin_offen(z["geplant"])
        # nächster Planeintrag ab morgen (falls heute alles erledigt)
        for tage in range(1, 8):
            tag = jetzt.date() + timedelta(days=tage)
            eintraege = [p for p in self.db.plan() if str(tag.weekday()) in p["wochentage"]]
            if eintraege:
                erste = min(p["uhrzeit"] for p in eintraege)
                zeilen = [{"menge": p["menge"], "einheit": p["einheit"],
                           "name": (p["name"] + " " + p["staerke"]).strip()}
                          for p in eintraege if p["uhrzeit"] == erste]
                return f"{tag.isoformat()}T{erste}", zeilen
        return None, []

    async def sensoren(self, jetzt=None, erzwingen=False):
        jetzt = jetzt or self.jetzt()
        # Über die REST-API angelegte Entitäten überleben keinen HA-Neustart –
        # daher regelmäßig neu senden.
        if erzwingen or jetzt.replace(tzinfo=None) - self._sensor_auffrischen > timedelta(minutes=5):
            self.ha._zustaende_cache.clear()
            self._sensor_auffrischen = jetzt.replace(tzinfo=None)

        geplant, zeilen = self.naechste(jetzt)
        await self.ha.zustand_setzen("sensor.medikamente_naechste_einnahme",
                                     self.lokal(geplant).isoformat() if geplant else "unknown", {
            "friendly_name": "Nächste Medikamenteneinnahme",
            "device_class": "timestamp", "icon": "mdi:pill-multiple",
            "medikamente": self._medikamentliste(zeilen) if zeilen else []})

        jetzt_t = self.text(jetzt)
        offen = self.db.offene_bis(jetzt_t)
        await self.ha.zustand_setzen("sensor.medikamente_offen", len(offen), {
            "friendly_name": "Offene Medikamenteneinnahmen", "icon": "mdi:pill-off",
            "seit": self.lokal(offen[0]["geplant"]).isoformat() if offen else None,
            "stufe": STUFEN.get(max((z["stufe"] for z in offen), default=0), "–"),
            "medikamente": self._medikamentliste(offen)})

        tag = jetzt.date().isoformat()
        heute = [z for z in self.db.einnahmen_zeitraum(tag, tag + "T99") if z["geplant"]]
        genommen = sum(1 for z in heute if z["status"] == "genommen")
        await self.ha.zustand_setzen("sensor.medikamente_heute", genommen, {
            "friendly_name": "Medikamente heute genommen", "icon": "mdi:check-all",
            "geplant": len(heute), "unit_of_measurement": f"/ {len(heute)}",
            "ausgelassen": sum(1 for z in heute if z["status"] == "ausgelassen"),
            "verpasst": sum(1 for z in heute if z["status"] == "verpasst")})

        for v in self.vorrat_uebersicht():
            if v["vorrat"] is None:
                continue
            await self.ha.zustand_setzen(
                f"sensor.medikament_{slug(v['name'] + ' ' + v['staerke'])}_vorrat",
                f"{round(float(v['vorrat']), 2):g}", {
                    "friendly_name": f"Vorrat {v['name']} {v['staerke']}".strip(),
                    "icon": "mdi:pill", "unit_of_measurement": v["einheit"],
                    "state_class": "measurement",
                    "reichweite_tage": v["reichweite"], "leer_am": v["leer_am"]})

        letzter = self.db.letzter_tagebucheintrag()
        if letzter and letzter["zustand"] != "notiz":
            await self.ha.zustand_setzen("sensor.medikamente_beweglichkeit", letzter["zustand"], {
                "friendly_name": "Beweglichkeit (Tagebuch)", "icon": "mdi:walk",
                "bezeichnung": ZUSTAENDE.get(letzter["zustand"]),
                "eingetragen": self.lokal(letzter["zeit"]).isoformat()})


def _wa_gueltig(nummer):
    t = str(nummer).strip()
    return (t.startswith("+") or t.startswith("00")) and 8 <= len(wa_nummer(t)) <= 15


def _notify_name(dienst):
    """mobile_app_peters_iphone_17 → „Peters Iphone 17 (Companion-App)“"""
    if dienst.startswith("mobile_app_"):
        return dienst[len("mobile_app_"):].replace("_", " ").title() + " (Companion-App)"
    return dienst.replace("_", " ").title()


def _plus_stunde(uhrzeit):
    h, m = (int(x) for x in uhrzeit.split(":"))
    return f"{min(h + 1, 23):02d}:{m:02d}"
