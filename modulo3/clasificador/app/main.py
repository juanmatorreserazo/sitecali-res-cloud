"""Clasificador de imágenes de SITECALI-Res para el Microproyecto 2 (punto 2).

Mantiene el contrato del ejemplo sugerido por la guía (POST /predict con el campo «img»),
pero con herramientas vigentes: un modelo preentrenado de torchvision exportado a ONNX y
servido con ONNX Runtime y FastAPI.
"""
import io
import json
import os
import socket
import time

import numpy as np
import onnxruntime as ort
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import HTMLResponse
from PIL import Image, UnidentifiedImageError

DIR_MODELO = os.environ.get("DIR_MODELO", "/modelo")
MAX_BYTES = int(os.environ.get("MAX_BYTES", str(8 * 1024 * 1024)))
HILOS = int(os.environ.get("HILOS", "1"))

with open(os.path.join(DIR_MODELO, "meta.json"), encoding="utf-8") as f:
    META = json.load(f)
CATEGORIAS = META["categorias"]
MEDIA = np.array(META["media"], dtype=np.float32).reshape(3, 1, 1)
DESV = np.array(META["desviacion"], dtype=np.float32).reshape(3, 1, 1)

opciones = ort.SessionOptions()
opciones.intra_op_num_threads = HILOS
opciones.inter_op_num_threads = 1
SESION = ort.InferenceSession(
    os.path.join(DIR_MODELO, "modelo.onnx"), opciones, providers=["CPUExecutionProvider"]
)
ENTRADA = SESION.get_inputs()[0].name
POD = socket.gethostname()

app = FastAPI(title="SITECALI-Res · clasificador de imágenes", version="1.0.0")


def preparar(imagen: Image.Image) -> np.ndarray:
    """Replica las transformaciones de los pesos: redimensiona el lado corto, recorta al centro y normaliza."""
    imagen = imagen.convert("RGB")
    lado = META["redimension"]
    ancho, alto = imagen.size
    escala = lado / min(ancho, alto)
    imagen = imagen.resize((max(lado, round(ancho * escala)), max(lado, round(alto * escala))), Image.BILINEAR)
    ancho, alto = imagen.size
    r = META["recorte"]
    izq, arr = (ancho - r) // 2, (alto - r) // 2
    imagen = imagen.crop((izq, arr, izq + r, arr + r))
    x = np.asarray(imagen, dtype=np.float32).transpose(2, 0, 1) / 255.0
    return ((x - MEDIA) / DESV)[np.newaxis, :]


def softmax(v: np.ndarray) -> np.ndarray:
    e = np.exp(v - v.max())
    return e / e.sum()


@app.get("/salud")
def salud():
    return {"estado": "ok", "pod": POD, "modelo": META["modelo"], "pesos": META["pesos"]}


@app.post("/predict")
async def predecir(img: UploadFile = File(...)):
    datos = await img.read(MAX_BYTES + 1)
    if len(datos) > MAX_BYTES:
        raise HTTPException(413, f"La imagen supera {MAX_BYTES // (1024 * 1024)} MB")
    try:
        imagen = Image.open(io.BytesIO(datos))
        imagen.load()
    except (UnidentifiedImageError, OSError):
        raise HTTPException(400, "El archivo no es una imagen legible")
    t0 = time.perf_counter()
    logits = SESION.run(None, {ENTRADA: preparar(imagen)})[0][0]
    ms = (time.perf_counter() - t0) * 1000
    p = softmax(logits)
    top = np.argsort(p)[::-1][:5]
    return {
        "clase": CATEGORIAS[int(top[0])],
        "probabilidad": round(float(p[top[0]]), 4),
        "top5": [{"clase": CATEGORIAS[int(i)], "probabilidad": round(float(p[i]), 4)} for i in top],
        "modelo": f'{META["modelo"]} ({META["pesos"]})',
        "inferencia_ms": round(ms, 1),
        "pod": POD,
    }


@app.get("/", response_class=HTMLResponse)
def inicio():
    return """<!doctype html><html lang="es"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Clasificador · SITECALI-Res</title>
<style>body{font-family:system-ui,Arial,sans-serif;max-width:640px;margin:40px auto;padding:0 16px;background:#F4F1EA;color:#15161A}
h1{font-size:22px}pre{background:#EBE7DD;padding:12px;overflow:auto}button{padding:8px 14px}</style>
<h1>Clasificador de imágenes · SITECALI-Res</h1>
<p>Microproyecto 2, punto 2. Sube una imagen y el modelo devuelve las cinco clases más probables y el pod que respondió.</p>
<form id="f"><input type="file" name="img" accept="image/*" required> <button>Clasificar</button></form>
<pre id="r"></pre>
<script>
document.getElementById('f').onsubmit=async e=>{e.preventDefault();const r=document.getElementById('r');r.textContent='…';
const res=await fetch('/predict',{method:'POST',body:new FormData(e.target)});r.textContent=JSON.stringify(await res.json(),null,2)};
</script></html>"""
