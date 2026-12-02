# Verwendete Fremdsoftware · Third-party software

Das Add-on „Medikamente“ steht unter der [MIT-Lizenz](../LICENSE). Es nutzt
folgende freie Software, deren Lizenzen weiter gelten:

| Komponente | Wofür | Lizenz |
|---|---|---|
| [zxing-wasm](https://github.com/Sec-ant/zxing-wasm) 3.1.8 (mitgeliefert in `app/static/zxing`, enthält [ZXing-C++](https://github.com/zxing-cpp/zxing-cpp)) | Barcodes und DataMatrix-Codes im Browser lesen | MIT (zxing-wasm), Apache-2.0 (ZXing-C++) – Lizenztext in `app/static/zxing/LICENSE` |
| [aiohttp](https://github.com/aio-libs/aiohttp) | Webserver und Verbindung zu Home Assistant | Apache-2.0 |
| [ReportLab](https://www.reportlab.com/opensource/) | PDFs (Medikationsplan, Arztbericht), QR- und Strichcodes | BSD |
| [pyStrich](https://github.com/mmulqueen/pyStrich) | DataMatrix-Code des Medikationsplans | Apache-2.0 |
| [Pillow](https://python-pillow.org/) (über ReportLab) | Fotos verkleinern und drehen | MIT-CMU (HPND) |
| [Tesseract OCR](https://github.com/tesseract-ocr/tesseract) mit Sprachdaten deu/eng | Text auf Packungsfotos lesen | Apache-2.0 |
| [Poppler](https://poppler.freedesktop.org/) (`pdftoppm`) | Seitenvorschau der PDFs | GPL-2.0-or-later (eigenständiges Programm im Container) |
| [Liberation Fonts](https://github.com/liberationfonts/liberation-fonts) | Schrift in den PDFs (eingebettet) | SIL Open Font License 1.1 |
| CUPS-Client (`lp`) | Drucken im Modus „cups“ | Apache-2.0 |
| Home-Assistant-Basisimage (Alpine Linux, Python) | Laufzeitumgebung | jeweilige Lizenzen der Pakete |

Das Format des Codes auf dem Medikationsplan folgt der öffentlich
zugänglichen Spezifikation des bundeseinheitlichen Medikationsplans
(Anlage 3 zur Vereinbarung nach § 31a SGB V). Der ausgedruckte Plan ist ein
selbst geführter Plan und kein zertifizierter Medikationsplan.

Genannte Marken (Home Assistant, Sonos, WhatsApp, Apple Watch, iPhone …)
gehören ihren Inhabern und werden nur zur Beschreibung verwendet.
