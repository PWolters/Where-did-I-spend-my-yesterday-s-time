"""
Zugriff auf die Home-Assistant-REST-API über den Supervisor-Proxy.
"""

import logging
import os
from urllib.parse import quote

import aiohttp

_LOGGER = logging.getLogger("statusbericht.ha")

# Im Add-on stellt der Supervisor die Core-API unter dieser Adresse bereit.
# HA_URL / SUPERVISOR_TOKEN lassen sich zum Testen überschreiben.
HA_URL = os.environ.get("HA_URL", "http://supervisor/core/api")


class HomeAssistant:

    def __init__(self, session: aiohttp.ClientSession):
        self._session = session
        self._headers = {
            "Authorization": f"Bearer {os.environ.get('SUPERVISOR_TOKEN', '')}",
            "Content-Type": "application/json",
        }

    async def _get(self, pfad, params=None):
        async with self._session.get(f"{HA_URL}{pfad}", headers=self._headers,
                                     params=params,
                                     timeout=aiohttp.ClientTimeout(total=60)) as r:
            if r.status != 200:
                text = await r.text()
                raise RuntimeError(f"HA-API {pfad}: HTTP {r.status} {text[:200]}")
            return await r.json()

    async def konfiguration(self):
        return await self._get("/config")

    async def zustaende(self):
        return await self._get("/states")

    async def zustand(self, entity_id):
        return await self._get(f"/states/{entity_id}")

    async def personen(self):
        """Alle person.*-Entitäten."""
        return sorted(s["entity_id"] for s in await self.zustaende()
                      if s["entity_id"].startswith("person."))

    async def anzeigename(self, entity_id):
        try:
            z = await self.zustand(entity_id)
            return z.get("attributes", {}).get("friendly_name") or entity_id
        except Exception:
            return entity_id

    async def history(self, entity_ids, start, ende):
        """
        History für mehrere Entitäten zwischen start und ende (aware datetimes).
        Rückgabe: {entity_id: [zustand, ...]}
        Der Zustand zum Startzeitpunkt ist enthalten.
        """
        pfad = f"/history/period/{quote(start.isoformat(), safe='')}"
        params = {
            "filter_entity_id": ",".join(entity_ids),
            "end_time": ende.isoformat(),
            "no_attributes": "",
        }
        daten = await self._get(pfad, params=params)
        ergebnis = {eid: [] for eid in entity_ids}
        for liste in daten or []:
            if liste:
                eid = liste[0].get("entity_id")
                if eid in ergebnis:
                    ergebnis[eid] = liste
        return ergebnis

    async def event_ausloesen(self, event_typ, daten=None):
        try:
            async with self._session.post(f"{HA_URL}/events/{event_typ}",
                                          headers=self._headers, json=daten or {},
                                          timeout=aiohttp.ClientTimeout(total=15)) as r:
                if r.status != 200:
                    _LOGGER.warning("Event %s: HTTP %s", event_typ, r.status)
        except Exception as e:
            _LOGGER.warning("Event %s konnte nicht gesendet werden: %s", event_typ, e)
