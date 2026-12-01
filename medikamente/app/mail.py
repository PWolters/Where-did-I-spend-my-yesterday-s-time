"""
E-Mail-Versand per SMTP (Zugangsdaten aus der Add-on-Konfiguration).
"""

import asyncio
import logging
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

_LOGGER = logging.getLogger("medikamente.mail")

ADRESSE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def eingerichtet(optionen):
    return bool(optionen.get("smtp_server"))


def _senden(optionen, empfaenger, betreff, text, pdf=None, dateiname=None, bcc=None, antwort_an=None):
    if not optionen.get("smtp_server"):
        raise RuntimeError("Kein SMTP-Server in der Add-on-Konfiguration eingetragen")
    empfaenger = [e.strip() for e in empfaenger if e and e.strip()]
    if not empfaenger:
        raise ValueError("Bitte mindestens einen Empfänger angeben")
    bcc = [e.strip() for e in (bcc or []) if e and e.strip() and e.strip() not in empfaenger]
    falsch = [e for e in empfaenger + bcc if not ADRESSE.match(e)]
    if falsch:
        raise ValueError(f"Ungültige E-Mail-Adresse: {', '.join(falsch)}")

    absender = (optionen.get("absender") or "").strip()
    if not absender and "@" in (optionen.get("smtp_benutzer") or ""):
        absender = optionen["smtp_benutzer"].strip()
    if "@" not in absender:
        raise RuntimeError("Kein gültiger Absender – bitte in der Add-on-Konfiguration "
                           "„absender“ eintragen")

    msg = EmailMessage()
    msg["Subject"] = betreff
    msg["From"] = absender
    msg["To"] = ", ".join(empfaenger)
    if antwort_an and ADRESSE.match(antwort_an):
        msg["Reply-To"] = antwort_an
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=absender.split("@")[-1])
    msg.set_content(text)
    if pdf:
        msg.add_attachment(pdf, maintype="application", subtype="pdf", filename=dateiname)

    host = optionen["smtp_server"]
    port = int(optionen.get("smtp_port") or 587)
    modus = optionen.get("smtp_verschluesselung", "starttls")
    kontext = ssl.create_default_context()
    if modus == "ssl":
        server = smtplib.SMTP_SSL(host, port, timeout=30, context=kontext)
    else:
        server = smtplib.SMTP(host, port, timeout=30)
    with server:
        server.ehlo()
        if modus == "starttls":
            server.starttls(context=kontext)
            server.ehlo()
        if optionen.get("smtp_benutzer"):
            server.login(optionen["smtp_benutzer"], optionen.get("smtp_passwort", ""))
        server.send_message(msg, to_addrs=empfaenger + bcc)   # Bcc steht nicht im Kopf
    _LOGGER.info("„%s“ an %s verschickt", betreff, msg["To"])
    return msg["To"]


async def senden(optionen, empfaenger, betreff, text, pdf=None, dateiname=None, bcc=None,
                 antwort_an=None):
    return await asyncio.to_thread(_senden, optionen, empfaenger, betreff, text, pdf, dateiname,
                                   bcc, antwort_an)
