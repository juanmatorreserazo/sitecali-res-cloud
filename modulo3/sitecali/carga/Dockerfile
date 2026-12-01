# syntax=docker/dockerfile:1
# Cargador de cortes de SITECALI-Res a PostGIS (Job de Kubernetes).
#   sitecali/carga:1.0.0          solo el programa; el canal interno le monta el corte desde el nodo de Minikube
#   sitecali/carga-publico:1.0.0  el programa más el corte público dentro (Dockerfile.publico); va al ACR privado
ARG PYTHON_IMAGE=python:3.14-slim-trixie
FROM ${PYTHON_IMAGE}
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
 && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin sitecali
COPY cargar.py /app/
USER 10001
CMD ["python", "/app/cargar.py"]
