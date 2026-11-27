"""
Weboberfläche (über HA-Ingress in der Seitenleiste).
"""

import ipaddress
import logging
import os
from datetime import date

from aiohttp import web

import dienst as dienst_modul

_LOGGER = logging.getLogger("statusbericht.web")

STATIC = os.path.join(os.path.dirname(__file__), "static")

# Ingress-Anfragen kommen ausschließlich vom Supervisor
ERLAUBT = [ipaddress.ip_network(n) for n in
           os.environ.get("ERLAUBTE_NETZE", "172.30.32.2/32,127.0.0.1/32").split(",")]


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


def _tag_aus(wert):
    try:
        return date.fromisoformat(wert)
    except (TypeError, ValueError):
        raise web.HTTPBadRequest(text="Ungültiges Datum")


def app_erstellen(d):
    routes = web.RouteTableDef()

    @routes.get("/")
    async def index(request):
        return web.FileResponse(os.path.join(STATIC, "index.html"))

    @routes.get("/api/status")
    async def status(request):
        o = d.optionen
        return web.json_response({
            "berichte": d.berichte(),
            "letzter_lauf": d.letzter_lauf,
            "gestern": d.gestern().isoformat(),
            "max_tage": dienst_modul.MAX_TAGE,
            "uhrzeit": o.get("uhrzeit"),
            "mindestdauer": o.get("mindestdauer_minuten") or 0,
            "drucken": o.get("drucken"),
            "druckmodus": o.get("druckmodus"),
            "drucker": o.get("cups_drucker") if o.get("druckmodus") == "cups" else o.get("drucker_uri"),
            "mail": o.get("mail"),
            "empfaenger": o.get("mail_empfaenger") or [],
        })

    @routes.get("/pdf/{datei}")
    async def pdf(request):
        datei = request.match_info["datei"]
        if not dienst_modul.DATEINAME.match(datei):
            raise web.HTTPNotFound()
        pfad = os.path.join(dienst_modul.ORDNER, datei)
        if not os.path.exists(pfad):
            raise web.HTTPNotFound()
        return web.FileResponse(pfad, headers={
            "Content-Type": "application/pdf",
            "Content-Disposition": f'inline; filename="{datei}"',
        })

    @routes.post("/api/erstellen")
    async def erstellen(request):
        daten = await request.json()
        von = _tag_aus(daten.get("von") or daten.get("datum"))
        bis = _tag_aus(daten.get("bis")) if daten.get("bis") else von
        ergebnis = await d.erstellen(von, bis,
                                     drucken_an=bool(daten.get("drucken")),
                                     mailen_an=bool(daten.get("mailen")))
        return web.json_response(ergebnis)

    def _datei_aus(daten):
        datei = daten.get("datei")
        if not dienst_modul.DATEINAME.match(datei or ""):
            raise web.HTTPBadRequest(text="Ungültiger Berichtsname")
        return datei

    @routes.post("/api/drucken")
    async def drucken(request):
        datei = _datei_aus(await request.json())
        try:
            job = await d.drucken(datei)
            return web.json_response({"ok": True, "meldung": f"Druckauftrag {job} gesendet"})
        except Exception as e:
            return web.json_response({"ok": False, "meldung": str(e)})

    @routes.post("/api/mailen")
    async def mailen(request):
        datei = _datei_aus(await request.json())
        try:
            an = await d.mailen(datei)
            return web.json_response({"ok": True, "meldung": f"Verschickt an {an}"})
        except Exception as e:
            return web.json_response({"ok": False, "meldung": str(e)})

    @routes.get("/api/personen")
    async def personen(request):
        try:
            return web.json_response({"ok": True, "personen": await d.personen_liste(),
                                      "alle": not d.auswahl})
        except Exception as e:
            return web.json_response({"ok": False, "meldung": str(e)})

    @routes.post("/api/personen")
    async def personen_speichern(request):
        daten = await request.json()
        auswahl = daten.get("personen")
        if not isinstance(auswahl, list):
            raise web.HTTPBadRequest(text="personen muss eine Liste sein")
        d.auswahl_speichern(auswahl)
        return web.json_response({"ok": True})

    @routes.get("/api/drucker")
    async def drucker(request):
        try:
            return web.json_response({"ok": True, **(await d.drucker_pruefen())})
        except Exception as e:
            return web.json_response({"ok": False, "meldung": str(e)})

    app = web.Application(middlewares=[nur_ingress], client_max_size=1024 * 1024)
    app.add_routes(routes)
    return app
