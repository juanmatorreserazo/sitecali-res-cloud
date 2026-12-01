"""Corte de datos del canal de SITECALI-Res para el Microproyecto 2.

Corre en el computador de JuanMa, no en la nube ni en la máquina nube. Lee la canónica y escribe dos cortes:

  publico/  ficha por barrio (342 unidades del decreto 2026) con la regla del piso de 300 personas.
            Cada columna de origen tiene que estar en un catálogo de ocho campos con sensibilidad
            «publico» o «abierto»; si no, no se escribe y se avisa. Este corte puede ir a AKS.
  interno/  ficha por manzana del MGN 2025 y ficha completa por barrio. Solo para el Minikube local
            (nube privada en sitio). Nunca va a AKS, al registro ACR ni a GitHub.

Nunca abre carpetas *_reservado, víctimas ni eventos, y rechaza cualquier columna «reservado».

Uso (PowerShell, desde C:\\SITECALI\\sitecali-res-cloud):
  python modulo3\\sitecali\\corte\\preparar_corte.py --esquema      # solo nombres de columnas, sin filas
  python modulo3\\sitecali\\corte\\preparar_corte.py                # escribe datos\\sitecali_corte\\

Requiere pandas, geopandas, pyarrow y shapely (los mismos de la canónica).
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

CANONICA_POR_OMISION = r"C:\Users\X1 Carbon\Documents\Doc_Lenovo_T14_01-11-2023\JuanMa\SITECALI-Res\02_canonica"
SALIDA_POR_OMISION = r"C:\SITECALI\sitecali-res-cloud\datos\sitecali_corte"

VIGENCIA = 2026          # población que se muestra
VIGENCIA_CENSO = 2018    # hogares y estructura del censo
PISO = 300               # piso de personas para desgloses e índices (decisión del 24-nov-2026, 18:52)
MIN_CONTEO = 5           # todo conteo publicado es 0 o al menos 5

PUBLICAS = {"publico", "abierto"}
INTERNAS = PUBLICAS | {"interno", "publicable con regla de divulgación", "publicable_con_regla_de_divulgacion"}
PROHIBIDO = ("_reservado", "victimas", "eventos")

# Tablas que usa el corte, con las columnas que lee de cada una.
TABLAS = {
    "barrio_geo": ("unidades/barrio_2026.parquet", ["cod_barrio_2026", "barrio_2026", "comuna_2026", "categoria", "area_ha", "geometry"]),
    "pob_barrio": ("poblacion/poblacion_r3_barrio_2026.parquet", ["tipo_unidad", "cod_barrio_2026", "barrio_2026", "categoria_2026", "comuna_2026", "vigencia", "pr_total", "pr_hogares", "p05", "p95", "area_ha", "densidad_hab_ha"]),
    "pob_comuna": ("poblacion/poblacion_r3_comuna_2026.parquet", None),
    "calor_barrio": ("calor/calor_barrio_2026.parquet", ["cod_barrio_2026", "anom_pond", "anom_media_manzanas", "frac_quinto_caliente", "pr_con_dato_calor"]),
    "dosel_barrio": ("dosel/dosel_barrio_2026.parquet", ["cod_barrio_2026", "pct_dosel_5m", "dosel_m2_hab", "pct_nube"]),
    "edad_sexo": ("poblacion/poblacion_edad_sexo_referencia.parquet", ["COD_DANE_A", "vigencia", "personas", "sexo", "edad_desde", "edad_hasta"]),
    "pob_2018": ("poblacion/poblacion_referencia.parquet", ["COD_DANE_A", "vigencia", "pr_total", "pr_hogares"]),
    "censo2018": ("censo/censo2018_manzana.parquet", ["COD_DANE_A", "mc_hogares"]),
    "dpa2026": ("territorio/manzana_dpa2026.parquet", ["COD_DANE_A", "cod_barrio_2026"]),
    # Marco 2025 (canal interno)
    "manzana_geo": ("unidades/manzana_2025.parquet", ["cod_manzana_2025", "cod_municipio", "area_m2", "geometry"]),
    "manzana_ter": ("territorio/manzana_2025_territorio.parquet", ["cod_manzana_2025", "cod_barrio_2026", "barrio_2026", "comuna_2026"]),
    "pob_manzana": ("poblacion/poblacion_referencia_intervalo_mgn2025.parquet", ["cod_manzana_2025", "vigencia", "pr_total", "p05", "p95"]),
    "calor_manzana": ("calor/calor_manzana_2025.parquet", ["cod_manzana_2025", "lst_anom_todas"]),
    "dosel_manzana": ("dosel/dosel_chmv2_manzana_2025.parquet", ["cod_manzana_2025", "frac_dosel_5m", "n_px_validos"]),
    "ipm2025": ("censo/ipm_manzana_cnpv2018_mgn2025.parquet", ["cod_manzana_2025", "ipm_pct", "pob_2018"]),
    "corresp": ("territorio/correspondencia_manzanas_2018_2025.parquet", ["cod_manzana_2018", "cod_manzana_2025", "peso"]),
    # Réplicas internas: solo para el intervalo de las unidades propias (se publica el percentil de la suma por unidad,
    # como hizo la carga c10.4 con los barrios); nunca se escriben.
    "replicas25": ("poblacion/poblacion_replicas_mgn2025.parquet", None),
}

# Unidades propias de SITECALI-Res (por ejemplo, Llano Verde aparte): una fila por manzana MGN 2025.
UNIDADES_PROPIAS = Path(__file__).with_name("unidades_propias.csv")
# Polígono de corte de cada unidad propia y el barrio del decreto del que sale (lo escribe unidad_desde_poligono.py).
POLIGONOS_PROPIOS = Path(__file__).with_name("unidades_propias_poligonos.geojson")


# ---------------------------------------------------------------------------------------------- catálogo
def leer_catalogos(canonica: Path) -> pd.DataFrame:
    filas = []
    for f in sorted(glob.glob(str(canonica / "catalogo_*.csv"))):
        cab = pd.read_csv(f, nrows=0, encoding="utf-8-sig")
        if len(cab.columns) != 8 or "sensibilidad" not in cab.columns:
            continue  # catálogos por archivo: no bastan para publicar
        c = pd.read_csv(f, encoding="utf-8-sig", dtype=str)
        c["catalogo"] = os.path.basename(f)
        filas.append(c)
    cat = pd.concat(filas, ignore_index=True)
    cat["archivo"] = cat["archivo"].str.replace("\\", "/", regex=False)
    cat["sensibilidad"] = cat["sensibilidad"].str.strip().str.lower()
    return cat


class Frontera:
    """Decide qué columna puede entrar a cada corte, según el catálogo."""

    ORDEN = ["publico", "abierto", "publicable con regla de divulgación", "publicable_con_regla_de_divulgacion", "interno", "reservado"]

    def __init__(self, cat: pd.DataFrame):
        self.cat = cat
        self.retenidas: list[dict] = []
        self.sin_catalogo_internas: list[str] = []

    def sensibilidad(self, archivo: str, columna: str) -> str | None:
        s = self.cat[(self.cat.archivo == archivo) & (self.cat.columna == columna)].sensibilidad.unique()
        if len(s) == 0:
            return None
        # si dos catálogos no coinciden, vale la más restrictiva
        return max(s, key=lambda v: self.ORDEN.index(v) if v in self.ORDEN else len(self.ORDEN))

    def permite(self, archivo: str, columnas: list[str], canal: str) -> bool:
        ok = True
        for col in columnas:
            if col == "geometry" and self.sensibilidad(archivo, col) is None:
                # geometrías de unidades públicas sin fila propia: se revisan por la tabla
                if any(self.cat.archivo == archivo):
                    continue
            s = self.sensibilidad(archivo, col)
            if s == "reservado":
                self.retenidas.append({"archivo": archivo, "columna": col, "canal": canal, "motivo": "reservado"})
                ok = False
            elif canal == "publico" and s not in PUBLICAS:
                self.retenidas.append({"archivo": archivo, "columna": col, "canal": canal, "motivo": s or "sin catálogo"})
                ok = False
            elif canal == "interno" and s is None:
                self.sin_catalogo_internas.append(f"{archivo}:{col}")
            elif canal == "interno" and s not in INTERNAS:
                self.retenidas.append({"archivo": archivo, "columna": col, "canal": canal, "motivo": s})
                ok = False
        return ok


# ---------------------------------------------------------------------------------------------- lectura
def ruta(canonica: Path, clave: str) -> tuple[str, Path]:
    rel = TABLAS[clave][0]
    if any(p in rel for p in PROHIBIDO):
        sys.exit(f"Ruta prohibida en el corte: {rel}")
    return rel, canonica / rel


def leer(canonica: Path, clave: str, columnas: list[str] | None = None, geo: bool = False):
    rel, p = ruta(canonica, clave)
    cols = columnas if columnas is not None else TABLAS[clave][1]
    if geo:
        import geopandas as gpd
        return gpd.read_parquet(p, columns=cols)
    return pd.read_parquet(p, columns=cols)


def esquema(canonica: Path) -> None:
    import pyarrow.parquet as pq
    print("Esquema de las tablas que usa el corte (solo nombres y tipos; no se leen filas).\n")
    for clave, (rel, _) in TABLAS.items():
        p = canonica / rel
        if not p.exists():
            print(f"[FALTA] {rel}")
            continue
        s = pq.read_schema(p)
        print(f"{rel}")
        for campo in s:
            print(f"    {campo.name}: {campo.type}")
    # valores de las categorías de sexo y edad: son etiquetas, no datos de personas
    t = pd.read_parquet(canonica / TABLAS["edad_sexo"][0], columns=["vigencia", "sexo", "edad_desde", "edad_hasta"])
    print("\nedad_sexo · vigencias:", sorted(t.vigencia.unique().tolist()))
    print("edad_sexo · sexo:", sorted(map(str, t.sexo.unique().tolist())))
    print("edad_sexo · grupos de edad:", sorted({(int(a), int(b)) for a, b in zip(t.edad_desde, t.edad_hasta) if pd.notna(a) and pd.notna(b)}))


# ---------------------------------------------------------------------------------------------- utilidades
def es_mujer(v) -> bool:
    s = str(v).strip().lower()
    return s in {"2", "m", "mujer", "mujeres", "f", "femenino"}


def es_hombre(v) -> bool:
    s = str(v).strip().lower()
    return s in {"1", "h", "hombre", "hombres", "masculino"}


def grupos_edad(t: pd.DataFrame) -> dict[str, pd.Series]:
    """Máscaras de los grupos que pide la ficha, con su etiqueta según la granularidad de los datos."""
    desde, hasta = t.edad_desde.astype(float), t.edad_hasta.astype(float).fillna(200)
    medio = (desde + hasta.clip(upper=100)) / 2
    jov = (medio >= 14) & (medio <= 28)
    return {
        "menores_15": hasta <= 14,
        "jovenes": jov,
        "mayores_60": desde >= 60,
        "mayores_65": desde >= 65,
    }, (int(desde[jov].min()), int(hasta[jov].max()))


def columna_ipm(df: pd.DataFrame) -> str:
    cands = [c for c in df.columns if "ipm" in c.lower() and pd.api.types.is_numeric_dtype(df[c])]
    if not cands:
        sys.exit(f"No encuentro la columna del IPM entre {list(df.columns)}; corre --esquema y avísale a Claude.")
    return cands[0]


def clave_manzana(df: pd.DataFrame) -> str:
    for c in ("cod_manzana_2025", "COD_DANE_A", "cod_manzana"):
        if c in df.columns:
            return c
    sys.exit(f"No encuentro la clave de manzana entre {list(df.columns)}")


def suprimir_conteo(x: pd.Series) -> pd.Series:
    x = x.round()
    return x.where((x == 0) | (x >= MIN_CONTEO))


def huella(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()[:16]


# ---------------------------------------------------------------------------------------------- piezas comunes
def factor_hogares(canonica: Path) -> pd.DataFrame:
    """Parte de la población de cada manzana 2018 que vive en hogares particulares, por año (pr_hogares / pr_total).

    La diferencia son los lugares especiales de alojamiento (LEA) ubicados por la canónica: la cárcel de Villahermosa
    en Prados de Oriente y los cuarteles de la Base Aérea y el Cantón Militar Pichincha. Su estructura (casi toda de
    hombres jóvenes) deforma la del barrio, así que sexo, edad y pirámide se calculan sobre la población en hogares
    (decisión de JuanMa, 29-nov-2026). El total y la densidad siguen siendo el total R3."""
    p = leer(canonica, "pob_2018")
    f = (p.pr_hogares / p.pr_total.where(p.pr_total > 0)).clip(0, 1).fillna(1.0)
    return pd.DataFrame({"COD_DANE_A": p.COD_DANE_A, "vigencia": p.vigencia.astype(int), "f_hogares": f})


def estructura_por_manzana_2018(canonica: Path) -> tuple[pd.DataFrame, tuple[int, int]]:
    """Personas 2026 en hogares por manzana 2018 en los grupos de la ficha (estructura R3 con márgenes del DANE).

    «personas» es la población en hogares; «personas_total» incluye los LEA, para sacar la parte en hogares de
    cualquier agregado (personas / personas_total)."""
    t = leer(canonica, "edad_sexo")
    t = t[t.vigencia == VIGENCIA].copy()
    if t.empty:
        sys.exit(f"edad_sexo no tiene la vigencia {VIGENCIA}")
    t["personas_total"] = t.personas
    fh = factor_hogares(canonica)
    t["vigencia"] = t.vigencia.astype(int)
    t = t.merge(fh, on=["COD_DANE_A", "vigencia"], how="left")
    sin = t.f_hogares.isna().mean()
    print(f"   estructura en hogares: {1 - sin:.1%} de las filas de edad y sexo con factor de hogares"
          f" (personas en hogares {(t.personas * t.f_hogares.fillna(1)).sum():,.0f} de {t.personas.sum():,.0f})")
    t["personas"] = t.personas * t.f_hogares.fillna(1.0)
    g, rango_jov = grupos_edad(t)
    t["mujeres"] = np.where(t.sexo.map(es_mujer), t.personas, 0.0)
    t["hombres"] = np.where(t.sexo.map(es_hombre), t.personas, 0.0)
    for k, m in g.items():
        t[k] = np.where(m, t.personas, 0.0)
    cols = ["personas", "personas_total", "mujeres", "hombres", *g.keys()]
    return t.groupby("COD_DANE_A")[cols].sum(), rango_jov


def hogares_por_manzana_2018(canonica: Path) -> pd.DataFrame:
    p = leer(canonica, "pob_2018")
    p = p[p.vigencia == VIGENCIA_CENSO].set_index("COD_DANE_A")[["pr_hogares"]]
    h = leer(canonica, "censo2018").set_index("COD_DANE_A")[["mc_hogares"]]
    return p.join(h, how="outer").fillna(0.0)


def ipm_por_manzana_2025(canonica: Path) -> pd.DataFrame:
    """IPM 2018 por manzana en el marco 2025, con la población 2018 que sirve de peso para agregarlo."""
    df = leer(canonica, "ipm2025")
    return df.set_index("cod_manzana_2025")[["ipm_pct", "pob_2018"]].astype(float)


def ipm_agregado(ipm: pd.DataFrame, asignacion: pd.Series) -> pd.Series:
    """Promedio del IPM ponderado por la población 2018, por la unidad que diga «asignacion» (manzana 2025 → unidad)."""
    j = ipm.join(asignacion.rename("unidad"), how="inner").dropna(subset=["ipm_pct", "pob_2018"])
    j["x"] = j.ipm_pct * j.pob_2018
    g = j.groupby("unidad")[["x", "pob_2018"]].sum()
    return g.x / g.pob_2018.replace(0, np.nan)


def a_geojson(gdf, propiedades: list[str], simplificar_m: float) -> dict:
    g = gdf.copy()
    if g.crs is None:
        g = g.set_crs(9377)
    g["geometry"] = g.geometry.simplify(simplificar_m, preserve_topology=True)
    g = g.to_crs(4326)
    g = g[propiedades + ["geometry"]]
    return json.loads(g.to_json(drop_id=True, to_wgs84=False))


def redondear(feat: dict, dec: int = 6) -> dict:
    def r(c):
        if isinstance(c, (list, tuple)):
            return [r(x) for x in c]
        return round(c, dec)
    for f in feat["features"]:
        f["geometry"]["coordinates"] = r(f["geometry"]["coordinates"])
        for k, v in list(f["properties"].items()):
            if isinstance(v, float) and (np.isnan(v) or np.isinf(v)):
                f["properties"][k] = None
    return feat


# ---------------------------------------------------------------------------------------------- fichas
def ficha_barrio(canonica: Path, fr: Frontera, canal: str, estr, rango_jov, hog, ipm18) -> pd.DataFrame:
    rel = lambda k: TABLAS[k][0]
    pob = leer(canonica, "pob_barrio")
    assert fr.permite(rel("pob_barrio"), TABLAS["pob_barrio"][1], canal)
    pob = pob[(pob.tipo_unidad == "barrio") & (pob.vigencia == VIGENCIA)].copy()

    out = pob[["cod_barrio_2026", "barrio_2026", "categoria_2026", "comuna_2026", "pr_total", "pr_hogares", "p05", "p95",
               "densidad_hab_ha", "area_ha"]].copy()
    out = out.rename(columns={"barrio_2026": "barrio", "categoria_2026": "categoria", "comuna_2026": "comuna",
                              "pr_total": "poblacion", "pr_hogares": "poblacion_hogares", "densidad_hab_ha": "densidad_hab_ha"})
    out["poblacion_hogares"] = out.poblacion_hogares.fillna(out.poblacion).clip(upper=out.poblacion)
    out["poblacion_lea"] = out.poblacion - out.poblacion_hogares
    out["es_sector"] = out.categoria.str.lower().eq("sector")

    if fr.permite(rel("calor_barrio"), TABLAS["calor_barrio"][1], canal):
        c = leer(canonica, "calor_barrio")[["cod_barrio_2026", "anom_pond", "anom_media_manzanas", "frac_quinto_caliente"]]
        out = out.merge(c, on="cod_barrio_2026", how="left")
        out["pct_quinto_caliente"] = out.pop("frac_quinto_caliente") * 100
        # donde casi no vive gente la anomalía ponderada queda vacía: se usa la media simple de sus manzanas
        out["calor_ponderado_por_poblacion"] = out.anom_pond.notna()
        out["calor_anomalia_c"] = out.pop("anom_pond").fillna(out.pop("anom_media_manzanas"))
    if fr.permite(rel("dosel_barrio"), TABLAS["dosel_barrio"][1], canal):
        d = leer(canonica, "dosel_barrio")[["cod_barrio_2026", "pct_dosel_5m", "dosel_m2_hab"]]
        out = out.merge(d, on="cod_barrio_2026", how="left")

    # estructura por sexo y edad: participaciones del marco 2018 aplicadas a la población R3 del barrio
    dpa = leer(canonica, "dpa2026").dropna(subset=["cod_barrio_2026"]).set_index("COD_DANE_A")["cod_barrio_2026"]
    if fr.permite(rel("edad_sexo"), TABLAS["edad_sexo"][1], canal) and fr.permite(rel("dpa2026"), TABLAS["dpa2026"][1], canal):
        e = estr.join(dpa, how="inner").groupby("cod_barrio_2026").sum()
        sh = e.div(e.personas.replace(0, np.nan), axis=0)
        sh = sh.reindex(out.cod_barrio_2026).reset_index(drop=True)
        base = out.poblacion_hogares.reset_index(drop=True)   # sexo y edad: población en hogares, sin LEA
        out["mujeres"] = (sh.mujeres * base).values
        out["hombres"] = (sh.hombres * base).values
        out["jovenes"] = (sh.jovenes * base).values
        out["personas_mayores"] = (sh.mayores_60 * base).values
        out["indice_envejecimiento"] = (e.mayores_65 / e.menores_15.replace(0, np.nan) * 100).reindex(out.cod_barrio_2026).values
    if fr.permite(rel("pob_2018"), TABLAS["pob_2018"][1], canal) and fr.permite(rel("censo2018"), TABLAS["censo2018"][1], canal):
        h = hog.join(dpa, how="inner").groupby("cod_barrio_2026").sum()
        out["tamano_hogar_2018"] = (h.pr_hogares / h.mc_hogares.replace(0, np.nan)).reindex(out.cod_barrio_2026).values
    if ipm18 is not None and fr.permite(TABLAS["ipm2025"][0], TABLAS["ipm2025"][1], canal):
        ter = leer(canonica, "manzana_ter").dropna(subset=["cod_barrio_2026"]).set_index("cod_manzana_2025")["cod_barrio_2026"]
        out["ipm_2018_pct"] = ipm_agregado(ipm18, ter).reindex(out.cod_barrio_2026).values

    out = aplicar_unidades_propias(canonica, out, estr, hog, ipm18, canal)

    # regla del piso: total con intervalo siempre; desgloses e índices de personas solo con 300 personas o más.
    # Las capas físicas (calor de superficie y % de dosel) describen territorio, no personas, y se muestran en todas
    # las unidades (decisión de JuanMa, 26-nov-2026, 22:52). Lo que se calcula por habitante sí queda bajo el piso.
    desgloses = [c for c in ["mujeres", "hombres", "jovenes", "personas_mayores", "indice_envejecimiento", "tamano_hogar_2018",
                             "ipm_2018_pct", "pct_quinto_caliente", "dosel_m2_hab"] if c in out.columns]
    # las personas en LEA (cárcel, cuarteles) se muestran siempre: es un conteo institucional, no un atributo de personas,
    # y explica por qué una unidad con más de 300 personas puede quedar bajo el piso (Sector Base Aérea: 915, 255 en hogares)
    out["bajo_piso_300"] = out.poblacion_hogares.fillna(out.poblacion) < PISO   # el piso mira la población que se desglosa
    if canal == "publico":
        out.loc[out.bajo_piso_300, desgloses] = np.nan
        for c in ["mujeres", "hombres", "jovenes", "personas_mayores", "poblacion_lea", "poblacion_hogares"]:
            if c in out.columns:
                out[c] = suprimir_conteo(out[c])
    for c in ["poblacion", "p05", "p95", "mujeres", "hombres", "jovenes", "personas_mayores", "poblacion_lea", "poblacion_hogares"]:
        if c in out.columns:
            out[c] = out[c].round()
    return out


def ficha_manzana(canonica: Path, fr: Frontera, estr, hog, rango_jov):
    import geopandas as gpd
    canal = "interno"
    rel = lambda k: TABLAS[k][0]
    for k in ["manzana_geo", "manzana_ter", "pob_manzana", "calor_manzana", "dosel_manzana", "corresp"]:
        if not fr.permite(rel(k), TABLAS[k][1], canal):
            sys.exit(f"El canal interno no puede leer {rel(k)}; revisa el catálogo")

    ter = leer(canonica, "manzana_ter")
    ter = ter.dropna(subset=["cod_barrio_2026"])   # solo manzanas con barrio 2026 de Cali
    geo = leer(canonica, "manzana_geo", geo=True)
    geo = geo.merge(ter, on="cod_manzana_2025", how="inner")

    pob = leer(canonica, "pob_manzana")
    pob = pob[pob.vigencia == VIGENCIA].drop(columns="vigencia")
    m = geo.merge(pob, on="cod_manzana_2025", how="left")
    m["densidad_hab_ha"] = m.pr_total / (m.area_m2 / 10_000)
    m = m.merge(leer(canonica, "calor_manzana"), on="cod_manzana_2025", how="left")
    d = leer(canonica, "dosel_manzana")
    d["pct_dosel_5m"] = np.where(d.n_px_validos > 0, d.frac_dosel_5m * 100, np.nan)
    m = m.merge(d[["cod_manzana_2025", "pct_dosel_5m"]], on="cod_manzana_2025", how="left")

    # traslado del marco 2018 al 2025 con los pesos de la correspondencia
    cr = leer(canonica, "corresp")
    def trasladar(tabla: pd.DataFrame) -> pd.DataFrame:
        j = cr.merge(tabla, left_on="cod_manzana_2018", right_index=True, how="inner")
        cols = list(tabla.columns)
        j[cols] = j[cols].multiply(j.peso, axis=0)
        return j.groupby("cod_manzana_2025")[cols].sum()
    e25 = trasladar(estr)
    sh = e25.div(e25.personas.replace(0, np.nan), axis=0)
    sh["frac_hogares"] = e25.personas / e25.personas_total.replace(0, np.nan)
    m = m.merge(sh.add_prefix("sh_"), left_on="cod_manzana_2025", right_index=True, how="left")
    m["poblacion_hogares"] = (m.pr_total * m.sh_frac_hogares.fillna(1.0)).round()
    m["poblacion_lea"] = m.pr_total.round() - m.poblacion_hogares
    m["mujeres"] = (m.sh_mujeres * m.poblacion_hogares).round()
    m["hombres"] = (m.sh_hombres * m.poblacion_hogares).round()
    m["jovenes"] = (m.sh_jovenes * m.poblacion_hogares).round()
    m["personas_mayores"] = (m.sh_mayores_60 * m.poblacion_hogares).round()
    m = m.drop(columns=[c for c in m.columns if c.startswith("sh_")])
    h25 = trasladar(hog)
    m = m.merge((h25.pr_hogares / h25.mc_hogares.replace(0, np.nan)).rename("tamano_hogar_2018"),
                left_on="cod_manzana_2025", right_index=True, how="left")

    fr.permite(TABLAS["ipm2025"][0], TABLAS["ipm2025"][1], canal)
    m = m.merge(ipm_por_manzana_2025(canonica).ipm_pct.rename("ipm_2018_pct"), left_on="cod_manzana_2025", right_index=True, how="left")

    m = m.rename(columns={"pr_total": "poblacion", "barrio_2026": "barrio", "comuna_2026": "comuna", "lst_anom_todas": "calor_anomalia_c"})
    for c in ["poblacion", "p05", "p95"]:
        m[c] = m[c].round()
    # unidad que muestra el visor: la unidad propia si la manzana está en una (Llano Verde), si no el barrio del decreto
    u = leer_unidades_propias()
    m["unidad"] = m.cod_barrio_2026
    if u is not None:
        mapa = u.set_index("cod_manzana_2025").unidad_id
        m.loc[m.cod_manzana_2025.isin(mapa.index), "unidad"] = m.cod_manzana_2025.map(mapa)
    props = ["cod_manzana_2025", "unidad", "cod_barrio_2026", "barrio", "comuna", "poblacion", "poblacion_hogares", "poblacion_lea",
             "p05", "p95", "densidad_hab_ha",
             "mujeres", "hombres", "jovenes", "personas_mayores", "tamano_hogar_2018", "ipm_2018_pct",
             "calor_anomalia_c", "pct_dosel_5m"]
    return gpd.GeoDataFrame(m, geometry="geometry", crs=geo.crs), props


# ---------------------------------------------------------------------------------------------- unidades propias
def leer_unidades_propias() -> pd.DataFrame | None:
    if not UNIDADES_PROPIAS.exists():
        return None
    u = pd.read_csv(UNIDADES_PROPIAS, dtype=str, comment="#").dropna(subset=["cod_manzana_2025"])
    return u if len(u) else None


def replicas_por_manzana(canonica: Path, manzanas: set[str]) -> pd.DataFrame:
    """Matriz manzana × réplica de la vigencia, en formato largo o ancho según venga el archivo."""
    import pyarrow.parquet as pq
    p = ruta(canonica, "replicas25")[1]
    cols = [c.name for c in pq.read_schema(p)]
    k = "cod_manzana_2025" if "cod_manzana_2025" in cols else clave_manzana(pd.DataFrame(columns=cols))
    filtros = [(k, "in", list(manzanas))] + ([("vigencia", "=", VIGENCIA)] if "vigencia" in cols else [])
    df = pd.read_parquet(p, filters=filtros)
    if "replica" in df.columns:                      # largo: manzana, vigencia, replica, valor
        val = [c for c in df.columns if c not in (k, "vigencia", "replica")][0]
        return df.pivot_table(index=k, columns="replica", values=val, aggfunc="sum")
    rep = [c for c in df.columns if c not in (k, "vigencia", "pr_total") and pd.api.types.is_numeric_dtype(df[c])]
    return df.set_index(k)[rep]


def aplicar_unidades_propias(canonica: Path, out: pd.DataFrame, estr, hog, ipm18, canal: str) -> pd.DataFrame:
    u = leer_unidades_propias()
    if u is None:
        return out
    ter = leer(canonica, "manzana_ter")[["cod_manzana_2025", "cod_barrio_2026"]]
    pob = leer(canonica, "pob_manzana")
    pob = pob[pob.vigencia == VIGENCIA][["cod_manzana_2025", "pr_total"]]
    area = leer(canonica, "manzana_geo", columnas=["cod_manzana_2025", "area_m2"])
    m = ter.merge(pob, on="cod_manzana_2025", how="left").merge(area, on="cod_manzana_2025", how="left")
    m["unidad"] = m.cod_barrio_2026
    mapa = u.set_index("cod_manzana_2025")
    m.loc[m.cod_manzana_2025.isin(mapa.index), "unidad"] = m.cod_manzana_2025.map(mapa.unidad_id)
    afectados = set(m[m.cod_manzana_2025.isin(mapa.index)].cod_barrio_2026.dropna())
    recalc = afectados | set(mapa.unidad_id)
    sub = m[m.unidad.isin(recalc)]
    rep = replicas_por_manzana(canonica, set(sub.cod_manzana_2025))
    suma_rep = rep.join(sub.set_index("cod_manzana_2025")["unidad"], how="inner").groupby("unidad").sum()
    q = pd.DataFrame({"p05": suma_rep.quantile(0.05, axis=1), "p95": suma_rep.quantile(0.95, axis=1)})
    tot = sub.groupby("unidad").agg(poblacion=("pr_total", "sum"), area_m2=("area_m2", "sum"))

    # filas nuevas para las unidades propias
    # área: la del polígono recortado (área bruta, como la de los barrios del decreto); si no hay, la de sus manzanas
    geo_u = poligonos_unidades(canonica)
    area_u = {uid: g.area for uid, (g, _) in geo_u.items()}
    tot["area_m2"] = [area_u.get(i, a) if i in area_u else a for i, a in zip(tot.index, tot.area_m2)]
    nuevas = []
    for uid, g in u.groupby("unidad_id"):
        nuevas.append({"cod_barrio_2026": uid, "barrio": g.unidad.iloc[0], "categoria": "Unidad propia SITECALI-Res",
                       "comuna": g.comuna.iloc[0] if "comuna" in g else None, "es_sector": False,
                       "area_ha": tot.area_m2.get(uid, np.nan) / 10_000})
    out = pd.concat([out, pd.DataFrame(nuevas)], ignore_index=True)
    # en los barrios afectados el área se descuenta de la del decreto
    for b in afectados:
        quita = sum(tot.area_m2.get(uid, 0) for uid in mapa[mapa.index.isin(m[m.cod_barrio_2026 == b].cod_manzana_2025)].unidad_id.unique())
        out.loc[out.cod_barrio_2026 == b, "area_ha"] -= quita / 10_000
    idx = out.cod_barrio_2026.isin(recalc)
    out.loc[idx, "poblacion"] = out.loc[idx, "cod_barrio_2026"].map(tot.poblacion)
    out.loc[idx, "p05"] = out.loc[idx, "cod_barrio_2026"].map(q.p05)
    out.loc[idx, "p95"] = out.loc[idx, "cod_barrio_2026"].map(q.p95)
    out.loc[idx, "densidad_hab_ha"] = out.loc[idx, "poblacion"] / out.loc[idx, "area_ha"]
    out["unidad_propia"] = out.categoria.eq("Unidad propia SITECALI-Res")
    # el resto de indicadores de las unidades recalculadas se rehace desde la manzana
    calor = leer(canonica, "calor_manzana")
    d = leer(canonica, "dosel_manzana")
    mm = sub.merge(calor, on="cod_manzana_2025", how="left").merge(d, on="cod_manzana_2025", how="left")
    w = mm.pr_total.where(mm.lst_anom_todas.notna())
    out.loc[idx, "calor_anomalia_c"] = out.loc[idx, "cod_barrio_2026"].map(
        (mm.lst_anom_todas * w).groupby(mm.unidad).sum() / w.groupby(mm.unidad).sum())
    if "pct_quinto_caliente" in out.columns:
        cal = mm.pr_total.where(mm.lst_anom_todas >= 3.65, 0)
        out.loc[idx, "pct_quinto_caliente"] = out.loc[idx, "cod_barrio_2026"].map(
            cal.groupby(mm.unidad).sum() / w.groupby(mm.unidad).sum() * 100)
    a = mm.area_m2.where(mm.n_px_validos > 0)
    out.loc[idx, "pct_dosel_5m"] = out.loc[idx, "cod_barrio_2026"].map(
        (mm.frac_dosel_5m * a).groupby(mm.unidad).sum() / a.groupby(mm.unidad).sum() * 100)
    if "dosel_m2_hab" in out.columns:
        out.loc[idx, "dosel_m2_hab"] = np.nan   # la base lo calcula con la población 2019 y la malla de 20 m; no se rehace aquí
    # estructura y hogares, trasladados del marco 2018
    cr = leer(canonica, "corresp")
    def trasladar(tabla):
        j = cr.merge(tabla, left_on="cod_manzana_2018", right_index=True, how="inner")
        cols = list(tabla.columns)
        j[cols] = j[cols].multiply(j.peso, axis=0)
        return j.groupby("cod_manzana_2025")[cols].sum()
    e = trasladar(estr).join(sub.set_index("cod_manzana_2025")["unidad"], how="inner").groupby("unidad").sum()
    sh = e.div(e.personas.replace(0, np.nan), axis=0)
    cods = out.loc[idx, "cod_barrio_2026"]
    frac = cods.map(e.personas / e.personas_total.replace(0, np.nan)).fillna(1.0).values
    out.loc[idx, "poblacion_hogares"] = out.loc[idx, "poblacion"].values * frac
    out.loc[idx, "poblacion_lea"] = out.loc[idx, "poblacion"].values - out.loc[idx, "poblacion_hogares"].values
    base = out.loc[idx, "poblacion_hogares"].values
    for col, src in [("mujeres", "mujeres"), ("hombres", "hombres"), ("jovenes", "jovenes"), ("personas_mayores", "mayores_60")]:
        if col in out.columns:
            out.loc[idx, col] = cods.map(sh[src]).values * base
    if "indice_envejecimiento" in out.columns:
        out.loc[idx, "indice_envejecimiento"] = cods.map(e.mayores_65 / e.menores_15.replace(0, np.nan) * 100)
    if "tamano_hogar_2018" in out.columns:
        h = trasladar(hog).join(sub.set_index("cod_manzana_2025")["unidad"], how="inner").groupby("unidad").sum()
        out.loc[idx, "tamano_hogar_2018"] = cods.map(h.pr_hogares / h.mc_hogares.replace(0, np.nan))
    if "ipm_2018_pct" in out.columns and ipm18 is not None:
        out.loc[idx, "ipm_2018_pct"] = cods.map(ipm_agregado(ipm18, sub.set_index("cod_manzana_2025")["unidad"]))
    print(f"   unidades propias: {', '.join(u.unidad.unique())}; recalculadas {len(recalc)} unidades desde la manzana")
    return out


def poligonos_unidades(canonica: Path, crs=None) -> dict:
    """Geometría de cada unidad propia. Si hay polígono de corte, es el barrio de origen recortado por ese polígono:
    los bordes exteriores (perímetro urbano, límite de comuna) son los del decreto y el único corte propio es
    el que la separa del resto del barrio. Si no hay polígono, es la unión de sus manzanas."""
    import geopandas as gpd
    u = leer_unidades_propias()
    if u is None:
        return {}
    barrios = leer(canonica, "barrio_geo", columnas=["cod_barrio_2026", "geometry"], geo=True)
    crs = crs or barrios.crs
    barrios = barrios.to_crs(crs).set_index("cod_barrio_2026").geometry
    salida = {}
    pol = gpd.read_file(POLIGONOS_PROPIOS) if POLIGONOS_PROPIOS.exists() else None
    for uid in u.unidad_id.unique():
        fila = pol[pol.unidad_id == uid] if pol is not None else []
        if len(fila) and fila.barrio_origen.iloc[0] in barrios.index:
            corte = fila.set_crs(4326, allow_override=fila.crs is None).to_crs(crs).geometry.union_all()
            salida[uid] = (barrios[fila.barrio_origen.iloc[0]].intersection(corte), fila.barrio_origen.iloc[0])
        else:
            mz = leer(canonica, "manzana_geo", columnas=["cod_manzana_2025", "geometry"], geo=True).to_crs(crs)
            g = mz[mz.cod_manzana_2025.isin(set(u[u.unidad_id == uid].cod_manzana_2025))].union_all().buffer(0.5).buffer(-0.5)
            salida[uid] = (g, None)
    return salida


def geometria_unidades(canonica: Path, geo):
    """Agrega las unidades propias y las descuenta de la geometría del barrio del decreto."""
    import geopandas as gpd
    props = poligonos_unidades(canonica, geo.crs)
    if not props:
        return geo
    geo = geo.copy()
    for uid, (g, _) in props.items():
        geo["geometry"] = geo.geometry.difference(g)
        geo = pd.concat([geo, gpd.GeoDataFrame({"cod_barrio_2026": [uid]}, geometry=[g], crs=geo.crs)], ignore_index=True)
    return gpd.GeoDataFrame(geo, geometry="geometry", crs=geo.crs)


# ---------------------------------------------------------------------------------------------- pirámides
VIGENCIAS_PIRAMIDE = (2018, VIGENCIA)


def piramides(canonica: Path, fb: pd.DataFrame, canal: str) -> pd.DataFrame:
    """Pirámide por sexo y grupos de cinco años, por unidad (barrio o unidad propia), comuna y ciudad, para 2018 y 2026.

    La estructura es la de R3 por manzana (marco 2018), escalada al total R3 de cada unidad y año, para que la
    pirámide sume lo mismo que la ficha. Las unidades propias y el barrio del que salen se arman desde sus manzanas
    2025 con la correspondencia. En el canal público: sin pirámide bajo el piso de 300 personas y barras de 1 a 4
    personas suprimidas (se muestran como «menos de 5»)."""
    t = leer(canonica, "edad_sexo")
    t = t[t.vigencia.isin(VIGENCIAS_PIRAMIDE)].copy()
    t["sexo"] = np.where(t.sexo.map(es_mujer), "mujer", np.where(t.sexo.map(es_hombre), "hombre", "otro"))
    t = t[t.sexo != "otro"]
    t["edad_hasta"] = t.edad_hasta.fillna(-1)
    claves = ["vigencia", "sexo", "edad_desde", "edad_hasta"]
    t["vigencia"] = t.vigencia.astype(int)
    t = t.merge(factor_hogares(canonica), on=["COD_DANE_A", "vigencia"], how="left")
    t["personas_tot"] = t.personas
    t["personas"] = t.personas * t.f_hogares.fillna(1.0)   # población en hogares (sin LEA)
    V = ["personas", "personas_tot"]
    g18 = t.groupby(["COD_DANE_A", *claves], as_index=False)[V].sum()

    # unidad de cada manzana 2018: el barrio del decreto, salvo en las unidades recalculadas desde la manzana 2025
    dpa = leer(canonica, "dpa2026").dropna(subset=["cod_barrio_2026"])[["COD_DANE_A", "cod_barrio_2026"]]
    por_barrio = g18.merge(dpa, on="COD_DANE_A").groupby(["cod_barrio_2026", *claves], as_index=False)[V].sum()
    u = leer_unidades_propias()
    totales = {}
    if u is not None:
        ter = leer(canonica, "manzana_ter")[["cod_manzana_2025", "cod_barrio_2026"]]
        mapa = u.set_index("cod_manzana_2025").unidad_id
        ter["unidad"] = ter.cod_barrio_2026
        ter.loc[ter.cod_manzana_2025.isin(mapa.index), "unidad"] = ter.cod_manzana_2025.map(mapa)
        afectados = set(ter[ter.cod_manzana_2025.isin(mapa.index)].cod_barrio_2026.dropna())
        recalc = afectados | set(mapa.unique())
        sub = ter[ter.unidad.isin(recalc)]
        cr = leer(canonica, "corresp")
        cr = cr[cr.cod_manzana_2025.isin(set(sub.cod_manzana_2025))].merge(sub[["cod_manzana_2025", "unidad"]], on="cod_manzana_2025")
        j = g18.merge(cr, left_on="COD_DANE_A", right_on="cod_manzana_2018")
        j[V] = j[V].multiply(j.peso, axis=0)
        propias = j.groupby(["unidad", *claves], as_index=False)[V].sum().rename(columns={"unidad": "cod_barrio_2026"})
        por_barrio = pd.concat([por_barrio[~por_barrio.cod_barrio_2026.isin(recalc)], propias], ignore_index=True)
        pm = leer(canonica, "pob_manzana")
        pm = pm[pm.vigencia.isin(VIGENCIAS_PIRAMIDE)].merge(sub, on="cod_manzana_2025")
        for (un, v), x in pm.groupby(["unidad", "vigencia"]):
            totales[(un, int(v))] = x.pr_total.sum()
    # totales R3 por unidad y año, para escalar
    pb = leer(canonica, "pob_barrio")
    pb = pb[(pb.tipo_unidad == "barrio") & pb.vigencia.isin(VIGENCIAS_PIRAMIDE)]
    for cod, v, tot in zip(pb.cod_barrio_2026, pb.vigencia, pb.pr_total):
        totales.setdefault((cod, int(v)), tot)
    # se escala con la suma total (con LEA) para que la parte en hogares quede en su proporción del total R3
    suma = por_barrio.groupby(["cod_barrio_2026", "vigencia"]).personas_tot.transform("sum")
    por_barrio["personas"] = por_barrio.personas / suma.replace(0, np.nan) * [
        totales.get((c, int(v)), np.nan) for c, v in zip(por_barrio.cod_barrio_2026, por_barrio.vigencia)]

    comuna = fb.set_index("cod_barrio_2026").comuna
    por_barrio["comuna"] = por_barrio.cod_barrio_2026.map(comuna)
    por_comuna = por_barrio.dropna(subset=["comuna"]).groupby(["comuna", *claves], as_index=False).personas.sum()
    por_comuna["cod_barrio_2026"] = "comuna-" + por_comuna.comuna.astype(str)
    ciudad = por_barrio.groupby(claves, as_index=False).personas.sum()
    ciudad["cod_barrio_2026"] = "ciudad"
    out = pd.concat([por_barrio.assign(escala="barrio"), por_comuna.assign(escala="comuna"), ciudad.assign(escala="ciudad")],
                    ignore_index=True)[["cod_barrio_2026", "escala", *claves, "personas"]]
    out = out.rename(columns={"cod_barrio_2026": "unidad"})
    out["personas"] = out.personas.round()
    if canal == "publico":
        bajo = set(fb[fb.bajo_piso_300].cod_barrio_2026)
        out = out[~out.unidad.isin(bajo)]
        out["personas"] = suprimir_conteo(out.personas)
    out["edad_hasta"] = out.edad_hasta.astype(int)
    out["edad_desde"] = out.edad_desde.astype(int)
    return out.sort_values(["unidad", "vigencia", "sexo", "edad_desde"])


# ---------------------------------------------------------------------------------------------- principal
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--canonica", default=CANONICA_POR_OMISION)
    ap.add_argument("--salida", default=SALIDA_POR_OMISION)
    ap.add_argument("--esquema", action="store_true", help="solo imprime nombres y tipos de columnas")
    ap.add_argument("--sin-interno", action="store_true", help="escribe solo el corte público")
    a = ap.parse_args()
    canonica, salida = Path(a.canonica), Path(a.salida)
    if not (canonica / "LEEME.md").exists():
        sys.exit(f"No encuentro la canónica en {canonica}")
    if a.esquema:
        esquema(canonica)
        return

    import geopandas as gpd
    cat = leer_catalogos(canonica)
    fr = Frontera(cat)
    print(f"Catálogos de ocho campos leídos: {cat.catalogo.nunique()} ({len(cat)} filas)")

    estr, rango_jov = estructura_por_manzana_2018(canonica)
    hog = hogares_por_manzana_2018(canonica)
    try:
        ipm18 = ipm_por_manzana_2025(canonica)
    except FileNotFoundError:
        ipm18 = None

    geo = leer(canonica, "barrio_geo", geo=True)
    assert fr.permite(TABLAS["barrio_geo"][0], ["cod_barrio_2026", "barrio_2026", "comuna_2026", "categoria", "area_ha"], "publico")
    geo = geometria_unidades(canonica, geo[["cod_barrio_2026", "geometry"]])

    definiciones = {
        "vigencia": VIGENCIA,
        "poblacion": "Población de referencia R3 (canónica c10.4), con intervalo de 90 % de 200 réplicas (p05 y p95).",
        "jovenes": f"Jóvenes de 14 a 28 años (Ley 1622 de 2013), aproximados con los grupos de edad de {rango_jov[0]} a {rango_jov[1]} años.",
        "personas_mayores": "Personas de 60 años y más (Ley 1251 de 2008).",
        "indice_envejecimiento": "Personas de 65 años y más por cada 100 menores de 15.",
        "estructura": f"Sexo y edad: participación de la estructura R3 por manzana del marco 2018 (ajuste proporcional con márgenes del DANE), aplicada a la población R3 {VIGENCIA} en hogares particulares; los porcentajes son sobre esa población.",
        "lea": "Personas en lugares especiales de alojamiento (la cárcel de Villahermosa en Prados de Oriente; los cuarteles de la Base Aérea y del Cantón Militar Pichincha). Cuentan en el total y en la densidad; sexo, edad, pirámide e índices se calculan sin ellas, sobre la población en hogares, porque su estructura deformaría la del barrio.",
        "tamano_hogar_2018": "Personas en hogares sobre hogares particulares del CNPV 2018.",
        "ipm_2018_pct": "Porcentaje de personas en pobreza multidimensional, CNPV 2018, tomado por manzana en el marco MGN 2025 y agregado ponderando por la población 2018 de cada manzana. Aproximación; no reemplaza el IPM oficial.",
        "calor_anomalia_c": "Anomalía de temperatura de superficie 2019–2026 hacia las 10:30, ponderada por población (°C); no es temperatura del aire.",
        "pct_dosel_5m": "Porcentaje del área visible con dosel de 5 m o más (CHMv2, imágenes 2013–2019).",
        "unidades_propias": "Unidades que SITECALI-Res separa del decreto de barrios de 2026 por decisión propia, como Llano Verde (comuna 15), que el decreto incluye en El Morichal. Su población e intervalo salen de las réplicas de sus manzanas y se descuentan del barrio del decreto.",
        "piramide": f"Pirámide por sexo y grupos de cinco años, {VIGENCIAS_PIRAMIDE[0]} y {VIGENCIAS_PIRAMIDE[1]}: estructura R3 por manzana de la población en hogares (sin lugares especiales de alojamiento), escalada a la población R3 en hogares de cada unidad. Estimación, no conteo censal. En lo público no se muestra bajo el piso de 300 personas y las barras de 1 a 4 personas aparecen como «menos de 5».",
        "regla_publica": f"Total e intervalo siempre; desgloses e índices de personas solo con {PISO} personas o más; conteos 0 o ≥{MIN_CONTEO}; sectores marcados. Calor de superficie y dosel, que describen territorio, se muestran en todas las unidades.",
    }

    for canal in (["publico"] if a.sin_interno else ["publico", "interno"]):
        d = salida / canal
        d.mkdir(parents=True, exist_ok=True)
        fb = ficha_barrio(canonica, fr, canal, estr, rango_jov, hog, ipm18)
        gb = gpd.GeoDataFrame(fb.merge(geo, on="cod_barrio_2026", how="left"), geometry="geometry", crs=geo.crs)
        props = [c for c in fb.columns]
        gj = redondear(a_geojson(gb, props, simplificar_m=3.0))
        (d / "barrios.geojson").write_text(json.dumps(gj, ensure_ascii=False), encoding="utf-8")
        fb.to_csv(d / "ficha_barrio.csv", index=False, encoding="utf-8")
        pir = piramides(canonica, fb, canal)
        pir.to_csv(d / "piramide.csv", index=False, encoding="utf-8")
        print(f"   pirámides: {pir.unidad.nunique()} unidades (barrio, comuna y ciudad), vigencias {', '.join(map(str, VIGENCIAS_PIRAMIDE))}")
        resumen = {"canal": canal, "barrios": int(len(fb)), "bajo_piso_300": int(fb.bajo_piso_300.sum()),
                   "sectores": int(fb.es_sector.sum()), "columnas": props}
        if canal == "interno":
            gm, pm = ficha_manzana(canonica, fr, estr, hog, rango_jov)
            gjm = redondear(a_geojson(gm, pm, simplificar_m=1.0))
            (d / "manzanas.geojson").write_text(json.dumps(gjm, ensure_ascii=False), encoding="utf-8")
            resumen["manzanas"] = int(len(gm))
        proc = {"generado": dt.datetime.now().isoformat(timespec="seconds"), "programa": "modulo3/sitecali/corte/preparar_corte.py",
                "canonica": str(canonica), "definiciones": definiciones, "resumen": resumen,
                "retenidas": [r for r in fr.retenidas if r["canal"] == canal],
                "sin_catalogo_usadas": sorted(set(fr.sin_catalogo_internas)) if canal == "interno" else [],
                "fuentes": {TABLAS[k][0]: huella(canonica / TABLAS[k][0]) for k in TABLAS if (canonica / TABLAS[k][0]).exists()}}
        (d / "procedencia.json").write_text(json.dumps(proc, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n[{canal}] {resumen['barrios']} barrios ({resumen['bajo_piso_300']} bajo el piso de {PISO}, {resumen['sectores']} sectores)"
              + (f", {resumen.get('manzanas')} manzanas" if canal == "interno" else ""))
        print(f"   columnas: {', '.join(props)}")
        for r in proc["retenidas"]:
            print(f"   RETENIDA {r['archivo']}:{r['columna']} ({r['motivo']})")
        for s in proc["sin_catalogo_usadas"]:
            print(f"   SIN CATÁLOGO (solo interno) {s}")
        print(f"   escrito en {d}")

    # resumen de control que se puede compartir: solo totales de ciudad
    fb = pd.read_csv(salida / "publico" / "ficha_barrio.csv")
    print(f"\nControl: población {VIGENCIA} en barrios = {fb.poblacion.sum():,.0f}")
    lea = fb[fb.poblacion_lea.fillna(0) > 0].sort_values("poblacion_lea", ascending=False)
    print(f"Control: personas en lugares especiales de alojamiento = {lea.poblacion_lea.sum():,.0f} en {len(lea)} unidades"
          + "".join(f"\n   {r.barrio}: {r.poblacion_lea:,.0f} de {r.poblacion:,.0f}" for r in lea.head(6).itertuples()))


if __name__ == "__main__":
    main()
