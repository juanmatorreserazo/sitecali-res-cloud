"""Microproyecto 3 · Script de puntuación del endpoint REST del modelo de calor (Azure ML, endpoint en línea administrado).

Entrada (JSON):
  {"manzanas": [{"cod_manzana_2025": "...", "frac_dosel_2m": 0.05, ..., "e3m_tipo_vivienda": "casas"}, ...],
   "aumento_verde": 0.10}          # opcional; fracción de la celda que pasa de superficie dura a copa de árbol (0,10 = 10 %)
Salida (JSON):
  {"resultados": [{"cod_manzana_2025": "...", "anomalia_predicha_c": 3.1, "anomalia_mas_verde_c": 2.9,
                   "cambio_c": -0.2}, ...], "nota": "..."}
Las variables que falten se tratan como vacías; el modelo de árboles sabe manejar vacíos.
"""
import json, os, pathlib
import joblib, numpy as np, pandas as pd

modelo = None
VARS = None


def init():
    global modelo, VARS
    base = pathlib.Path(os.getenv("AZUREML_MODEL_DIR", "."))
    ruta = next(base.rglob("modelo_calor.joblib"))
    modelo = joblib.load(ruta)
    VARS = json.loads((ruta.parent / "variables.json").read_text(encoding="utf-8"))


def _tabla(filas):
    t = pd.DataFrame(filas)
    for c in VARS["numericas"]:
        t[c] = pd.to_numeric(t.get(c), errors="coerce").astype(float)
    for c in VARS["categoricas"]:
        t[c] = t.get(c, pd.Series(["sin dato"] * len(t))).fillna("sin dato").astype(str)
    return t


def run(raw):
    datos = json.loads(raw)
    filas = datos.get("manzanas", [])
    if not filas:
        return {"error": "Envíe al menos una manzana en 'manzanas'."}
    aumento = float(datos.get("aumento_verde", VARS.get("aumento_dosel", 0.10)))
    t = _tabla(filas)
    X = t[VARS["numericas"] + VARS["categoricas"]]
    X2 = X.copy()  # el mismo escenario del entrenamiento: una fracción de la celda pasa a copa de árbol
    for c in ["frac_dosel_2m", "frac_dosel_5m", "veg_frac_celda"]:
        X2[c] = (X2[c] + aumento).clip(upper=1.0)
    X2["ndvi_celda"] = (X2["ndvi_celda"] + 0.6 * aumento).clip(upper=0.9)
    X2["copa_m2_celda"] = (X2["copa_m2_celda"] + 10000.0 * aumento).clip(upper=10000.0)
    p0, p1 = modelo.predict(X), modelo.predict(X2)
    cods = t["cod_manzana_2025"] if "cod_manzana_2025" in t else pd.Series([None] * len(t))
    res = [{"cod_manzana_2025": c, "anomalia_predicha_c": round(float(a), 2),
            "anomalia_mas_verde_c": round(float(b), 2), "cambio_c": round(float(b - a), 2)}
           for c, a, b in zip(cods, p0, p1)]
    return {"resultados": res, "aumento_verde": aumento,
            "nota": "Anomalía de temperatura de superficie frente a la mediana de la Cali urbana del día (Landsat, 2019-2026); "
                    "no es temperatura del aire. El cambio es una asociación del modelo, no un efecto causal garantizado."}
