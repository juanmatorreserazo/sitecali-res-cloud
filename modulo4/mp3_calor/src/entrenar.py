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
NUM = DOSEL + ["esp5_area_ha", "esp5_compacidad", "esp5_far_constr", "esp5_elev_m", "esp5_pend_media_pct",
               "agu_dist_cuerpo_agua_m", "agu_dist_rio_m", "epe_m2_300m", "dist_epe_m", "buf300_frac_vacio",
               "buf300_frac_manzanas", "dist_centro_m", "dist_via_arteria_m"]
CAT = ["e3m_tipo_vivienda"]
VARIABLES = NUM + CAT
AUMENTO = 0.10  # escenario: 10 puntos más de cobertura de dosel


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
    mono = {c: -1 for c in DOSEL}
    hgb = HistGradientBoostingRegressor(max_iter=400, learning_rate=0.05, max_leaf_nodes=31, min_samples_leaf=40,
                                        l2_regularization=1.0, categorical_features=CAT, monotonic_cst=mono,
                                        random_state=0)
    return make_pipeline(pre, hgb)


def escenario(X):
    X2 = X.copy()
    for c in ["frac_dosel_2m", "frac_dosel_5m"]:
        X2[c] = (X2[c] + AUMENTO).clip(upper=1.0)
    return X2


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

    final = arboles().fit(X, y)
    lin = lineal().fit(X, y)
    d_arb = final.predict(escenario(X)) - final.predict(X)
    d_lin = lin.predict(escenario(X)) - lin.predict(X)
    print(f"Escenario +{AUMENTO*100:.0f} puntos de dosel: árboles {d_arb.mean():.2f} °C, lineal {d_lin.mean():.2f} °C")
    if mlflow:
        mlflow.log_metrics({"escenario_arboles_media": float(d_arb.mean()), "escenario_lineal_media": float(d_lin.mean()),
                            "escenario_arboles_p10": float(np.percentile(d_arb, 10)),
                            "escenario_arboles_max": float(d_arb.max())})

    joblib.dump(final, out_m / "modelo_calor.joblib")
    (out_m / "variables.json").write_text(json.dumps({"numericas": NUM, "categoricas": CAT, "objetivo": OBJETIVO,
                                                      "aumento_dosel": AUMENTO}, ensure_ascii=False, indent=1))
    (out_p / "metricas.json").write_text(json.dumps(metricas, indent=1))
    imp.rename("aumento_mae").to_csv(out_p / "importancia_variables.csv")
    pd.DataFrame({"cod_manzana_2025": t["cod_manzana_2025"], "cod_barrio_2026": t["cod_barrio_2026"],
                  "comuna_2026": g, "observado": y, "pred_arboles_fuera": oof["arboles"],
                  "pred_lineal_fuera": oof["lineal"], "cambio_escenario_arboles": d_arb,
                  "cambio_escenario_lineal": d_lin}).to_parquet(out_p / "predicciones_manzana.parquet", index=False)
    print("Listo: modelo y predicciones guardados.")


if __name__ == "__main__":
    main()
