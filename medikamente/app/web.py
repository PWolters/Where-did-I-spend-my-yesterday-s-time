"""
Weboberfläche (über HA-Ingress in der Seitenleiste und in der Companion-App).

Jede Anfrage gehört zu dem Home-Assistant-Benutzer, den Ingress in den
Kopfzeilen X-Remote-User-* mitschickt. Jeder Benutzer sieht und ändert nur
die Daten seines eigenen Profils.
"""

import asyncio
import glob
import ipaddress
import logging
import os
import re
import shutil
import tempfile
import uuid
from datetime import date, timedelta

from aiohttp import web

import bericht
from db import ZUSTAENDE
from dienst import PERSON_STANDARD

_LOGGER = logging.getLogger("medikamente.web")

STATIC = os.path.join(os.path.dirname(__file__), "static")

# Ingress-Anfragen kommen ausschließlich vom Supervisor
ERLAUBT = [ipaddress.ip_network(n) for n in
           os.environ.get("ERLAUBTE_NETZE", "172.30.32.2/32,127.0.0.1/32").split(",")]

UHRZEIT = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
GEPLANT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")


class KeinProfil(Exception):
    """Der angemeldete HA-Benutzer hat noch kein Profil."""


@web.middleware
async def nur_ingress(request, handler):
    try:
        ip = ipaddress.ip_address(request.remote)
    except ValueError:
        raise web.HTTPForbidden()
    if not any(ip in netz for netz in ERLAUBT):
        _LOGGER.warning("Zugriff von %s abgelehnt", request.remote)
        raise web.HTTPForbidden()
    return await handler(request)


@web.middleware
async def fehler_als_json(request, handler):
    try:
        return await handler(request)
    except web.HTTPException:
        raise
    except KeinProfil:
        return web.json_response({"ok": False, "kein_profil": True,
                                  "meldung": "Für diesen Benutzer gibt es noch kein Profil"},
                                 status=409)
    except PermissionError as e:
        return web.json_response({"ok": False, "meldung": str(e)}, status=403)
    except ValueError as e:
        return web.json_response({"ok": False, "meldung": str(e)}, status=400)
    except Exception as e:
        _LOGGER.exception("Fehler bei %s", request.path)
        return web.json_response({"ok": False, "meldung": str(e)}, status=500)


def benutzer(request):
    """(ID, Anzeigename) des angemeldeten HA-Benutzers aus den Ingress-Kopfzeilen."""
    uid = (request.headers.get("X-Remote-User-Id") or "").strip()
    name = (request.headers.get("X-Remote-User-Display-Name")
            or request.headers.get("X-Remote-User-Name") or "").strip()
    return uid, name


def _zahl(wert, name, minimum=0, maximum=100000, leer_erlaubt=False):
    if wert in (None, ""):
        if leer_erlaubt:
            return None
        raise ValueError(f"{name} fehlt")
    try:
        z = float(str(wert).replace(",", "."))
    except ValueError:
        raise ValueError(f"{name}: keine Zahl")
    if not minimum <= z <= maximum:
        raise ValueError(f"{name}: zwischen {minimum:g} und {maximum:g}")
    return z


def _geplant(wert, pflicht=False):
    if not wert:
        if pflicht:
            raise ValueError("Zeitpunkt fehlt")
        return None
    if not GEPLANT.match(wert):
        raise ValueError("Ungültiger Zeitpunkt")
    return wert


def _medikament_daten(daten):
    name = str(daten.get("name") or "").strip()
    if not name:
        raise ValueError("Name fehlt")
    return {
        "name": name[:80],
        "staerke": str(daten.get("staerke") or "").strip()[:40],
        "einheit": str(daten.get("einheit") or "Tablette").strip()[:20] or "Tablette",
        "vorrat": _zahl(daten.get("vorrat"), "Vorrat", 0, 100000, leer_erlaubt=True),
        "packung": _zahl(daten.get("packung"), "Packungsgröße", 0, 100000, leer_erlaubt=True),
        "essen_vorher_min": int(_zahl(daten.get("essen_vorher_min") or 0, "Essen vorher", 0, 240)),
        "essen_nachher_min": int(_zahl(daten.get("essen_nachher_min") or 0, "Essen danach", 0, 240)),
        "hinweis": str(daten.get("hinweis") or "").strip()[:200],
    }


