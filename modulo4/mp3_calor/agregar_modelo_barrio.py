"""Microproyecto 3 · Lleva los resultados del modelo de calor de la manzana al barrio (343 unidades del corte público).

Uso: python -I agregar_modelo_barrio.py <carpeta 02_canonica> <carpeta datos/mp3> <barrios.geojson del corte público>

Lee la tabla del modelo (versión 2, variables físicas públicas), las predicciones del modelo versión 3 por manzana
(validación por comunas y escenario verde) y la geometría de las manzanas MGN 2025. Cada manzana va al barrio del
decreto de 2026 (territorio/manzana_2025_territorio), salvo las que caen en el polígono de una unidad propia de
SITECALI-Res (Llano Verde, código LLV), que van a esa unidad, como en el corte público del Microproyecto 2.

Escribe datos/mp3/modelo_por_barrio.csv: una fila por barrio con promedios físicos y del modelo.
No lee ni escribe población, IPM ni ningún dato de personas.
"""
import sys, pathlib, datetime
import numpy as np, pandas as pd, geopandas as gpd

CAN, DAT, BARRIOS = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), pathlib.Path(sys.argv[3])
lineas = []
def p(t=""):
    print(t); lineas.append(t)

t = pd.read_parquet(DAT / "tabla_modelo_calor_manzana_v2.parquet")
pr = pd.read_parquet(DAT / "predicciones_manzana_v3.parquet")
t = t.merge(pr[["cod_manzana_2025", "pred_arboles_fuera", "cambio_escenario_arboles"]], on="cod_manzana_2025", how="left")

mz = gpd.read_parquet(CAN / "unidades/manzana_2025.parquet", columns=["cod_manzana_2025", "geometry"])
mz = mz[mz["cod_manzana_2025"].isin(t["cod_manzana_2025"])]
b = gpd.read_file(BARRIOS)
propias = b[b["unidad_propia"].astype(str).str.lower() == "true"][["cod_barrio_2026", "barrio", "geometry"]]
pt = gpd.GeoDataFrame(mz[["cod_manzana_2025"]], geometry=mz.geometry.representative_point(), crs=mz.crs).to_crs(propias.crs)
dentro = gpd.sjoin(pt, propias, how="inner", predicate="within")[["cod_manzana_2025", "cod_barrio_2026"]]
dentro = dentro.rename(columns={"cod_barrio_2026": "unidad_propia"})
t = t.merge(dentro, on="cod_manzana_2025", how="left")
t["unidad"] = t["unidad_propia"].fillna(t["cod_barrio_2026"])

p(f"Modelo por barrio · {datetime.datetime.now():%Y-%m-%d %H:%M}")
p(f"Manzanas del modelo: {len(t)} · con predicción: {int(t['pred_arboles_fuera'].notna().sum())}")
for u, n in t["unidad_propia"].value_counts().items():
    p(f"  manzanas asignadas a la unidad propia {u}: {n}")

agg = t.groupby("unidad").agg(
    n_manzanas_modelo=("cod_manzana_2025", "size"),
    calor_obs_media_manzanas=("lst_anom_todas", "mean"),
    calor_pred_media_manzanas=("pred_arboles_fuera", "mean"),
    cambio_verde_10pct=("cambio_escenario_arboles", "mean"),
    ndvi_celda_media=("ndvi_celda", "mean"),
    veg_frac_celda_media=("veg_frac_celda", "mean"),
    copa_m2_celda_media=("copa_m2_celda", "mean"),
    dist_rio_mediana_m=("agu_dist_rio_m", "median"),
    far_constr_mediana=("esp5_far_constr", "median"),
    altitud_media_m=("esp5_elev_m", "mean"),
).reset_index().rename(columns={"unidad": "cod_barrio_2026"})
agg = agg.round(4)
agg.to_csv(DAT / "modelo_por_barrio.csv", index=False, encoding="utf-8")
p(f"Barrios con manzanas del modelo: {len(agg)} de {len(b)} del corte público")
p("Columnas: " + ", ".join(agg.columns))
p("No contiene población, IPM ni datos de personas.")
(DAT / "resumen_modelo_por_barrio.txt").write_text("\n".join(lineas) + "\n", encoding="utf-8")
