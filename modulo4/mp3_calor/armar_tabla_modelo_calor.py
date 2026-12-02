"""Microproyecto 3 · Arma la tabla del modelo de calor por manzana, solo con variables físicas y públicas.

Uso: python -I armar_tabla_modelo_calor.py <carpeta 02_canonica> <carpeta de salida>

Lee cuatro tablas de la canónica marcadas «publico» en sus catálogos:
  calor/calor_manzana_2025.parquet          variable a explicar (anomalía de temperatura de superficie)
  dosel/dosel_chmv2_manzana_2025.parquet    cobertura y altura de los árboles
  ciudad/medidas_manzana_2025.parquet       construcción, forma, relieve, agua, espacio público, ubicación
  territorio/manzana_2025_territorio.parquet barrio y comuna (para validar por bloques y agregar por barrio)
  calor/calor_celdas_100m.parquet           vegetación de la celda de 100 m donde cae la manzana (versión 2 de la tabla)
  unidades/manzana_2025.parquet             geometría, solo para ubicar cada manzana en su celda

De medidas_manzana_2025 se leen SOLO las columnas físicas de la lista de abajo; la densidad de población,
los indicadores por habitante, los escolares y los de transporte no se abren. No entra población ni IPM.

Escribe en la carpeta de salida:
  tabla_modelo_calor_manzana_v2.parquet   la tabla que, si Juan Manuel la aprueba, sube a Azure ML
  resumen_tabla_modelo_calor_v2.txt       solo agregados: filas, cruces, vacíos, rangos y correlaciones

Versión 2 (2-dic-2026): agrega la vegetación de la celda de 100 m que contiene el punto interior de la manzana
(NDVI y fracción verde de Sentinel-2 2022-2026, copa del censo arbóreo del DAGMA). La prueba de escala mostró que,
en el valle plano, esa vegetación se asocia con el calor mucho más que el dosel medido dentro de la manzana.
"""
import sys, pathlib, datetime
import numpy as np, pandas as pd, geopandas as gpd

CAN = pathlib.Path(sys.argv[1]); OUT = pathlib.Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)

OBJETIVO = ["lst_anom_todas", "lst_anom_seca"]
DOSEL = ["frac_dosel_2m", "frac_dosel_5m", "h_media_m", "frac_nube"]
MEDIDAS = {  # columna: qué mide
    "esp5_area_ha": "área de la manzana (ha)",
    "esp5_compacidad": "compacidad de la forma (Polsby-Popper)",
    "esp5_far_constr": "índice de construcción, catastro 2023",
    "esp5_elev_m": "altitud media (m)",
    "esp5_pend_media_pct": "pendiente media (%)",
    "agu_dist_cuerpo_agua_m": "distancia al río, humedal o canal más cercano (m)",
    "agu_dist_rio_m": "distancia al río más cercano (m)",
    "epe_m2_300m": "espacio público efectivo a 300 m (m²)",
    "dist_epe_m": "distancia al espacio público efectivo más cercano (m)",
    "buf300_frac_vacio": "fracción del círculo de 300 m en manzanas no residenciales",
    "buf300_frac_manzanas": "fracción del círculo de 300 m cubierta por manzanas",
    "dist_centro_m": "distancia a la plaza de Caycedo (m)",
    "dist_via_arteria_m": "distancia a la vía arteria más cercana (m)",
    "e3m_tipo_vivienda": "casas, apartamentos o mixto (catastro 2023)",
}
TERR = ["cod_barrio_2026", "barrio_2026", "comuna_2026", "clase"]
VEG = {"ndvi_celda": "ndvi", "veg_frac_celda": "veg_frac", "copa_m2_celda": "copa_m2"}

lineas = []
def p(t=""):
    print(t); lineas.append(t)

def norm(s):
    return s.astype("string").str.strip()

calor = pd.read_parquet(CAN / "calor/calor_manzana_2025.parquet", columns=["cod_manzana_2025"] + OBJETIVO)
dosel = pd.read_parquet(CAN / "dosel/dosel_chmv2_manzana_2025.parquet", columns=["cod_manzana_2025"] + DOSEL)
med = pd.read_parquet(CAN / "ciudad/medidas_manzana_2025.parquet", columns=["COD_DANE_A"] + list(MEDIDAS))
terr = pd.read_parquet(CAN / "territorio/manzana_2025_territorio.parquet", columns=["cod_manzana_2025"] + TERR)
med = med.rename(columns={"COD_DANE_A": "cod_manzana_2025"})
for d in (calor, dosel, med, terr):
    d["cod_manzana_2025"] = norm(d["cod_manzana_2025"])

