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


def fehler_erklaeren(e):
    """Technische SMTP-Fehler in verständliche Hinweise übersetzen."""
    import socket
    text = str(e)
    if isinstance(e, smtplib.SMTPAuthenticationError):
        return ("Anmeldung abgelehnt – Benutzer oder Passwort stimmen nicht. Bei Gmail, GMX, Web.de, "
                f"iCloud u. Ä. ist oft ein App-Passwort nötig. ({text})")
    if isinstance(e, smtplib.SMTPSenderRefused):
        return f"Absender abgelehnt – „absender“ muss zum Konto passen. ({text})"
    if isinstance(e, smtplib.SMTPRecipientsRefused):
        return f"Empfänger abgelehnt. ({text})"
    if isinstance(e, ssl.SSLError):
        return ("Verschlüsselung passt nicht zum Port – üblich sind 587 mit „starttls“ oder 465 mit „ssl“. "
                f"({text})")
    if isinstance(e, smtplib.SMTPServerDisconnected):
        return ("Server hat die Verbindung getrennt – oft falsche Verschlüsselung zum Port "
                f"(587 = starttls, 465 = ssl). ({text})")
    if isinstance(e, smtplib.SMTPNotSupportedError):
        return f"Der Server kann kein STARTTLS – Verschlüsselung „ssl“ oder „keine“ probieren. ({text})"
    if isinstance(e, socket.gaierror):
        return f"Servername nicht gefunden – „smtp_server“ prüfen. ({text})"
    if isinstance(e, (ConnectionRefusedError, TimeoutError, socket.timeout)):
        return f"Keine Verbindung zum Server – Servername und Port prüfen. ({text})"
    return text
