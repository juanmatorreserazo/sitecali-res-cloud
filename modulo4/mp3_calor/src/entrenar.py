"""Microproyecto 3 · Entrena el modelo del calor de superficie por manzana (SITECALI-Res).

Uso (dentro de un trabajo de Azure ML o en local):
  python entrenar.py --datos tabla_modelo_calor_manzana.parquet --modelo salida_modelo --predicciones salida_pred

Compara dos modelos con dos formas de validar:
  lineal (Ridge) y árboles potenciados (HistGradientBoosting) con restricción monotónica en el dosel;
  validación al azar (5 pliegues) y por bloques espaciales (comunas enteras fuera, 5 grupos).
La validación por comunas es la honesta: las manzanas vecinas se parecen y el píxel térmico es de ~100 m.

Deja el modelo de árboles entrenado con todas las manzanas, las métricas (MLflow), la importancia de cada
variable medida en las comunas que el modelo no vio, y por manzana la predicción fuera de muestra y el
cambio predicho si el dosel sube 10 puntos. No usa población ni IPM.

Versión 2 (2-dic-2026): agrega la importancia por grupos de variables (el dosel tiene tres variables
parecidas que, medidas una por una, se reparten el peso), repite la validación por comunas solo en el valle
plano (altitud hasta 960 m y pendiente menor de 5 %, donde vive la mayor parte de la población) y registra
dos curvas de dependencia parcial: el calor predicho según la distancia al río y según el aumento de dosel.

Versión 3 (2-dic-2026): agrega la vegetación de la celda de 100 m donde cae la manzana (NDVI y fracción verde
de Sentinel-2 2022-2026, copa del censo arbóreo). El escenario pasa a ser «verde»: una fracción de la celda que
cambia de superficie dura a copa de árbol (por defecto 10 %), que sube a la vez el dosel de la manzana, la fracción
verde y la copa de la celda, y el NDVI en 0,6 por cada unidad de fracción convertida.
"""
import argparse, json, pathlib
import numpy as np, pandas as pd, joblib
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import RidgeCV
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error
from sklearn.model_selection import GroupKFold, KFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, OrdinalEncoder, StandardScaler

try:
    import mlflow
except ImportError:
    mlflow = None

OBJETIVO = "lst_anom_todas"
DOSEL = ["frac_dosel_2m", "frac_dosel_5m", "h_media_m"]
VEG_CELDA = ["ndvi_celda", "veg_frac_celda", "copa_m2_celda"]
NUM = DOSEL + VEG_CELDA + ["esp5_area_ha", "esp5_compacidad", "esp5_far_constr", "esp5_elev_m", "esp5_pend_media_pct",
               "agu_dist_cuerpo_agua_m", "agu_dist_rio_m", "epe_m2_300m", "dist_epe_m", "buf300_frac_vacio",
               "buf300_frac_manzanas", "dist_centro_m", "dist_via_arteria_m"]
CAT = ["e3m_tipo_vivienda"]
VARIABLES = NUM + CAT
AUMENTO = 0.10  # escenario: 10 % de la celda pasa de superficie dura a copa de árbol
GRUPOS = {"dosel": DOSEL,
          "vegetacion_celda": VEG_CELDA,
          "relieve": ["esp5_elev_m", "esp5_pend_media_pct"],
          "construccion_forma": ["esp5_far_constr", "esp5_area_ha", "esp5_compacidad", "e3m_tipo_vivienda"],
          "agua": ["agu_dist_cuerpo_agua_m", "agu_dist_rio_m"],
          "espacio_publico": ["epe_m2_300m", "dist_epe_m"],
          "entorno_300m": ["buf300_frac_vacio", "buf300_frac_manzanas"],
          "ubicacion": ["dist_centro_m", "dist_via_arteria_m"]}
DIST_RIO = [25, 50, 100, 150, 200, 300, 500, 1000, 2000, 3000]
DELTA_DOSEL = [0.0, 0.05, 0.10, 0.20, 0.30]


def lineal():
    pre = ColumnTransformer([
        ("num", make_pipeline(SimpleImputer(strategy="median", add_indicator=True), StandardScaler()), NUM),
        ("cat", OneHotEncoder(handle_unknown="ignore"), CAT)])
    return make_pipeline(pre, RidgeCV(alphas=np.logspace(-2, 3, 12)))


def arboles():
    pre = ColumnTransformer([
        ("num", "passthrough", NUM),
        ("cat", OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=np.nan), CAT)],
        verbose_feature_names_out=False).set_output(transform="pandas")
    # más dosel nunca puede subir el calor predicho (-1 = decreciente)
    mono = {c: -1 for c in DOSEL + VEG_CELDA}
    hgb = HistGradientBoostingRegressor(max_iter=400, learning_rate=0.05, max_leaf_nodes=31, min_samples_leaf=40,
                                        l2_regularization=1.0, categorical_features=CAT, monotonic_cst=mono,
                                        random_state=0)
    return make_pipeline(pre, hgb)


