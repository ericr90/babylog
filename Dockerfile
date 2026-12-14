FROM python:3.13-alpine

ENV PYTHONUNBUFFERED=1 \
    DB_PATH=/data/babylog.db \
    PORT=8080 \
    TZ=Europe/Amsterdam

RUN apk add --no-cache tzdata \
 && adduser -D -u 1000 babylog \
 && mkdir -p /data && chown babylog /data

WORKDIR /app
COPY app/ /app/

USER babylog
VOLUME ["/data"]
EXPOSE 8080

HEALTHCHECK --interval=60s --timeout=5s --start-period=10s \
  CMD wget -qO- http://127.0.0.1:8080/healthz || exit 1

CMD ["python", "/app/server.py"]
