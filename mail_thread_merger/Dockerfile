ARG BUILD_FROM=ghcr.io/home-assistant/base-python:3.13-alpine3.23
FROM ${BUILD_FROM}

# Umgebungsvariablen an das Programm weiterreichen
ENV S6_KEEP_ENV=1

# tzdata für die Zeitzonen-Umrechnung, pango + Schriften für WeasyPrint (PDF)
RUN apk add --no-cache tzdata pango fontconfig font-liberation

COPY requirements.txt /tmp/requirements.txt
RUN pip3 install --no-cache-dir -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt

COPY app /app
WORKDIR /app

CMD ["python3", "-u", "/app/main.py"]
