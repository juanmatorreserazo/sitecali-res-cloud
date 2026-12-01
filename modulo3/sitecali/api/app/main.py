"""API del canal de SITECALI-Res (Microproyecto 2, punto 3).

Dos modos, la misma imagen:
  MODO=publico  lee con el rol lector_publico, que solo ve el esquema publico (barrios con la regla del piso).
  MODO=interno  lee con lector_interno (esquema interno: barrios completos y manzanas). Solo corre en Minikube.

La regla de divulgación ya viene aplicada en el corte y la separación de perfiles la hace la base; la api no
decide qué es público, solo sirve lo que su rol puede leer.
"""
from __future__ import annotations

import json
import os
import socket
import time
from contextlib import asynccontextmanager

import psycopg
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import Response
from psycopg_pool import ConnectionPool

MODO = os.environ.get("MODO", "publico")
ESQUEMA = "interno" if MODO == "interno" else "publico"
POD = os.environ.get("HOSTNAME", socket.gethostname())
CACHE_S = int(os.environ.get("CACHE_SEGUNDOS", "300"))

pool: ConnectionPool | None = None
_cache: dict[str, tuple[float, bytes]] = {}


@asynccontextmanager
async def ciclo(app: FastAPI):
    global pool
    pool = ConnectionPool(min_size=1, max_size=int(os.environ.get("POOL_MAX", "4")), open=False,
                          kwargs={"connect_timeout": 5, "application_name": f"sitecali-api-{MODO}"})
    pool.open(wait=False)
    yield
    pool.close()


app = FastAPI(title=f"SITECALI-Res · api {MODO}", version="1.0.0", lifespan=ciclo,
              docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1024)


def consulta(q: str, params: tuple = ()) -> list[tuple]:
    with pool.connection() as con, con.cursor() as cur:
        cur.execute(q, params)
        return cur.fetchall()


def en_cache(clave: str, fabricar) -> bytes:
    ahora = time.monotonic()
    if clave in _cache and ahora - _cache[clave][0] < CACHE_S:
        return _cache[clave][1]
    cuerpo = fabricar()
    _cache[clave] = (ahora, cuerpo)
    return cuerpo


def geojson(tabla: str, donde: str = "", params: tuple = ()) -> bytes:
    q = f"""SELECT json_build_object('type','FeatureCollection','features', coalesce(json_agg(ST_AsGeoJSON(t.*, 'geom', 6)::json), '[]'::json))
            FROM {ESQUEMA}.{tabla} t {donde}"""
    return json.dumps(consulta(q, params)[0][0], ensure_ascii=False).encode()


def respuesta(cuerpo: bytes, tipo: str = "application/geo+json") -> Response:
    return Response(cuerpo, media_type=tipo, headers={"X-Pod": POD, "X-Modo": MODO, "Cache-Control": f"public, max-age={CACHE_S}"})


@app.get("/api/salud")
def salud():
    try:
        consulta("SELECT 1")
        base = "ok"
    except Exception as e:  # la sonda de vida no debe tumbar el pod si la base reinicia
        base = f"sin conexión ({e.__class__.__name__})"
    return {"estado": "ok", "modo": MODO, "pod": POD, "base": base}


@app.get("/api/modo")
def modo():
    return {"modo": MODO, "escalas": ["ciudad", "comuna", "barrio"] + (["manzana"] if MODO == "interno" else []), "pod": POD}


@app.get("/api/definiciones")
def definiciones():
    filas = consulta(f"SELECT valor FROM {ESQUEMA}.metadatos WHERE clave = 'procedencia'")
    if not filas:
        raise HTTPException(404, "sin metadatos")
    p = filas[0][0]
    return {"definiciones": p.get("definiciones", {}), "generado": p.get("generado"), "resumen": p.get("resumen", {})}


@app.get("/api/barrios")
def barrios():
    return respuesta(en_cache("barrios", lambda: geojson("barrio")))


@app.get("/api/barrio/{cod}")
def barrio(cod: str):
    filas = consulta(f"SELECT row_to_json(t) FROM (SELECT * FROM {ESQUEMA}.barrio WHERE cod_barrio_2026 = %s) t", (cod,))
    if not filas:
        raise HTTPException(404, "barrio no encontrado")
    d = filas[0][0]
    d.pop("geom", None)
    return respuesta(json.dumps(d, ensure_ascii=False).encode(), "application/json")


@app.get("/api/ciudad")
def ciudad():
    def fabricar():
        f = consulta(f"""SELECT count(*), sum(poblacion), count(*) FILTER (WHERE bajo_piso_300), count(*) FILTER (WHERE es_sector)
                         FROM {ESQUEMA}.barrio""")[0]
        c = consulta(f"""SELECT comuna, sum(poblacion) FROM {ESQUEMA}.barrio GROUP BY comuna ORDER BY comuna""")
        return json.dumps({"unidades": f[0], "poblacion_en_barrios": f[1], "bajo_piso_300": f[2], "sectores": f[3],
                           "comunas": [{"comuna": k, "poblacion": v} for k, v in c]}, ensure_ascii=False).encode()
    return respuesta(en_cache("ciudad", fabricar), "application/json")


@app.get("/api/piramide/{unidad}")
def piramide(unidad: str):
    """Pirámide de un barrio o unidad propia (código), de una comuna («comuna-15») o de la ciudad («ciudad»)."""
    def fabricar():
        filas = consulta(f"""SELECT vigencia, sexo, edad_desde, edad_hasta, personas FROM {ESQUEMA}.piramide
                             WHERE unidad = %s ORDER BY vigencia, sexo, edad_desde""", (unidad,))
        if not filas:
            return b""
        return json.dumps({"unidad": unidad, "grupos": [
            {"vigencia": v, "sexo": s, "edad_desde": a, "edad_hasta": b, "personas": p} for v, s, a, b, p in filas]},
            ensure_ascii=False).encode()
    cuerpo = en_cache(f"pir-{unidad}", fabricar)
    if not cuerpo:
        raise HTTPException(404, "sin pirámide (unidad bajo el piso de 300 personas o inexistente)")
    return respuesta(cuerpo, "application/json")


def solo_interno():
    if MODO != "interno":
        # el rol público tampoco tiene permiso sobre el esquema interno: esta respuesta es cortesía, no la barrera
        raise HTTPException(404, "La escala de manzana no está disponible en el canal público de SITECALI-Res")


@app.get("/api/manzanas")
def manzanas(barrio: str = Query(..., description="cod_barrio_2026 o código de unidad propia")):
    solo_interno()
    return respuesta(en_cache(f"mz-{barrio}", lambda: geojson("manzana", "WHERE cod_barrio_2026 = %s OR unidad = %s", (barrio, barrio))))


@app.get("/api/manzana/{cod}")
def manzana(cod: str):
    solo_interno()
    filas = consulta(f"SELECT row_to_json(t) FROM (SELECT * FROM {ESQUEMA}.manzana WHERE cod_manzana_2025 = %s) t", (cod,))
    if not filas:
        raise HTTPException(404, "manzana no encontrada")
    d = filas[0][0]
    d.pop("geom", None)
    return respuesta(json.dumps(d, ensure_ascii=False).encode(), "application/json")
