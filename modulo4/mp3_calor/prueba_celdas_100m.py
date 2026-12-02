"""Microproyecto 3 · Prueba de escala: ¿la vegetación se asocia más con el calor a la resolución nativa del dato térmico?

Uso: python -I prueba_celdas_100m.py <carpeta 02_canonica> <tabla_modelo_calor_manzana.parquet> <carpeta de salida>

En el valle plano, el dosel medido por manzana (CHMv2, imágenes 2013-2019) casi no se asocia con el calor (Landsat 2019-2026).
Dos explicaciones rivales: (a) artefacto de escala y fechas: el píxel térmico de ~100 m diluye el árbol de cada manzana;
(b) efecto real pequeño. Si (a), la vegetación medida en celdas de 100 m, con Sentinel-2 de 2022-2026, debe asociarse
claramente más que el dosel por manzana. Si (b), sigue débil.

Lee solo tablas públicas: calor/calor_celdas_100m, unidades/manzana_2025 (geometría) y la tabla del modelo ya aprobada.
Escribe solo agregados en resumen_prueba_celdas_100m.txt; no guarda tablas por celda ni por manzana.
"""
import sys, pathlib, datetime
import numpy as np, pandas as pd, geopandas as gpd

CAN, TABLA, OUT = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), pathlib.Path(sys.argv[3])
OUT.mkdir(parents=True, exist_ok=True)
lineas = []
def p(t=""):
    print(t); lineas.append(t)

def spearman(a, b):
    m = a.notna() & b.notna()
    return a[m].rank().corr(b[m].rank())

def ols(d, y, xs):
    d = d[[y] + xs].dropna()
    X = np.column_stack([np.ones(len(d))] + [(d[c] - d[c].mean()) / d[c].std() for c in xs])
    b, *_ = np.linalg.lstsq(X, d[y].values, rcond=None)
    r = d[y].values - X @ b
    return len(d), dict(zip(xs, b[1:])), 1 - (r ** 2).sum() / ((d[y] - d[y].mean()) ** 2).sum()

t = pd.read_parquet(TABLA)
t["valle"] = (t["esp5_elev_m"] <= 960) & (t["esp5_pend_media_pct"] < 5)
mz = gpd.read_parquet(CAN / "unidades/manzana_2025.parquet", columns=["cod_manzana_2025", "geometry"])
mz = mz[mz["cod_manzana_2025"].isin(t["cod_manzana_2025"])].to_crs(32618)
pt = mz.geometry.representative_point()
mz["celda"] = (np.floor(pt.x / 100) * 100000 + np.floor(pt.y / 100)).astype("int64")
t = t.merge(mz[["cod_manzana_2025", "celda"]], on="cod_manzana_2025", how="inner")

cel = pd.read_parquet(CAN / "calor/calor_celdas_100m.parquet")
agg = t.groupby("celda").agg(n_manzanas=("cod_manzana_2025", "size"), elev=("esp5_elev_m", "median"),
                             pend=("esp5_pend_media_pct", "median"), dist_rio=("agu_dist_rio_m", "min"),
                             dosel5_mz=("frac_dosel_5m", "mean"), constr=("esp5_far_constr", "median"),
                             dist_centro=("dist_centro_m", "median")).reset_index()
c = cel.merge(agg, on="celda", how="inner")
c["valle"] = (c["elev"] <= 960) & (c["pend"] < 5)
v = c[c["valle"]]
tv = t[t["valle"]]

p(f"Prueba de escala con celdas de 100 m · {datetime.datetime.now():%Y-%m-%d %H:%M}")
p(f"Manzanas del modelo ubicadas en una celda: {len(t)} · celdas con calor y manzanas del modelo: {len(c)} · en el valle plano: {len(v)}")
p()
p("Spearman con la anomalía de calor, valle plano")
p(f"  manzana · dosel 5 m (CHMv2 2013-2019)           {spearman(tv['frac_dosel_5m'], tv['lst_anom_todas']):+.3f}   (n={len(tv)})")
p(f"  manzana · dosel 2 m (CHMv2 2013-2019)           {spearman(tv['frac_dosel_2m'], tv['lst_anom_todas']):+.3f}")
p(f"  celda · dosel 5 m promedio de sus manzanas      {spearman(v['dosel5_mz'], v['lst_anom_todas']):+.3f}   (n={len(v)})")
p(f"  celda · NDVI Sentinel-2 2022-2026               {spearman(v['ndvi'], v['lst_anom_todas']):+.3f}")
p(f"  celda · fracción con vegetación (NDVI > 0,5)    {spearman(v['veg_frac'], v['lst_anom_todas']):+.3f}")
p(f"  celda · copa del censo arbóreo (m²)             {spearman(v['copa_m2'], v['lst_anom_todas']):+.3f}")
p(f"  celda · fracción cubierta por manzanas          {spearman(v['frac_manzana'], v['lst_anom_todas']):+.3f}")
p()
p("Mediana de la anomalía por quintil de NDVI de la celda, valle plano")
q = pd.qcut(v["ndvi"], 5, labels=["Q1 (menos verde)", "Q2", "Q3", "Q4", "Q5 (más verde)"])
r = v.groupby(q, observed=True).agg(celdas=("celda", "size"), ndvi=("ndvi", "median"), calor=("lst_anom_todas", "median"),
                                    frac_manzana=("frac_manzana", "median"))
for i, row in r.iterrows():
    p(f"  {i:18s} celdas {int(row.celdas):5d} · NDVI {row.ndvi:.2f} · calor {row.calor:+.2f} °C · fracción manzana {row.frac_manzana:.2f}")
p()
p("Regresión lineal estandarizada en el valle plano (coeficiente = °C por una desviación estándar)")
n, b, r2 = ols(v.assign(log_rio=np.log1p(v["dist_rio"])), "lst_anom_todas",
               ["ndvi", "frac_manzana", "log_rio", "constr", "dist_centro"])
p(f"  celdas {n} · R² {r2:.3f} · " + " · ".join(f"{k} {x:+.2f}" for k, x in b.items()))
n, b, r2 = ols(v.assign(log_rio=np.log1p(v["dist_rio"])), "lst_anom_todas",
               ["dosel5_mz", "frac_manzana", "log_rio", "constr", "dist_centro"])
p(f"  igual con el dosel de CHMv2 en vez del NDVI: celdas {n} · R² {r2:.3f} · " + " · ".join(f"{k} {x:+.2f}" for k, x in b.items()))
p()
p("Mediana de la anomalía por distancia de la celda al río (mínimo de sus manzanas), valle plano")
bandas = pd.cut(v["dist_rio"], [0, 100, 200, 300, 500, 1000, 2000, 1e9], right=False)
for i, row in v.groupby(bandas, observed=True).agg(celdas=("celda", "size"), calor=("lst_anom_todas", "median"),
                                                   ndvi=("ndvi", "median")).iterrows():
    p(f"  {str(i):18s} celdas {int(row.celdas):5d} · calor {row.calor:+.2f} °C · NDVI {row.ndvi:.2f}")
(OUT / "resumen_prueba_celdas_100m.txt").write_text("\n".join(lineas) + "\n", encoding="utf-8")
