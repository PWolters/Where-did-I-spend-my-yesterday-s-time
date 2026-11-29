"""
Parser für E-Mail-Threads (Tobit David, Outlook DE/EN/NL).

Nimmt eine oder mehrere .eml-Dateien entgegen, die jeweils eine ganze
(mit-)zitierte Konversation enthalten können, extrahiert alle einzelnen
Nachrichten daraus, dedupliziert sie über Datei-Grenzen hinweg und
liefert sie chronologisch sortiert zurück.

Erkannte Zitat-Formate:

  Pattern A (Outlook-Zitatblock, Deutsch/Englisch/Niederländisch):
      Von:      / From:    / Van:        <Absender>
      Gesendet: / Sent:    / Verzonden:  <Datum Uhrzeit>   (auch Datum:/Date:)
      An:       / To:      / Aan:        <Empfänger>
      [Cc:]                                                 (optional)
      Betreff:  / Subject: / Onderwerp:  <Betreff>

  Pattern B (von Tobit David beim Weiterleiten/Zitieren erzeugter Block):
      <Betreff> <Tag>. <Monat> <Jahr>, <HH:MM> Uhr
      Von <Absender>        (eigene Zeile oder per Tab getrennt)
      An [(n)] <Empfänger>
      [Cc <Empfänger>]      (optional)

Die oberste Nachricht jeder Datei wird immer aus den echten Mail-Headern
gelesen. Duplikate werden über Textähnlichkeit plus Zeitfenster erkannt,
nicht über den Absender, weil derselbe Absender in Zitaten mal mit
Mailadresse, mal nur mit Anzeigenamen auftaucht.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from difflib import SequenceMatcher
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

BERLIN = ZoneInfo("Europe/Berlin")

# Monatsnamen Deutsch, Englisch, Niederländisch
MONTHS = {
    # de
    "januar": 1, "jänner": 1, "februar": 2, "märz": 3, "maerz": 3, "april": 4,
    "mai": 5, "juni": 6, "juli": 7, "august": 8, "september": 9,
    "oktober": 10, "november": 11, "dezember": 12,
    # en
    "january": 1, "february": 2, "march": 3, "may": 5, "june": 6, "july": 7,
    "october": 10, "december": 12,
    # nl
    "januari": 1, "februari": 2, "maart": 3, "mei": 5, "augustus": 8,
}
# Abkürzungen (jan, feb, mär/mar/mrt, okt/oct, dez/dec, ...)
MONTH_ABBR = {name[:3]: num for name, num in MONTHS.items()}
MONTH_ABBR["mrt"] = 3

CLOSING_PHRASES = [
    "mit freundlichen grüßen", "mit freundlichem gruß", "herzliche grüße",
    "beste grüße", "viele grüße", "liebe grüße", "freundliche grüße",
    "grüße vom see", "mfg", "vg,",
    # Schweizer Schreibweise
    "mit freundlichen grüssen", "herzliche grüsse", "beste grüsse",
    "viele grüsse", "liebe grüsse", "freundliche grüsse",
    # Niederländisch / Englisch
    "met vriendelijke groet", "kind regards", "best regards",
]

DAVID_FOOTER_MARKER = "original message processed by david"

# Outlook-Hinweise wie "Sie erhalten nicht oft eine E-Mail von ..."
BANNER_RE = re.compile(
    r"^.*(ontvangt niet vaak e-?mail|don't often get e-?mail|"
    r"erhalten nicht oft (eine )?e-?mail).*$",
    re.IGNORECASE | re.MULTILINE,
)

# Link-/Bild-Reste aus HTML->Text-Konvertierung
LINK_RESIDUE_RE = re.compile(r"<(?:mailto|tel|https?):[^>\s]*>", re.IGNORECASE)
CID_RE = re.compile(r"\[cid:[^\]]*\]", re.IGNORECASE)

_HWS = r"[^\S\n]*"  # Leerraum ohne Zeilenumbruch (inkl. geschütztem Leerzeichen)

PATTERN_A = re.compile(
    rf"^{_HWS}(?:Von|From|Van){_HWS}:{_HWS}(?P<von>[^\n]+?)\s*\n"
    rf"{_HWS}(?:Gesendet|Sent|Verzonden|Datum|Date){_HWS}:{_HWS}(?P<datum>[^\n]+?)\s*\n"
    rf"{_HWS}(?:An|To|Aan){_HWS}:{_HWS}(?P<an>[^\n]+?)\s*\n"
    rf"(?:{_HWS}(?:Cc|Kopie){_HWS}:[^\n]*\n)?"
    rf"{_HWS}(?:Betreff|Subject|Onderwerp){_HWS}:{_HWS}(?P<betreff>[^\n]*?)\s*\n",
    re.IGNORECASE | re.MULTILINE,
)

PATTERN_B = re.compile(
    r"(?P<betreff>.+?)\s+(?P<tag>\d{1,2})\.\s*(?P<monat>\w+)\s+(?P<jahr>\d{4}),\s*"
    r"(?P<zeit>\d{1,2}:\d{2})\s*Uhr\s*\n+"
    r"Von\s+(?P<von>.+?)\s*\n+"
    r"An(?:\s*\(\d+\))?\s+(?P<an>.+?)\s*\n"
    r"(?:\s*Cc\s+.+?\s*\n)?",
)

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


@dataclass
class Message:
    sender: str
    recipient: str
    subject: str
    dt: datetime | None
    dt_raw: str
    body: str
    source_file: str
    from_header: bool = False  # True = aus den echten Mail-Headern, nicht aus einem Zitat


# ---------------------------------------------------------------- Hilfsfunktionen

def _clean_email_token(s: str) -> str:
    s = s.strip()
    s = re.sub(r"<mailto:[^>]*>", "", s)
    s = re.sub(r"\s+", " ", s).strip(" <>")
    # "kontakt@ssck.de <kontakt@ssck.de" -> "kontakt@ssck.de" (doppelte Nennung)
    m = re.match(r"^(.*?@[\w.-]+)\s*<\s*\1\s*>?$", s)
    if m:
        return m.group(1)
    # "Name <adresse>" sauber formatieren
    m2 = re.match(r"^(.+?)\s*<([\w.+-]+@[\w.-]+)>?$", s)
    if m2 and m2.group(1).strip() and "@" not in m2.group(1):
        return f"{m2.group(1).strip()} <{m2.group(2)}>"
    return s


def _month_number(name: str) -> int | None:
    key = name.strip().strip(".").lower()
    return MONTHS.get(key) or MONTH_ABBR.get(key[:3])


def _build_dt(year, month, day, hh, mm, ampm=None) -> datetime | None:
    try:
        hh = int(hh)
        if ampm:
            ap = ampm.lower().replace(".", "")
            if ap == "pm" and hh < 12:
                hh += 12
            elif ap == "am" and hh == 12:
                hh = 0
        return datetime(int(year), int(month), int(day), hh, int(mm))
    except (TypeError, ValueError):
        return None


def _parse_german_date(tag: str, monat: str, jahr: str, zeit: str) -> datetime | None:
    month = _month_number(monat)
    if not month:
        return None
    try:
        hh, mm = zeit.split(":")
    except ValueError:
        return None
    return _build_dt(jahr, month, tag, hh, mm)


_AMPM = r"(?:\s*(?P<ampm>[AaPp]\.?\s?[Mm]\.?))?"


def _parse_any_date(raw: str) -> datetime | None:
    """Datumsangaben aus Outlook-Zitaten in DE/EN/NL, z.B.
    'Dienstag, 11. August 2026 10:28', 'maandag 20 juli 2026 15:44',
    'Monday, July 20, 2026 3:44 PM', 'Monday, 20 July 2026 15:44',
    '20.07.2026 15:44'."""
    s = raw.replace("\xa0", " ")

    # 20.07.2026 15:44
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4}),?\s+(?:um\s+)?(\d{1,2}):(\d{2})" + _AMPM, s)
    if m:
        return _build_dt(m.group(3), m.group(2), m.group(1), m.group(4), m.group(5), m.group("ampm"))

    # 11. August 2026 10:28  /  20 juli 2026 15:44  /  20 July 2026 3:44 PM
    m = re.search(
        r"(\d{1,2})\.?\s+([^\W\d_]+)\.?,?\s+(\d{4}),?\s+(?:um\s+|at\s+|om\s+)?"
        r"(\d{1,2}):(\d{2})(?::\d{2})?" + _AMPM, s)
    if m:
        month = _month_number(m.group(2))
        if month:
            return _build_dt(m.group(3), month, m.group(1), m.group(4), m.group(5), m.group("ampm"))

    # July 20, 2026 3:44 PM
    m = re.search(
        r"([^\W\d_]+)\.?\s+(\d{1,2}),?\s+(\d{4}),?\s+(?:at\s+)?"
        r"(\d{1,2}):(\d{2})(?::\d{2})?" + _AMPM, s)
    if m:
        month = _month_number(m.group(1))
        if month:
            return _build_dt(m.group(3), month, m.group(2), m.group(4), m.group(5), m.group("ampm"))

    return None


def _clean_body(text: str) -> str:
    """Entfernt Link-/Bildreste und Outlook-Banner, normalisiert Leerzeilen."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = LINK_RESIDUE_RE.sub("", text)
    text = CID_RE.sub("", text)
    text = BANNER_RE.sub("", text)
    lines = []
    for line in text.split("\n"):
        line = line.rstrip()
        if not line.replace("\xa0", "").replace("​", "").strip():
            line = ""
        lines.append(line)
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _trim_signature(body: str) -> str:
    """Best-effort: schneidet Body nach Grußformel + 1-2 Zeilen (Name) ab,
    um lange Signaturen/Disclaimer zu entfernen."""
    lines = body.split("\n")
    for i, line in enumerate(lines):
        low = line.strip().lower().rstrip(",")
        if any(low == p.rstrip(",") or low.startswith(p) for p in CLOSING_PHRASES):
            keep = lines[: i + 1]
            extra = 0
            j = i + 1
            while j < len(lines) and extra < 2:
                if lines[j].strip():
                    keep.append(lines[j])
                    extra += 1
                j += 1
            return "\n".join(keep).strip()
    return body.strip()


