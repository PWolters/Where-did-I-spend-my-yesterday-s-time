"""
Datenhaltung in SQLite (/data/medikamente.db).

Zeiten werden als lokale Ortszeit im Format "YYYY-MM-DDTHH:MM[:SS]" gespeichert.
"""

import os
import sqlite3
import threading

DB_DATEI = os.environ.get("DB_DATEI", "/data/medikamente.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS medikamente (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    staerke TEXT NOT NULL DEFAULT '',
    einheit TEXT NOT NULL DEFAULT 'Tablette',
    vorrat REAL,                       -- NULL = Vorrat wird nicht gezählt
    packung REAL,                      -- Stück pro Packung
    essen_vorher_min INTEGER NOT NULL DEFAULT 0,
    essen_nachher_min INTEGER NOT NULL DEFAULT 0,
    hinweis TEXT NOT NULL DEFAULT '',
    aktiv INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS plan (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    medikament_id INTEGER NOT NULL REFERENCES medikamente(id),
    uhrzeit TEXT NOT NULL,             -- HH:MM
    menge REAL NOT NULL DEFAULT 1,
    wochentage TEXT NOT NULL DEFAULT '0123456',   -- 0 = Montag
    erstellt TEXT NOT NULL,            -- erst Einnahmen nach diesem Zeitpunkt anlegen
    aktiv INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS einnahmen (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    geplant TEXT,                      -- NULL bei zusätzlicher Einnahme
    plan_id INTEGER,
    medikament_id INTEGER NOT NULL,
    name TEXT NOT NULL,                -- Name + Stärke zum Zeitpunkt der Einnahme
    menge REAL NOT NULL,
    einheit TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'offen',   -- offen | genommen | ausgelassen | verpasst
    zeitpunkt TEXT,                    -- wann genommen / ausgelassen
    quelle TEXT,                       -- push | web | anruf | kontakt | automation
    stufe INTEGER NOT NULL DEFAULT 0,  -- höchste bereits ausgelöste Eskalationsstufe
    letzte_meldung TEXT,               -- Zeitpunkt der letzten Erinnerung
    start TEXT,                        -- Bezugszeit für die Eskalation (nach „Später“)
    UNIQUE (geplant, plan_id)
);

CREATE INDEX IF NOT EXISTS einnahmen_geplant ON einnahmen (geplant);
CREATE INDEX IF NOT EXISTS einnahmen_status ON einnahmen (status);

CREATE TABLE IF NOT EXISTS tagebuch (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    zeit TEXT NOT NULL,
    zustand TEXT NOT NULL,             -- on | off | dyskinesie | schlaf
    notiz TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS tagebuch_zeit ON tagebuch (zeit);

CREATE TABLE IF NOT EXISTS termine (    -- einmalige spätere Mitteilungen
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    zeit TEXT NOT NULL,
    art TEXT NOT NULL,
    titel TEXT NOT NULL,
    text TEXT NOT NULL,
    erledigt INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS gesendet (   -- verhindert doppelte Mitteilungen
    schluessel TEXT PRIMARY KEY,
    zeit TEXT NOT NULL
);
"""

ZUSTAENDE = {
    "on": "ON – gut beweglich",
    "off": "OFF – unbeweglich",
    "dyskinesie": "ON mit Überbewegungen",
    "schlaf": "Schlaf",
}


class Datenbank:

    def __init__(self, pfad=DB_DATEI):
        os.makedirs(os.path.dirname(pfad) or ".", exist_ok=True)
        self._con = sqlite3.connect(pfad, check_same_thread=False, isolation_level=None)
        self._con.row_factory = sqlite3.Row
        self._con.execute("PRAGMA journal_mode=WAL")
        self._con.execute("PRAGMA foreign_keys=ON")
        self._sperre = threading.RLock()
        with self._sperre:
            self._con.executescript(SCHEMA)

    def alle(self, sql, *werte):
        with self._sperre:
            return [dict(z) for z in self._con.execute(sql, werte).fetchall()]

    def eine(self, sql, *werte):
        with self._sperre:
            z = self._con.execute(sql, werte).fetchone()
            return dict(z) if z else None

    def ausfuehren(self, sql, *werte):
        with self._sperre:
            cur = self._con.execute(sql, werte)
            # INSERT → neue ID, sonst Anzahl betroffener Zeilen (lastrowid wäre
            # bei UPDATE/DELETE die ID des letzten INSERT der Verbindung)
            return cur.lastrowid if sql.lstrip().upper().startswith("INSERT") else cur.rowcount

    # --- Medikamente ------------------------------------------------------

    def medikamente(self, nur_aktive=False):
        sql = "SELECT * FROM medikamente"
        if nur_aktive:
            sql += " WHERE aktiv = 1"
        return self.alle(sql + " ORDER BY name COLLATE NOCASE")

    def medikament(self, mid):
        return self.eine("SELECT * FROM medikamente WHERE id = ?", mid)

    FELDER_MEDIKAMENT = ("name", "staerke", "einheit", "vorrat", "packung",
                         "essen_vorher_min", "essen_nachher_min", "hinweis", "aktiv")

    def medikament_speichern(self, daten, mid=None):
        felder = {k: daten[k] for k in self.FELDER_MEDIKAMENT if k in daten}
        if mid:
            if felder:
                zuweisung = ", ".join(f"{k} = ?" for k in felder)
                self.ausfuehren(f"UPDATE medikamente SET {zuweisung} WHERE id = ?",
                                *felder.values(), mid)
            return mid
        spalten = ", ".join(felder)
        platzhalter = ", ".join("?" for _ in felder)
        return self.ausfuehren(f"INSERT INTO medikamente ({spalten}) VALUES ({platzhalter})",
                               *felder.values())

    def medikament_loeschen(self, mid):
        """Löscht ein Medikament samt Plan. Gibt es bereits Einnahmen, wird es nur
        deaktiviert, damit Berichte vollständig bleiben."""
        with self._sperre:
            self.ausfuehren("DELETE FROM einnahmen WHERE medikament_id = ? AND status = 'offen'", mid)
            self.ausfuehren("DELETE FROM plan WHERE medikament_id = ?", mid)
            if self.eine("SELECT 1 AS x FROM einnahmen WHERE medikament_id = ? LIMIT 1", mid):
                self.ausfuehren("UPDATE medikamente SET aktiv = 0 WHERE id = ?", mid)
                return "deaktiviert"
            self.ausfuehren("DELETE FROM medikamente WHERE id = ?", mid)
            return "geloescht"

    def vorrat_aendern(self, mid, differenz):
        self.ausfuehren("UPDATE medikamente SET vorrat = MAX(0, vorrat + ?) "
                        "WHERE id = ? AND vorrat IS NOT NULL", differenz, mid)

    # --- Plan -------------------------------------------------------------

    def plan(self, nur_aktive=True):
        sql = ("SELECT p.*, m.name, m.staerke, m.einheit, m.aktiv AS medikament_aktiv "
               "FROM plan p JOIN medikamente m ON m.id = p.medikament_id")
        if nur_aktive:
            sql += " WHERE p.aktiv = 1 AND m.aktiv = 1"
        return self.alle(sql + " ORDER BY p.uhrzeit, m.name COLLATE NOCASE")

    def plan_speichern(self, daten, pid=None, jetzt=None):
        if pid:
            self.ausfuehren("UPDATE plan SET medikament_id = ?, uhrzeit = ?, menge = ?, "
                            "wochentage = ? WHERE id = ?",
                            daten["medikament_id"], daten["uhrzeit"], daten["menge"],
                            daten["wochentage"], pid)
            # noch offene, künftige Einnahmen dieses Eintrags neu anlegen lassen
            self.ausfuehren("DELETE FROM einnahmen WHERE plan_id = ? AND status = 'offen' "
                            "AND stufe = 0 AND geplant > ?", pid, jetzt)
            self.ausfuehren("UPDATE plan SET erstellt = ? WHERE id = ?", jetzt, pid)
            return pid
        return self.ausfuehren("INSERT INTO plan (medikament_id, uhrzeit, menge, wochentage, "
                               "erstellt) VALUES (?, ?, ?, ?, ?)",
                               daten["medikament_id"], daten["uhrzeit"], daten["menge"],
                               daten["wochentage"], jetzt)

    def plan_loeschen(self, pid, jetzt):
        self.ausfuehren("DELETE FROM einnahmen WHERE plan_id = ? AND status = 'offen' "
                        "AND geplant > ?", pid, jetzt)
        self.ausfuehren("DELETE FROM plan WHERE id = ?", pid)

    # --- Einnahmen --------------------------------------------------------

    def einnahme_anlegen(self, geplant, eintrag):
        self.ausfuehren(
            "INSERT OR IGNORE INTO einnahmen (geplant, plan_id, medikament_id, name, menge, "
            "einheit, start) VALUES (?, ?, ?, ?, ?, ?, ?)",
            geplant, eintrag["id"], eintrag["medikament_id"],
            (eintrag["name"] + " " + eintrag["staerke"]).strip(),
            eintrag["menge"], eintrag["einheit"], geplant)

    def einnahmen_zeitraum(self, von, bis):
        """Geplante Einnahmen und zusätzliche Einnahmen zwischen von und bis (Text)."""
        return self.alle(
            "SELECT * FROM einnahmen WHERE (geplant >= ? AND geplant < ?) "
            "OR (geplant IS NULL AND zeitpunkt >= ? AND zeitpunkt < ?) "
            "ORDER BY COALESCE(geplant, zeitpunkt), name", von, bis, von, bis)

    def offene_bis(self, zeit):
        return self.alle("SELECT * FROM einnahmen WHERE status = 'offen' AND geplant <= ? "
                         "ORDER BY geplant", zeit)

    def termin_offen(self, geplant):
        return self.alle("SELECT * FROM einnahmen WHERE status = 'offen' AND geplant = ?", geplant)

    # --- Tagebuch ---------------------------------------------------------

    def tagebuch(self, von, bis):
        return self.alle("SELECT * FROM tagebuch WHERE zeit >= ? AND zeit < ? ORDER BY zeit",
                         von, bis)

    def tagebuch_eintragen(self, zeit, zustand, notiz=""):
        return self.ausfuehren("INSERT INTO tagebuch (zeit, zustand, notiz) VALUES (?, ?, ?)",
                               zeit, zustand, notiz or "")

    def letzter_tagebucheintrag(self):
        return self.eine("SELECT * FROM tagebuch ORDER BY zeit DESC LIMIT 1")

    # --- Termine & Merker -------------------------------------------------

    def termin_anlegen(self, zeit, art, titel, text):
        return self.ausfuehren("INSERT INTO termine (zeit, art, titel, text) VALUES (?, ?, ?, ?)",
                               zeit, art, titel, text)

    def faellige_termine(self, jetzt):
        return self.alle("SELECT * FROM termine WHERE erledigt = 0 AND zeit <= ? ORDER BY zeit",
                         jetzt)

    def termin_erledigt(self, tid):
        self.ausfuehren("UPDATE termine SET erledigt = 1 WHERE id = ?", tid)

    def schon_gesendet(self, schluessel):
        return self.eine("SELECT 1 AS x FROM gesendet WHERE schluessel = ?", schluessel) is not None

    def als_gesendet(self, schluessel, zeit):
        self.ausfuehren("INSERT OR REPLACE INTO gesendet (schluessel, zeit) VALUES (?, ?)",
                        schluessel, zeit)

    def aufraeumen(self, grenze):
        self.ausfuehren("DELETE FROM gesendet WHERE zeit < ?", grenze)
        self.ausfuehren("DELETE FROM termine WHERE erledigt = 1 AND zeit < ?", grenze)