def escenario(X, aumento=AUMENTO):
    """Una fracción 'aumento' de la celda (y de la manzana) pasa de superficie dura a copa de árbol."""
    X2 = X.copy()
    for c in ["frac_dosel_2m", "frac_dosel_5m", "veg_frac_celda"]:
        X2[c] = (X2[c] + aumento).clip(upper=1.0)
    X2["ndvi_celda"] = (X2["ndvi_celda"] + 0.6 * aumento).clip(upper=0.9)
    X2["copa_m2_celda"] = (X2["copa_m2_celda"] + 10000.0 * aumento).clip(upper=10000.0)
    return X2


def importancia_grupos(m, Xp, yp, rng, repeticiones=3):
    """Aumento del error medio (°C) al desordenar juntas todas las variables de cada grupo."""
    base = mean_absolute_error(yp, m.predict(Xp))
    out = {}
    for g, cols in GRUPOS.items():
        s = []
        for _ in range(repeticiones):
            Xq = Xp.copy()
            Xq[cols] = Xq[cols].values[rng.permutation(len(Xq))]
            s.append(mean_absolute_error(yp, m.predict(Xq)) - base)
        out[g] = float(np.mean(s))
    return out


def validar_comunas(X, y, g, con_importancia=True):
    """Árboles con validación por comunas: predicción fuera de muestra e importancia por grupos."""
    pred, grupos, rng = np.zeros(len(X)), [], np.random.default_rng(0)
    for ent, pru in GroupKFold(5).split(X, y, g):
        m = arboles().fit(X.iloc[ent], y.iloc[ent])
        pred[pru] = m.predict(X.iloc[pru])
        if con_importancia:
            grupos.append(importancia_grupos(m, X.iloc[pru], y.iloc[pru], rng))
    imp = pd.DataFrame(grupos).mean().sort_values(ascending=False) if grupos else None
    return pred, imp


def curvas(m, X):
    """Dependencia parcial: calor predicho medio al fijar la distancia al río o al sumar dosel."""
    rio = []
    for v in DIST_RIO:
        Xq = X.copy(); Xq["agu_dist_rio_m"] = float(v)
        rio.append(float(m.predict(Xq).mean()))
    dosel = [float(m.predict(escenario(X, d)).mean()) for d in DELTA_DOSEL]
    return rio, dosel


