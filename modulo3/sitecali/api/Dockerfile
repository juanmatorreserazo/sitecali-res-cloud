# syntax=docker/dockerfile:1
# api del canal de SITECALI-Res. La misma imagen sirve el modo público y el interno (variable MODO).
ARG PYTHON_IMAGE=python:3.14-slim-trixie
FROM ${PYTHON_IMAGE}
LABEL org.opencontainers.image.title="sitecali-api" \
      org.opencontainers.image.description="API del canal de SITECALI-Res (FastAPI + PostGIS) · Microproyecto 2" \
      org.opencontainers.image.source="https://github.com/juanmatorreserazo/sitecali-res-cloud"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
 && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin sitecali
COPY app/ /app/
USER 10001
EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers"]
