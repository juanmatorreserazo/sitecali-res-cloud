"""Carga un corte de SITECALI-Res en PostGIS.

Corre como Job de Kubernetes. Lee los GeoJSON del corte (publico/ o interno/) y los deja en su esquema:

  publico.barrio      (canal público; lo leen lector_publico y lector_interno)
  publico.metadatos   definiciones y procedencia del corte
  interno.barrio      (canal interno; solo lector_interno)
  interno.manzana     (canal interno; solo lector_interno)

La separación de perfiles se hace en la base: lector_publico no tiene USAGE sobre el esquema interno, así que
la api pública no puede leerlo aunque un error de programación lo intentara. Cada carga reemplaza las tablas
dentro de una transacción.

Variables: PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD (administrador), CANAL (publico|interno),
DIR_CORTE (por omisión /corte/<canal>), LECTOR_PUBLICO_CLAVE, LECTOR_INTERNO_CLAVE.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import psycopg
from psycopg import sql

CANAL = os.environ.get("CANAL", "publico")
if CANAL not in ("publico", "interno"):
    sys.exit("CANAL debe ser publico o interno")
DIR = Path(os.environ.get("DIR_CORTE", f"/corte/{CANAL}"))
TABLAS = {"publico": {"barrio": "barrios.geojson"}, "interno": {"barrio": "barrios.geojson", "manzana": "manzanas.geojson"}}


def esperar_base(intentos: int = 60) -> psycopg.Connection:
    for i in range(intentos):
        try:
            return psycopg.connect(connect_timeout=5)
        except psycopg.OperationalError as e:
            print(f"esperando la base ({i + 1}/{intentos}): {e.__class__.__name__}", flush=True)
            time.sleep(5)
    sys.exit("La base no respondió")


def tipo(valores: list) -> str:
    v = [x for x in valores if x is not None]
    if v and all(isinstance(x, bool) for x in v):
        return "boolean"
    if v and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v):
        return "double precision"
    return "text"


def roles(cur) -> None:
    for rol, var in (("lector_publico", "LECTOR_PUBLICO_CLAVE"), ("lector_interno", "LECTOR_INTERNO_CLAVE")):
        clave = os.environ.get(var)
        if not clave:
            continue
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (rol,))
        accion = "ALTER" if cur.fetchone() else "CREATE"
        cur.execute(sql.SQL(f"{accion} ROLE {{}} LOGIN PASSWORD {{}}").format(sql.Identifier(rol), sql.Literal(clave)))
    cur.execute("CREATE SCHEMA IF NOT EXISTS publico")
    cur.execute("CREATE SCHEMA IF NOT EXISTS interno")
    cur.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")   # PostGIS vive en public: se deja USAGE, no CREATE
    cur.execute("REVOKE ALL ON SCHEMA interno FROM PUBLIC")
    cur.execute("SELECT rolname FROM pg_roles WHERE rolname IN ('lector_publico','lector_interno')")
    existentes = {r[0] for r in cur.fetchall()}
    for rol in existentes:
        cur.execute(sql.SQL("GRANT USAGE ON SCHEMA publico TO {}").format(sql.Identifier(rol)))
        cur.execute(sql.SQL("ALTER DEFAULT PRIVILEGES IN SCHEMA publico GRANT SELECT ON TABLES TO {}").format(sql.Identifier(rol)))
    if "lector_interno" in existentes:
        cur.execute("GRANT USAGE ON SCHEMA interno TO lector_interno")
        cur.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA interno GRANT SELECT ON TABLES TO lector_interno")
    if "lector_publico" in existentes:
        cur.execute("REVOKE ALL ON SCHEMA interno FROM lector_publico")


def cargar_tabla(cur, esquema: str, tabla: str, archivo: Path) -> int:
    fc = json.loads(archivo.read_text(encoding="utf-8"))
    feats = fc["features"]
    columnas = list(feats[0]["properties"].keys())
    tipos = {c: tipo([f["properties"].get(c) for f in feats]) for c in columnas}
    if "cod_barrio_2026" in tipos:
        tipos["cod_barrio_2026"] = "text"
    nombre = sql.Identifier(esquema, tabla)
    cur.execute(sql.SQL("DROP TABLE IF EXISTS {} CASCADE").format(nombre))
    defs = sql.SQL(", ").join(sql.SQL("{} {}").format(sql.Identifier(c), sql.SQL(tipos[c])) for c in columnas)
    cur.execute(sql.SQL("CREATE TABLE {} ({}, geom geometry(MultiPolygon, 4326))").format(nombre, defs))
    ins = sql.SQL("INSERT INTO {} ({}, geom) VALUES ({}, ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326)))").format(
        nombre, sql.SQL(", ").join(map(sql.Identifier, columnas)), sql.SQL(", ").join(sql.Placeholder() * len(columnas)))
    filas = [[f["properties"].get(c) for c in columnas] + [json.dumps(f["geometry"])] for f in feats]
    cur.executemany(ins, filas)
    clave = "cod_manzana_2025" if tabla == "manzana" else "cod_barrio_2026"
    cur.execute(sql.SQL("CREATE INDEX ON {} ({})").format(nombre, sql.Identifier(clave)))
    if tabla == "manzana":
        cur.execute(sql.SQL("CREATE INDEX ON {} (cod_barrio_2026)").format(nombre))
    cur.execute(sql.SQL("CREATE INDEX ON {} USING gist (geom)").format(nombre))
    return len(filas)


def main() -> None:
    if not DIR.exists():
        sys.exit(f"No encuentro el corte en {DIR}")
    with esperar_base() as con:
        with con.cursor() as cur:
            cur.execute("CREATE EXTENSION IF NOT EXISTS postgis")
            roles(cur)
            for tabla, archivo in TABLAS[CANAL].items():
                n = cargar_tabla(cur, CANAL, tabla, DIR / archivo)
                print(f"{CANAL}.{tabla}: {n} filas", flush=True)
            pir = DIR / "piramide.csv"
            if pir.exists():
                import csv
                t = sql.Identifier(CANAL, "piramide")
                cur.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(t))
                cur.execute(sql.SQL("""CREATE TABLE {} (unidad text, escala text, vigencia int, sexo text,
                                       edad_desde int, edad_hasta int, personas double precision)""").format(t))
                with open(pir, encoding="utf-8") as f:
                    filas = [(r["unidad"], r["escala"], int(r["vigencia"]), r["sexo"], int(r["edad_desde"]), int(r["edad_hasta"]),
                              float(r["personas"]) if r["personas"] not in ("", "nan") else None) for r in csv.DictReader(f)]
                cur.executemany(sql.SQL("INSERT INTO {} VALUES (%s,%s,%s,%s,%s,%s,%s)").format(t), filas)
                cur.execute(sql.SQL("CREATE INDEX ON {} (unidad)").format(t))
                print(f"{CANAL}.piramide: {len(filas)} filas", flush=True)
            proc = DIR / "procedencia.json"
            if proc.exists():
                cur.execute(sql.SQL("CREATE TABLE IF NOT EXISTS {} (clave text PRIMARY KEY, valor jsonb)").format(sql.Identifier(CANAL, "metadatos")))
                cur.execute(sql.SQL("INSERT INTO {} VALUES ('procedencia', %s) ON CONFLICT (clave) DO UPDATE SET valor = EXCLUDED.valor").format(
                    sql.Identifier(CANAL, "metadatos")), (proc.read_text(encoding="utf-8"),))
            # permisos sobre las tablas recién creadas
            cur.execute("SELECT rolname FROM pg_roles WHERE rolname IN ('lector_publico','lector_interno')")
            for (rol,) in cur.fetchall():
                if CANAL == "publico" or rol == "lector_interno":
                    cur.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(sql.Identifier(CANAL), sql.Identifier(rol)))
        con.commit()
    print("carga terminada", flush=True)


if __name__ == "__main__":
    main()