def preparar(t):
    t = t.copy()
    t["e3m_tipo_vivienda"] = t["e3m_tipo_vivienda"].fillna("sin dato").astype(str)
    for c in NUM:
        t[c] = pd.to_numeric(t[c], errors="coerce").astype(float)
    return t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--datos", required=True)
    ap.add_argument("--modelo", required=True)
    ap.add_argument("--predicciones", required=True)
    a = ap.parse_args()
    out_m = pathlib.Path(a.modelo); out_m.mkdir(parents=True, exist_ok=True)
    out_p = pathlib.Path(a.predicciones); out_p.mkdir(parents=True, exist_ok=True)

    t = preparar(pd.read_parquet(a.datos))
    X, y, g = t[VARIABLES], t[OBJETIVO].astype(float), t["comuna_2026"].astype(str)
    print(f"Manzanas: {len(t)} · comunas: {g.nunique()} · variables: {len(VARIABLES)}")
    if mlflow:
        mlflow.log_params({"manzanas": len(t), "comunas": g.nunique(), "variables": len(VARIABLES),
                           "objetivo": OBJETIVO, "aumento_dosel": AUMENTO})

    validaciones = {"azar": (KFold(5, shuffle=True, random_state=0), None),
                    "comunas": (GroupKFold(5), g)}
    metricas, oof = {}, {}
    importancias = []
    for nm, fabrica in [("lineal", lineal), ("arboles", arboles)]:
        for vn, (cv, grupos) in validaciones.items():
            pred = np.zeros(len(t))
            for k, (ent, pru) in enumerate(cv.split(X, y, grupos)):
                m = fabrica().fit(X.iloc[ent], y.iloc[ent])
                pred[pru] = m.predict(X.iloc[pru])
                if nm == "arboles" and vn == "comunas":
                    imp = permutation_importance(m, X.iloc[pru], y.iloc[pru], n_repeats=3, random_state=k,
                                                 scoring="neg_mean_absolute_error")
                    importancias.append(pd.Series(imp.importances_mean, index=VARIABLES))
            r = {"r2": r2_score(y, pred), "mae": mean_absolute_error(y, pred),
                 "rmse": root_mean_squared_error(y, pred)}
            metricas[f"{nm}_{vn}"] = r
            if vn == "comunas":
                oof[nm] = pred
            print(f"{nm:8s} validación {vn:8s} R2 {r['r2']:.3f}  MAE {r['mae']:.2f} °C  RMSE {r['rmse']:.2f} °C")
            if mlflow:
                mlflow.log_metrics({f"{nm}_{vn}_{k}": v for k, v in r.items()})

    imp = pd.concat(importancias, axis=1).mean(axis=1).sort_values(ascending=False)
    print("Importancia (aumento del error en °C al desordenar la variable, comunas no vistas):")
    for c, v in imp.items():
        print(f"  {c:24s} {v:.3f}")

    # --- versión 2: importancia por grupos, valle plano y curvas ---
    valle = ((t["esp5_elev_m"] <= 960) & (t["esp5_pend_media_pct"] < 5)).values
    resumen_v2 = {}
    for zona, filtro in [("toda", np.ones(len(t), bool)), ("valle", valle)]:
        Xz, yz, gz = X[filtro], y[filtro], g[filtro]
        pred_z, imp_z = validar_comunas(Xz, yz, gz)
        mz = arboles().fit(Xz, yz)
        rio, dos = curvas(mz, Xz)
        esc = float((mz.predict(escenario(Xz)) - mz.predict(Xz)).mean())
        r2z, maez = r2_score(yz, pred_z), mean_absolute_error(yz, pred_z)
        print(f"[{zona}] manzanas {len(Xz)} · árboles por comunas R2 {r2z:.3f} MAE {maez:.2f} °C · escenario verde {esc:.2f} °C")
        print(f"[{zona}] importancia por grupos: " + " · ".join(f"{k} {v:.3f}" for k, v in imp_z.items()))
        print(f"[{zona}] calor predicho según distancia al río: " +
              " · ".join(f"{d} m {v:+.2f}" for d, v in zip(DIST_RIO, rio)))
        print(f"[{zona}] calor predicho según fracción de la celda convertida a copa: " +
              " · ".join(f"+{d*100:.0f} {v:+.2f}" for d, v in zip(DELTA_DOSEL, dos)))
        resumen_v2[zona] = {"manzanas": int(len(Xz)), "r2_comunas": r2z, "mae_comunas": maez, "escenario": esc,
                            "importancia_grupos": imp_z.to_dict(), "curva_rio": dict(zip(DIST_RIO, rio)),
                            "curva_verde": dict(zip(DELTA_DOSEL, dos))}
        if mlflow:
            mlflow.log_metrics({f"{zona}_arboles_comunas_r2": r2z, f"{zona}_arboles_comunas_mae": maez,
                                f"{zona}_escenario_media": esc})
            mlflow.log_metrics({f"{zona}_grupo_{k}": v for k, v in imp_z.items()})
            for d, v in zip(DIST_RIO, rio):
                mlflow.log_metric(f"{zona}_curva_rio", v, step=int(d))
            for d, v in zip(DELTA_DOSEL, dos):
                mlflow.log_metric(f"{zona}_curva_verde", v, step=int(round(d * 100)))

    final = arboles().fit(X, y)
    lin = lineal().fit(X, y)
    d_arb = final.predict(escenario(X)) - final.predict(X)
    d_lin = lin.predict(escenario(X)) - lin.predict(X)
    print(f"Escenario verde ({AUMENTO*100:.0f} % de la celda a copa de árbol): árboles {d_arb.mean():.2f} °C, lineal {d_lin.mean():.2f} °C")
    if mlflow:
        mlflow.log_metrics({"escenario_arboles_media": float(d_arb.mean()), "escenario_lineal_media": float(d_lin.mean()),
                            "escenario_arboles_p10": float(np.percentile(d_arb, 10)),
                            "escenario_arboles_max": float(d_arb.max())})

    joblib.dump(final, out_m / "modelo_calor.joblib")
    (out_m / "variables.json").write_text(json.dumps({"numericas": NUM, "categoricas": CAT, "objetivo": OBJETIVO,
                                                      "aumento_dosel": AUMENTO}, ensure_ascii=False, indent=1))
    (out_p / "metricas.json").write_text(json.dumps(metricas, indent=1))
    (out_p / "resultados_v2.json").write_text(json.dumps(resumen_v2, ensure_ascii=False, indent=1))
    imp.rename("aumento_mae").to_csv(out_p / "importancia_variables.csv")
    pd.DataFrame({"cod_manzana_2025": t["cod_manzana_2025"], "cod_barrio_2026": t["cod_barrio_2026"],
                  "comuna_2026": g, "observado": y, "pred_arboles_fuera": oof["arboles"],
                  "pred_lineal_fuera": oof["lineal"], "cambio_escenario_arboles": d_arb,
                  "cambio_escenario_lineal": d_lin}).to_parquet(out_p / "predicciones_manzana.parquet", index=False)
    print("Listo: modelo y predicciones guardados.")


if __name__ == "__main__":
    main()