def _split_body_from_footer(text: str) -> str:
    idx = text.lower().find(DAVID_FOOTER_MARKER)
    if idx != -1:
        return text[:idx]
    return text


def _prepare(segment: str) -> str:
    return _trim_signature(_clean_body(_split_body_from_footer(segment)))


# ---------------------------------------------------------------- Parsen

def parse_eml_bytes(raw_bytes: bytes, filename: str) -> list[Message]:
    msg = BytesParser(policy=policy.default).parsebytes(raw_bytes)
    body_part = msg.get_body(preferencelist=("plain", "html"))
    text = body_part.get_content() if body_part else ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    # Kopfnachricht: Metadaten aus echten E-Mail-Headern
    top_sender = _clean_email_token(str(msg["From"] or ""))
    top_recipient = _clean_email_token(str(msg["To"] or ""))
    top_subject = str(msg["Subject"] or "").strip()
    top_dt = None
    if msg["Date"]:
        try:
            raw_dt = parsedate_to_datetime(msg["Date"])
            # Header-Zeit (meist UTC) auf deutsche Lokalzeit umrechnen, damit sie
            # mit den lokal geschriebenen Zeiten in Zitatblöcken vergleichbar ist
            top_dt = raw_dt.astimezone(BERLIN).replace(tzinfo=None) if raw_dt.tzinfo else raw_dt
        except Exception:
            top_dt = None

    matches = [("A", m) for m in PATTERN_A.finditer(text)]
    matches += [("B", m) for m in PATTERN_B.finditer(text)]
    matches.sort(key=lambda t: t[1].start())

    # Überlappende Treffer verwerfen (sicherheitshalber)
    filtered = []
    last_end = -1
    for kind, m in matches:
        if m.start() >= last_end:
            filtered.append((kind, m))
            last_end = m.end()
    matches = filtered

    messages: list[Message] = []

    first_start = matches[0][1].start() if matches else len(text)
    messages.append(
        Message(
            sender=top_sender or "?",
            recipient=top_recipient or "?",
            subject=top_subject or "?",
            dt=top_dt,
            dt_raw=str(msg["Date"] or ""),
            body=_prepare(text[:first_start]),
            source_file=filename,
            from_header=True,
        )
    )

    for i, (kind, m) in enumerate(matches):
        seg_end = matches[i + 1][1].start() if i + 1 < len(matches) else len(text)
        seg_body = _prepare(text[m.end():seg_end])

        sender = _clean_email_token(m.group("von"))
        recipient = _clean_email_token(m.group("an"))
        subject = m.group("betreff").strip()
        if kind == "A":
            dt_raw = m.group("datum").strip()
            dt = _parse_any_date(dt_raw)
        else:
            dt_raw = f"{m.group('tag')}. {m.group('monat')} {m.group('jahr')}, {m.group('zeit')} Uhr"
            dt = _parse_german_date(m.group("tag"), m.group("monat"), m.group("jahr"), m.group("zeit"))

        if seg_body:
            messages.append(
                Message(
                    sender=sender,
                    recipient=recipient,
                    subject=subject,
                    dt=dt,
                    dt_raw=dt_raw,
                    body=seg_body,
                    source_file=filename,
                )
            )

    return messages


