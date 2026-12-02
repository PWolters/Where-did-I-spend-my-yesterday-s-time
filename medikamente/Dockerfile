ARG BUILD_FROM=ghcr.io/home-assistant/base-python:3.13-alpine3.23
FROM ${BUILD_FROM}

# Umgebungsvariablen (u. a. SUPERVISOR_TOKEN) an das Programm weiterreichen
ENV S6_KEEP_ENV=1

# tzdata für Zeitzonen, poppler-utils (pdftoppm) für die Seitenvorschau des Berichts
# cups-client (lp) für den Druckmodus „cups“, tesseract für den Text auf Packungsfotos
RUN apk add --no-cache tzdata poppler-utils font-liberation fontconfig cups-client \
        tesseract-ocr tesseract-ocr-data-deu tesseract-ocr-data-eng

COPY requirements.txt /tmp/requirements.txt
RUN pip3 install --no-cache-dir -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt

COPY app /app
WORKDIR /app

CMD ["python3", "-u", "/app/main.py"]

LABEL \
    org.opencontainers.image.title="Home Assistant App: Medikamente" \
    org.opencontainers.image.description="Medikamentenpläne mit eskalierenden Erinnerungen, Vorrat, Rezepten und Tagebuch" \
    org.opencontainers.image.source="https://github.com/PWolters/ha-addons" \
    org.opencontainers.image.licenses="MIT"
