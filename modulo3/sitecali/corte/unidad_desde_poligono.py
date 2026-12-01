"""Define una unidad propia de SITECALI-Res (por ejemplo, Llano Verde) a partir de un polígono dibujado.

El polígono se dibuja sobre la imagen satelital (geojson.io, Google My Maps exportado a KML, QGIS) y se guarda
como GeoJSON o KML en coordenadas geográficas. El programa toma las manzanas MGN 2025 cuyo punto interior cae
dentro del polígono, las escribe en unidades_propias.csv y dibuja un mapa de control para revisar el borde.

Uso (PowerShell, desde C:\\SITECALI\\sitecali-res-cloud):
  python modulo3\\sitecali\\corte\\unidad_desde_poligono.py --poligono datos\\unidades_propias\\llano_verde.geojson ^
         --id LLV --nombre "Llano Verde" --comuna 15

No lee población ni ningún otro dato: solo la geometría y el barrio de las manzanas, que son públicos.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

CANONICA_POR_OMISION = r"C:\Users\X1 Carbon\Documents\Doc_Lenovo_T14_01-11-2023\JuanMa\SITECALI-Res\02_canonica"
CSV = Path(__file__).with_name("unidades_propias.csv")
POLIGONOS = Path(__file__).with_name("unidades_propias_poligonos.geojson")


def main() -> None:
    import geopandas as gpd
    ap = argparse.ArgumentParser()
    ap.add_argument("--poligono", required=True)
    ap.add_argument("--id", required=True, help="código corto de la unidad, sin espacios (p. ej. LLV)")
    ap.add_argument("--nombre", required=True)
    ap.add_argument("--comuna", required=True, help="comuna de dos dígitos")
    ap.add_argument("--barrio-origen", help="código del barrio del decreto 2026 del que se separa la unidad (p. ej. 1507). "
                    "Con él, solo se toman manzanas de ese barrio y los bordes exteriores son los del decreto: "
                    "el polígono puede pasarse del perímetro urbano o del canal sin tomar manzanas de otro barrio")
    ap.add_argument("--canonica", default=CANONICA_POR_OMISION)
    a = ap.parse_args()

    pol = gpd.read_file(a.poligono)
    if pol.crs is None:
        pol = pol.set_crs(4326)
    pol = pol[pol.geometry.type.isin(["Polygon", "MultiPolygon"])]
    if pol.empty:
        sys.exit("El archivo no trae ningún polígono (una línea no sirve: hay que cerrar la figura)")
    can = Path(a.canonica)
    mz = gpd.read_parquet(can / "unidades/manzana_2025.parquet", columns=["cod_manzana_2025", "geometry"])
    ter = pd.read_parquet(can / "territorio/manzana_2025_territorio.parquet", columns=["cod_manzana_2025", "cod_barrio_2026", "barrio_2026", "comuna_2026"])
    pol = pol.to_crs(mz.crs)
    zona = pol.union_all()
    pts = mz.geometry.representative_point()
    dentro = mz[pts.within(zona)].merge(ter, on="cod_manzana_2025", how="left")
    if a.barrio_origen:
        fuera = dentro[dentro.cod_barrio_2026 != a.barrio_origen]
        if len(fuera):
            print(f"Se dejan por fuera {len(fuera)} manzanas dentro del polígono que no son del barrio {a.barrio_origen}:")
            for (cod, nom), g in fuera.groupby(["cod_barrio_2026", "barrio_2026"], dropna=False):
                print(f"   {cod} {nom}: {len(g)}")
        dentro = dentro[dentro.cod_barrio_2026 == a.barrio_origen]
    if dentro.empty:
        sys.exit("Ninguna manzana cae dentro del polígono; revisa el archivo")

    print(f"{a.nombre}: {len(dentro)} manzanas MGN 2025, {dentro.to_crs(mz.crs).area.sum() / 10_000:.1f} ha")
    print("Barrios o sectores del decreto 2026 de donde salen:")
    for (cod, nom, com), g in dentro.groupby(["cod_barrio_2026", "barrio_2026", "comuna_2026"], dropna=False):
        print(f"   {cod} {nom} (comuna {com}): {len(g)} manzanas")

    filas = pd.DataFrame({"unidad_id": a.id, "unidad": a.nombre, "comuna": a.comuna, "cod_manzana_2025": dentro.cod_manzana_2025})
    cab = [l for l in CSV.read_text(encoding="utf-8").splitlines() if l.startswith("#")] if CSV.exists() else []
    previas = pd.read_csv(CSV, dtype=str, comment="#") if CSV.exists() else pd.DataFrame(columns=filas.columns)
    previas = previas[previas.unidad_id != a.id]
    choque = set(previas.cod_manzana_2025) & set(filas.cod_manzana_2025)
    if choque:
        sys.exit(f"{len(choque)} manzanas ya están en otra unidad propia; revisa unidades_propias.csv")
    todo = pd.concat([previas, filas], ignore_index=True)
    with open(CSV, "w", encoding="utf-8", newline="") as f:
        f.write("\n".join(cab) + ("\n" if cab else ""))
        todo.to_csv(f, index=False)
    print(f"Escrito {CSV} ({len(todo)} filas)")

    # el polígono de corte queda junto a la lista, para que el corte dibuje la unidad con los bordes del decreto
    if a.barrio_origen:
        nuevo = gpd.GeoDataFrame({"unidad_id": [a.id], "unidad": [a.nombre], "barrio_origen": [a.barrio_origen]},
                                 geometry=[pol.to_crs(4326).union_all()], crs=4326)
        if POLIGONOS.exists():
            viejos = gpd.read_file(POLIGONOS)
            nuevo = pd.concat([viejos[viejos.unidad_id != a.id], nuevo], ignore_index=True)
        gpd.GeoDataFrame(nuevo, crs=4326).to_file(POLIGONOS, driver="GeoJSON")
        print(f"Escrito {POLIGONOS}")

    # mapa de control: la unidad, las manzanas vecinas y el polígono dibujado
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        caja = zona.buffer(400)
        vecinas = mz[mz.intersects(caja)]
        fig, ax = plt.subplots(figsize=(8, 8))
        vecinas.plot(ax=ax, color="#EBE7DD", edgecolor="#D8D2C5", linewidth=0.4)
        dentro.to_crs(mz.crs).plot(ax=ax, color="#0F6E8C", edgecolor="#F4F1EA", linewidth=0.4)
        gpd.GeoSeries([zona], crs=mz.crs).boundary.plot(ax=ax, color="#F0442E", linewidth=1.5)
        if a.barrio_origen:
            b = gpd.read_parquet(can / "unidades/barrio_2026.parquet", columns=["cod_barrio_2026", "geometry"]).to_crs(mz.crs)
            borig = b[b.cod_barrio_2026 == a.barrio_origen]
            borig.boundary.plot(ax=ax, color="#15161A", linewidth=1.0, linestyle="--")
            gpd.GeoSeries([borig.union_all().intersection(zona)], crs=mz.crs).boundary.plot(ax=ax, color="#C98A1B", linewidth=2.2)
        ax.set_title(f"{a.nombre}: {len(dentro)} manzanas (petróleo), polígono dibujado (rojo), "
                     f"barrio del decreto (negro discontinuo) y borde final de la unidad (ocre)", fontsize=9)
        ax.set_axis_off()
        salida = Path(a.poligono).with_suffix(".control.png")
        fig.savefig(salida, dpi=150, bbox_inches="tight")
        print(f"Mapa de control: {salida}")
    except ImportError:
        print("(sin matplotlib: no se dibujó el mapa de control)")


if __name__ == "__main__":
    main()