def _plan_daten(d, pers, daten):
    mid = int(daten.get("medikament_id") or 0)
    if not d.db.medikament(mid, pers):
        raise ValueError("Bitte ein Medikament wählen")
    uhrzeit = str(daten.get("uhrzeit") or "")
    if not UHRZEIT.match(uhrzeit):
        raise ValueError("Uhrzeit bitte als HH:MM")
    tage = "".join(sorted(set(str(daten.get("wochentage") or "0123456")) & set("0123456")))
    if not tage:
        raise ValueError("Mindestens einen Wochentag wählen")
    return {"medikament_id": mid, "uhrzeit": uhrzeit,
            "menge": _zahl(daten.get("menge"), "Menge", 0.25, 50), "wochentage": tage}


def _tag(wert, name):
    try:
        return date.fromisoformat(wert)
    except (TypeError, ValueError):
        raise ValueError(f"{name}: ungültiges Datum")


def app_erstellen(d):
    routes = web.RouteTableDef()

    def person(request):
        """ID des Profils, das dem angemeldeten HA-Benutzer gehört."""
        uid, _ = benutzer(request)
        if uid:
            p = d.db.person_fuer_benutzer(uid)
            if not p:
                raise KeinProfil()
            return p["id"]
        # Ohne Benutzerkennung (sehr alte HA-Version): nur eindeutig, wenn es genau ein Profil gibt
        personen = d.db.personen()
        if len(personen) == 1:
            return personen[0]["id"]
        if not personen:
            raise KeinProfil()
        raise PermissionError("Home Assistant meldet keinen Benutzer – bitte HA aktualisieren")

    @routes.get("/")
    async def index(request):
        return web.FileResponse(os.path.join(STATIC, "index.html"),
                                headers={"Cache-Control": "no-cache"})

    # --- Profil -----------------------------------------------------------

    @routes.get("/api/ich")
    async def ich(request):
        uid, name = benutzer(request)
        try:
            pers = person(request)
            p = d.db.person(pers)
            return web.json_response({"ok": True, "benutzer": name,
                                      "person": {"id": p["id"], "name": p["name"]}})
        except KeinProfil:
            frei = [{"id": p["id"], "name": p["name"]} for p in d.db.personen()
                    if not p["ha_user_id"]]
            return web.json_response({"ok": True, "benutzer": name, "person": None,
                                      "frei": frei, "kennung": bool(uid)})

    @routes.post("/api/profil")
    async def profil(request):
        uid, uname = benutzer(request)
        if not uid:
            raise PermissionError("Home Assistant meldet keinen Benutzer")
        if d.db.person_fuer_benutzer(uid):
            raise ValueError("Für diesen Benutzer gibt es bereits ein Profil")
        daten = await request.json()
        if daten.get("uebernehmen"):
            p = d.db.person(int(daten["uebernehmen"]))
            if not p or p["ha_user_id"]:
                raise ValueError("Dieses Profil ist nicht mehr frei")
            d.db.person_benutzer_setzen(p["id"], uid, uname)
            if p["name"] == "Ich" and uname:          # Platzhalter aus der Übernahme alter Daten
                d.db.person_speichern(p["id"], name=uname)
            _LOGGER.info("Profil „%s“ von Benutzer %s übernommen", p["name"], uname)
            return web.json_response({"ok": True, "id": p["id"]})
        name = str(daten.get("name") or uname or "").strip()[:40]
        if not name:
            raise ValueError("Bitte einen Namen eingeben")
        if any(p["name"].lower() == name.lower() for p in d.db.personen()):
            raise ValueError("Diesen Namen gibt es schon – bitte einen anderen wählen")
        pers = d.db.person_anlegen(name, dict(PERSON_STANDARD), uid, uname)
        _LOGGER.info("Neues Profil „%s“ für Benutzer %s", name, uname)
        await d.sensoren(erzwingen=True)
        return web.json_response({"ok": True, "id": pers})

    # --- Heute ------------------------------------------------------------

    @routes.get("/api/heute")
    async def heute(request):
        pers = person(request)
        p = d.konfig(pers)
        jetzt = d.jetzt()
        tag = jetzt.date().isoformat()
        geplant, zeilen = d.naechste(pers, jetzt)
        return web.json_response({
            "jetzt": d.text(jetzt),
            "gruppen": d.heute(pers),
            "naechste": {"geplant": geplant,
                         "medikamente": d._medikamentliste(zeilen) if zeilen else []},
            "tagebuch": d.db.tagebuch(pers, tag, tag + "T99"),
            "zustaende": ZUSTAENDE,
            "medikamente": [{"id": m["id"], "name": m["name"], "staerke": m["staerke"],
                             "einheit": m["einheit"]}
                            for m in d.db.medikamente(pers, nur_aktive=True)],
            "schlummern": p["schlummern_minuten"],
            "name": p["name"],
            "eingerichtet": bool(p["benachrichtigen"]),
        })

    @routes.post("/api/genommen")
    async def genommen(request):
        daten = await request.json()
        n = await d.genommen(person(request), _geplant(daten.get("geplant")), "web")
        return web.json_response({"ok": True, "anzahl": n})

    @routes.post("/api/spaeter")
    async def spaeter(request):
        daten = await request.json()
        n = await d.spaeter(person(request), _geplant(daten.get("geplant")), "web")
        return web.json_response({"ok": True, "anzahl": n})

    @routes.post("/api/auslassen")
    async def auslassen(request):
        daten = await request.json()
        n = await d.auslassen(person(request), _geplant(daten.get("geplant"), pflicht=True), "web")
        return web.json_response({"ok": True, "anzahl": n})

    @routes.post("/api/einnahme/{eid}")
    async def einnahme(request):
        daten = await request.json()
        status = daten.get("status")
        if status not in ("genommen", "ausgelassen", "offen"):
            raise ValueError("Ungültiger Status")
        await d.einzeln(person(request), int(request.match_info["eid"]), status)
        return web.json_response({"ok": True})

    @routes.post("/api/zusaetzlich")
    async def zusaetzlich(request):
        daten = await request.json()
        await d.zusaetzlich(person(request), int(daten.get("medikament_id") or 0),
                            _zahl(daten.get("menge"), "Menge", 0.25, 50),
                            str(daten.get("notiz") or "").strip()[:200])
        return web.json_response({"ok": True})

    # --- Tagebuch ---------------------------------------------------------

    @routes.post("/api/tagebuch")
    async def tagebuch_eintragen(request):
        daten = await request.json()
        await d.tagebuch(person(request), str(daten.get("zustand") or ""),
                         str(daten.get("notiz") or "").strip()[:500])
        return web.json_response({"ok": True})

    @routes.get("/api/tagebuch")
    async def tagebuch_liste(request):
        pers = person(request)
        bis = _tag(request.query.get("bis") or d.jetzt().date().isoformat(), "Bis")
        von = _tag(request.query.get("von") or (bis - timedelta(days=6)).isoformat(), "Von")
        return web.json_response({"eintraege": d.db.tagebuch(
            pers, von.isoformat(), (bis + timedelta(days=1)).isoformat()), "zustaende": ZUSTAENDE})

    @routes.delete("/api/tagebuch/{tid}")
    async def tagebuch_loeschen(request):
        d.db.tagebuch_loeschen(person(request), int(request.match_info["tid"]))
        return web.json_response({"ok": True})

    # --- Medikamente ------------------------------------------------------

    @routes.get("/api/medikamente")
    async def medikamente(request):
        pers = person(request)
        aktive = {v["id"]: v for v in d.vorrat_uebersicht(pers)}
        liste = [aktive.get(m["id"], {**m, "pro_tag": 0, "reichweite": None, "leer_am": None})
                 for m in d.db.medikamente(pers)]
        return web.json_response({"medikamente": liste,
                                  "warnung_tage": d.konfig(pers)["vorrat_warnung_tage"]})

    @routes.post("/api/medikamente")
    async def medikament_neu(request):
        mid = d.db.medikament_speichern(person(request), _medikament_daten(await request.json()))
        await d.sensoren(erzwingen=True)
        return web.json_response({"ok": True, "id": mid})

    @routes.put("/api/medikamente/{mid}")
    async def medikament_aendern(request):
        pers = person(request)
        mid = int(request.match_info["mid"])
        if not d.db.medikament(mid, pers):
            raise web.HTTPNotFound()
        daten = await request.json()
        felder = _medikament_daten(daten)
        if "aktiv" in daten:
            felder["aktiv"] = 1 if daten["aktiv"] else 0
        d.db.medikament_speichern(pers, felder, mid)
        await d.sensoren(erzwingen=True)
        return web.json_response({"ok": True})

    @routes.delete("/api/medikamente/{mid}")
    async def medikament_loeschen(request):
        ergebnis = d.db.medikament_loeschen(person(request), int(request.match_info["mid"]))
        return web.json_response({"ok": True, "ergebnis": ergebnis})

    @routes.post("/api/medikamente/{mid}/vorrat")
    async def vorrat(request):
        pers = person(request)
        mid = int(request.match_info["mid"])
        m = d.db.medikament(mid, pers)
        if not m:
            raise web.HTTPNotFound()
        daten = await request.json()
        if daten.get("packung"):
            if not m["packung"]:
                raise ValueError("Keine Packungsgröße hinterlegt")
            neu = float(m["vorrat"] or 0) + float(m["packung"]) * int(daten.get("anzahl") or 1)
        else:
            neu = _zahl(daten.get("vorrat"), "Vorrat", 0, 100000)
        d.db.ausfuehren("UPDATE medikamente SET vorrat = ? WHERE id = ?", neu, mid)
        await d.sensoren(erzwingen=True)
        return web.json_response({"ok": True, "vorrat": neu})

    # --- Plan -------------------------------------------------------------

    @routes.get("/api/plan")
    async def plan(request):
        return web.json_response({"plan": d.db.plan(person(request))})

    @routes.post("/api/plan")
    async def plan_neu(request):
        pers = person(request)
        daten = _plan_daten(d, pers, await request.json())
        async with d.sperre:
            plan_id = d.db.plan_speichern(daten, jetzt=d.text(d.jetzt()))
            d.einnahmen_erzeugen(d.jetzt())
        await d.sensoren(erzwingen=True)
        return web.json_response({"ok": True, "id": plan_id})

    @routes.put("/api/plan/{plan_id}")
    async def plan_aendern(request):
        pers = person(request)
        plan_id = int(request.match_info["plan_id"])
        if not d.db.plan_eintrag(plan_id, pers):
            raise web.HTTPNotFound()
        daten = _plan_daten(d, pers, await request.json())
        async with d.sperre:
            d.db.plan_speichern(daten, plan_id, jetzt=d.text(d.jetzt()))
            d.einnahmen_erzeugen(d.jetzt())
        await d.sensoren(erzwingen=True)
        return web.json_response({"ok": True})

    @routes.delete("/api/plan/{plan_id}")
    async def plan_loeschen(request):
        pers = person(request)
        plan_id = int(request.match_info["plan_id"])
        if not d.db.plan_eintrag(plan_id, pers):
            raise web.HTTPNotFound()
        async with d.sperre:
            d.db.plan_loeschen(plan_id, d.text(d.jetzt()))
        await d.sensoren(erzwingen=True)
        return web.json_response({"ok": True})

    # --- Einstellungen ----------------------------------------------------

    @routes.get("/api/einstellungen")
    async def einstellungen(request):
        pers = person(request)
        try:
            listen = await d.auswahllisten()
            fehler = None
        except Exception as e:
            _LOGGER.warning("Auswahllisten nicht ladbar: %s", e)
            listen, fehler = {"notify": [], "lautsprecher": [], "personen": [], "tts": [],
                              "skripte": [], "whatsapp": False, "whatsapp_konten": []}, str(e)
        return web.json_response({"ok": True, "werte": d.einstellungen(pers), "listen": listen,
                                  "fehler": fehler})

    @routes.post("/api/einstellungen")
    async def einstellungen_speichern(request):
        werte = d.einstellungen_speichern(person(request), await request.json())
        await d.sensoren(erzwingen=True)
        return web.json_response({"ok": True, "werte": werte})

    @routes.post("/api/zuruecksetzen")
    async def zuruecksetzen(request):
        pers = person(request)
        daten = await request.json()
        if daten.get("bestaetigung") != "LÖSCHEN":
            raise ValueError("Bitte zur Bestätigung LÖSCHEN eingeben")
        anzahl = await d.zuruecksetzen(pers, bool(daten.get("alles")),
                                       bool(daten.get("vorrat_zurueck", True)))
        return web.json_response({"ok": True, "anzahl": anzahl})

    # --- Bericht ----------------------------------------------------------

    def _bericht(pers, von, bis):
        bericht.zeitraum_pruefen(von, bis)
        return bericht.erstellen(d.db, pers, von, bis, d.konfig(pers)["name"],
                                 int(d.o.get("puenktlich_minuten") or 15),
                                 d.jetzt().replace(tzinfo=None))

    @routes.get("/bericht.pdf")
    async def bericht_pdf(request):
        pers = person(request)
        von = _tag(request.query.get("von"), "Von")
        bis = _tag(request.query.get("bis"), "Bis")
        return web.Response(body=_bericht(pers, von, bis), headers={
            "Content-Type": "application/pdf",
            "Content-Disposition": f'inline; filename="{bericht.dateiname(von, bis)}"',
        })

    # Seitenvorschau als Bilder: Ein eingebettetes PDF zeigt die Companion-App
    # auf dem iPhone oft nur unvollständig an. Je Person ein eigener Ordner.
    vorschau_ordner = os.path.join(tempfile.gettempdir(), "medikamente_vorschau")

    @routes.post("/api/vorschau")
    async def vorschau(request):
        pers = person(request)
        daten = await request.json()
        von, bis = _tag(daten.get("von"), "Von"), _tag(daten.get("bis"), "Bis")
        pdf = _bericht(pers, von, bis)
        basis = os.path.join(vorschau_ordner, f"p{pers}")
        shutil.rmtree(basis, ignore_errors=True)   # nur die letzte Vorschau behalten
        kennung = uuid.uuid4().hex[:12]
        ordner = os.path.join(basis, kennung)
        os.makedirs(ordner)
        with open(os.path.join(ordner, "bericht.pdf"), "wb") as f:
            f.write(pdf)
        proc = await asyncio.create_subprocess_exec(
            "pdftoppm", "-r", "130", "-png", os.path.join(ordner, "bericht.pdf"),
            os.path.join(ordner, "seite"),
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
        _, fehler = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(f"Vorschau fehlgeschlagen: {fehler.decode(errors='replace')[:200]}")
        seiten = sorted(glob.glob(os.path.join(ordner, "seite-*.png")))
        return web.json_response({"ok": True, "id": kennung,
                                  "seiten": [os.path.basename(s) for s in seiten]})

    @routes.get("/vorschau/{kennung}/{datei}")
    async def vorschau_bild(request):
        pers = person(request)
        kennung, datei = request.match_info["kennung"], request.match_info["datei"]
        if not re.fullmatch(r"[0-9a-f]{12}", kennung) or \
                not re.fullmatch(r"seite-\d+\.png", datei):
            raise web.HTTPNotFound()
        pfad = os.path.join(vorschau_ordner, f"p{pers}", kennung, datei)
        if not os.path.exists(pfad):
            raise web.HTTPNotFound()
        return web.FileResponse(pfad)

    # --- Test der Erinnerungsstufen ---------------------------------------

    @routes.post("/api/test")
    async def test(request):
        p = d.konfig(person(request))
        stufe = (await request.json()).get("stufe")
        if stufe == "whatsapp":
            ziele = ([p["whatsapp_ich"]] if p["whatsapp_ich"] else []) + \
                    [k["nummer"] for k in p["whatsapp_kontakte"]]
            if not ziele:
                raise ValueError("Keine WhatsApp-Nummer eingetragen")
            for z in ziele:
                if not await d.whatsapp(p, z, "🧪 Test vom Add-on Medikamente – WhatsApp kommt an."):
                    raise ValueError(f"Senden an {z} fehlgeschlagen – siehe Protokoll")
            return web.json_response({"ok": True, "meldung": f"Gesendet an {', '.join(ziele)}"})
        nr = int(stufe or 1)
        if nr not in (1, 2, 3, 4, 5):
            raise ValueError("Unbekannte Stufe")
        jetzt = d.jetzt()
        geplant = d.text(jetzt)[:16]
        zeilen = [{"menge": 1, "einheit": "Tablette", "name": "Testmedikament",
                   "medikament_id": 0, "stufe": 0}]
        await d._stufe_ausfuehren(p, nr, geplant, zeilen)
        return web.json_response({"ok": True, "meldung": "Test gesendet – Aktionen in der "
                                  "Mitteilung haben hier keine Wirkung."})

    app = web.Application(middlewares=[nur_ingress, fehler_als_json])
    app.add_routes(routes)
    app.router.add_static("/static", STATIC)
    return app