p(f"Tabla del modelo de calor por manzana · {datetime.datetime.now():%Y-%m-%d %H:%M}")
p()
p("Filas leídas y códigos únicos")
for n, d in [("calor", calor), ("dosel", dosel), ("medidas", med), ("territorio", terr)]:
    largos = sorted(d["cod_manzana_2025"].str.len().dropna().unique().tolist())
    p(f"  {n:11s} {len(d):7d} filas · {d['cod_manzana_2025'].nunique():7d} códigos · largo del código {largos}")

p()
p("Cruce con la tabla de calor (manzanas de calor que encuentran pareja)")
base = set(calor["cod_manzana_2025"])
for n, d in [("dosel", dosel), ("medidas", med), ("territorio", terr)]:
    p(f"  {n:11s} {len(base & set(d['cod_manzana_2025'])):7d} de {len(base)}")

t = (calor.merge(terr, on="cod_manzana_2025", how="inner")
          .merge(dosel, on="cod_manzana_2025", how="left")
          .merge(med, on="cod_manzana_2025", how="inner"))
p()
p(f"Unión calor + territorio + medidas (dosel a la izquierda): {len(t)} manzanas")
t = t[(t["clase"].astype("string") == "1") & t["comuna_2026"].notna()]
p(f"  solo cabecera con comuna 2026: {len(t)}")
t = t[t["lst_anom_todas"].notna()]
p(f"  con dato de calor: {len(t)}")
nubosas = int((t["frac_nube"] > 0.2).sum())
p(f"  con más del 20 % de nube en el dosel (se marcan, no se quitan): {nubosas}")
t["dosel_confiable"] = (t["frac_nube"] <= 0.2).astype("int8")
p(f"  comunas: {t['comuna_2026'].nunique()} · barrios: {t['cod_barrio_2026'].nunique()}")

mz = gpd.read_parquet(CAN / "unidades/manzana_2025.parquet", columns=["cod_manzana_2025", "geometry"])
mz["cod_manzana_2025"] = norm(mz["cod_manzana_2025"])
mz = mz[mz["cod_manzana_2025"].isin(t["cod_manzana_2025"])].to_crs(32618)
pt = mz.geometry.representative_point()
mz["celda"] = (np.floor(pt.x / 100) * 100000 + np.floor(pt.y / 100)).astype("int64")
cel = pd.read_parquet(CAN / "calor/calor_celdas_100m.parquet", columns=["celda"] + list(VEG.values()))
cel = cel.rename(columns={v: k for k, v in VEG.items()})
t = t.merge(mz[["cod_manzana_2025", "celda"]], on="cod_manzana_2025", how="left").merge(cel, on="celda", how="left")
p(f"  con celda de 100 m con vegetación: {int(t['ndvi_celda'].notna().sum())} (las demás quedan vacías; el modelo las maneja)")
t["copa_m2_celda"] = t["copa_m2_celda"].where(t["ndvi_celda"].notna())

num = OBJETIVO + DOSEL + list(VEG) + [c for c in MEDIDAS if c != "e3m_tipo_vivienda"]
p()
p("Vacíos y rangos (percentiles 1, 50 y 99)")
for c in num:
    s = pd.to_numeric(t[c], errors="coerce")
    q = s.quantile([0.01, 0.5, 0.99])
    p(f"  {c:24s} vacíos {s.isna().sum():5d} · p1 {q.iloc[0]:11.3f} · p50 {q.iloc[1]:11.3f} · p99 {q.iloc[2]:11.3f}")
p(f"  {'e3m_tipo_vivienda':24s} vacíos {t['e3m_tipo_vivienda'].isna().sum():5d} · categorías {t['e3m_tipo_vivienda'].value_counts().to_dict()}")

p()
p("Correlación con la anomalía de calor (lst_anom_todas): Spearman")
cor = {c: pd.to_numeric(t[c], errors="coerce").corr(t["lst_anom_todas"], method="spearman") for c in num if c != "lst_anom_todas"}
for c, r in sorted(cor.items(), key=lambda x: -abs(x[1])):
    p(f"  {c:24s} {r:+.3f}")

cols = ["cod_manzana_2025", "cod_barrio_2026", "barrio_2026", "comuna_2026"] + OBJETIVO + DOSEL + ["dosel_confiable"] + list(VEG) + list(MEDIDAS)
t = t[cols].reset_index(drop=True)
t.to_parquet(OUT / "tabla_modelo_calor_manzana_v2.parquet", index=False)
p()
p(f"Tabla escrita: {len(t)} filas × {len(cols)} columnas")
p("Columnas: " + ", ".join(cols))
p("No contiene población, densidad, IPM ni indicadores por habitante.")
(OUT / "resumen_tabla_modelo_calor_v2.txt").write_text("\n".join(lineas) + "\n", encoding="utf-8")