# ---------------------------------------------------------------- Deduplizieren

DUP_WINDOW_SECONDS = 10 * 60


def _norm_text(s: str) -> str:
    s = LINK_RESIDUE_RE.sub("", s)
    s = CID_RE.sub("", s)
    return re.sub(r"[\W_]+", "", s.lower())[:1500]


def _email_of(s: str) -> str | None:
    m = EMAIL_RE.search(s or "")
    return m.group(0).lower() if m else None


def _is_duplicate(a: Message, b: Message) -> bool:
    ea, eb = _email_of(a.sender), _email_of(b.sender)
    if ea and eb and ea != eb:
        return False

    both_dated = a.dt is not None and b.dt is not None
    if both_dated and abs((a.dt - b.dt).total_seconds()) > DUP_WINDOW_SECONDS:
        return False

    ta, tb = _norm_text(a.body), _norm_text(b.body)
    if not ta or not tb:
        return both_dated and ta == tb

    # Eine Fassung enthält die andere komplett (z.B. weil ein Client mehr Signatur mitliefert)
    short, long_ = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    if both_dated and len(short) >= 60 and short in long_:
        return True

    threshold = 0.9 if both_dated else 0.97
    sm = SequenceMatcher(None, ta, tb, autojunk=False)
    if sm.quick_ratio() < threshold:
        return False
    return sm.ratio() >= threshold


def _preference(m: Message):
    # Originalfassung aus den Headern vor Zitat; Absender mit Mailadresse vor
    # reinem Anzeigenamen; bei Gleichstand die kürzere (sauberer zerlegte) Fassung.
    return (not m.from_header, _email_of(m.sender) is None, len(m.body))


def merge_threads(files: list[tuple[str, bytes]]) -> list[Message]:
    """files: Liste von (dateiname, rohbytes). Gibt deduplizierte,
    chronologisch sortierte Nachrichtenliste zurück."""
    all_msgs: list[Message] = []
    for filename, raw in files:
        all_msgs.extend(parse_eml_bytes(raw, filename))

    kept: list[Message] = []
    for msg in sorted(all_msgs, key=_preference):
        if not any(_is_duplicate(msg, k) for k in kept):
            kept.append(msg)

    kept.sort(key=lambda m: (m.dt is None, m.dt or datetime.min))
    return kept
