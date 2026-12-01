# syntax=docker/dockerfile:1
# Clasificador de imágenes de SITECALI-Res (Microproyecto 2, punto 2).
# Dos etapas: la primera descarga los pesos preentrenados de torchvision y exporta el modelo a ONNX;
# la segunda sirve ese modelo con ONNX Runtime y FastAPI, sin PyTorch, para que la imagen pese poco
# y arranque rápido en nodos de 2 vCPU.
#
# La imagen base se fija con el número exacto el día de la construcción (ver LEEME.md):
#   docker build --build-arg PYTHON_IMAGE=python:3.14.X-slim-trixie ...
ARG PYTHON_IMAGE=python:3.14-slim-trixie

FROM ${PYTHON_IMAGE} AS exportar
ARG MODELO=mobilenet_v3_large
ARG PESOS=IMAGENET1K_V2
WORKDIR /trabajo
COPY requirements-exportar.txt .
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu \
        torch==2.15.0 torchvision==0.29.2 \
 && pip install --no-cache-dir -r requirements-exportar.txt
COPY exportar.py .
RUN MODELO=${MODELO} PESOS=${PESOS} SALIDA=/modelo python exportar.py

FROM ${PYTHON_IMAGE}
LABEL org.opencontainers.image.title="sitecali-clasificador" \
      org.opencontainers.image.description="Clasificador de imágenes (ONNX Runtime + FastAPI) · SITECALI-Res · Microproyecto 2" \
      org.opencontainers.image.source="https://github.com/juanmatorreserazo/sitecali-res-cloud"
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DIR_MODELO=/modelo
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
 && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin clasificador
COPY --from=exportar /modelo /modelo
COPY app/ /app/
USER 10001
EXPOSE 5000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "5000", "--workers", "1"]
