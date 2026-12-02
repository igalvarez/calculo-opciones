"""
Resumen por dia del backtest (lee backtest_gap.csv, no vuelve a bajar nada).

    python resumen_bt.py                       # excluye el 2026-11-25 (dia de calibracion) en la 2a tabla
    python resumen_bt.py --excluir 2026-11-25,2026-11-24
    python resumen_bt.py --archivo backtest_gap.csv
"""
import argparse

import pandas as pd

ap = argparse.ArgumentParser()
ap.add_argument("--archivo", default="backtest_gap.csv")
ap.add_argument("--excluir", default="2026-11-25", help="fechas a excluir en la 2a tabla, separadas por coma")
a = ap.parse_args()

d = pd.read_csv(a.archivo, sep=";", decimal=",")
d["Acerto"] = d["Acerto"].astype(str).str.strip().str.lower() == "true"
u = d.sort_values("Hora").drop_duplicates(["Fecha", "Ticker"], keep="first")  # cada ticker-dia 1 vez


def por_dia(x):
    g = x.groupby("Fecha")
    return pd.DataFrame({
        "Tickers": g.size(),
        "Aciertos": g["Acerto"].sum().astype(int),
        "CALL": g["Gap"].apply(lambda s: (s == "CALL").sum()),
        "PUT": g["Gap"].apply(lambda s: (s == "PUT").sum()),
        "Gap real medio %": g["GapReal"].mean().round(2),
    })


def resumen(x, nombre):
    c, p = x[x.Gap == "CALL"], x[x.Gap == "PUT"]
    print(f"{nombre}: {len(x)} tickers-dia en {x.Fecha.nunique()} dias | aciertos {int(x.Acerto.sum())} "
          f"({x.Acerto.mean() * 100:.0f} %) | CALL {int(c.Acerto.sum())}/{len(c)} | PUT {int(p.Acerto.sum())}/{len(p)}")


print("SENALES POR DIA (cada ticker-dia 1 vez)\n")
print(por_dia(u).to_string())
print()
resumen(u, "Todos los dias")
exc = [f.strip() for f in a.excluir.split(",") if f.strip()]
if exc:
    r = u[~u.Fecha.isin(exc)]
    print()
    resumen(r, f"Sin {', '.join(exc)}") if len(r) else print("Sin senales al excluir esas fechas.")