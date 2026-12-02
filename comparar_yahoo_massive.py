"""
Prueba simple: los datos de Yahoo Finance coinciden con los exportados de Massive?

Para cada ticker:
  1. Lee old/<ticker>-1h-rth.csv (el de query3.py / Massive); la carpeta se cambia con --carpeta.
  2. Baja de Yahoo las velas de 30m de los ultimos --dias dias y las agrupa en velas de 1H estilo
     TC2000 (9:30-10:00, 10:00-11:00, ..., 15:00-16:00), igual que gap_candidatos.py.
  3. Compara vela a vela (mismo inicio de vela): apertura, maximo, minimo y cierre.
  4. Compara tambien la apertura y el cierre DIARIOS de Yahoo con la 1.a y ultima vela de Massive,
     porque el script usa el cierre diario como "cierre previo" y la apertura del dia siguiente como gap.

Uso:
    pip install yfinance pandas
    python comparar_yahoo_massive.py                           # SPY, QQQ, DIA, IWM (en old/), ultimos 45 dias
    python comparar_yahoo_massive.py --carpeta .               # si los CSV estan en la carpeta actual
    python comparar_yahoo_massive.py --tickers SPY,AMD,SOXL --dias 50
    python comparar_yahoo_massive.py --tolerancia 0,15

VEREDICTO por ticker: OK si el 99 % o mas de las velas tienen las 4 diferencias (O/H/L/C) dentro de la
tolerancia (por defecto 0,10 %) y la diferencia mediana es 0,02 % o menos. Si todos son OK, los datos de
Yahoo son equivalentes a los de Massive para este script.
"""
import argparse
import datetime
import os
import sys
import time

import pandas as pd

NY = "America/New_York"
COLS = ["Open", "High", "Low", "Close"]


def agrupar_1h(m30):
    """30m (indice en hora NY) -> 1H estilo TC2000. Devuelve DataFrame indexado por inicio de vela."""
    minutos = m30.index.hour * 60 + m30.index.minute
    m30 = m30[(minutos >= 570) & (minutos < 960)]
    filas = []
    for _, g in m30.groupby([m30.index.date, m30.index.hour]):
        filas.append(dict(Ini=g.index[0], Open=g["Open"].iloc[0], High=g["High"].max(),
                          Low=g["Low"].min(), Close=g["Close"].iloc[-1]))
    return pd.DataFrame(filas).set_index("Ini") if filas else pd.DataFrame(columns=COLS)


def leer_massive(ruta):
    d = pd.read_csv(ruta)
    d["Ini"] = pd.to_datetime(d["t_ms_utc"], unit="ms", utc=True).dt.tz_convert(NY)
    d = d.rename(columns={"open": "Open", "high": "High", "low": "Low", "close": "Close"})
    return d.set_index("Ini")[COLS]


def bajar_yahoo(sym, dias, reintentos=3):
    import yfinance as yf
    hoy = pd.Timestamp.now(tz=NY).date()
    ini = (hoy - datetime.timedelta(days=dias)).isoformat()
    fin = (hoy + datetime.timedelta(days=1)).isoformat()
    for i in range(reintentos):
        try:
            t = yf.Ticker(sym)
            m30 = t.history(start=ini, end=fin, interval="30m", prepost=False, auto_adjust=False)
            dia = t.history(start=ini, end=fin, interval="1d", auto_adjust=False)
            if len(m30) and len(dia):
                m30.index = m30.index.tz_convert(NY)
                return m30, dia
        except Exception as e:
            print(f"  {sym}: {type(e).__name__}; reintento {i + 1}/{reintentos}")
        time.sleep(2 * (i + 1))
    return None, None


def pct(x, d=3):
    return f"{x:.{d}f}".replace(".", ",") + " %"


def comparar(sym, ruta, dias, tol, bajar=bajar_yahoo):
    """Devuelve (ok, texto)."""
    if not os.path.isfile(ruta):
        return None, f"{sym}: no encuentro {ruta} (usa query3.py para generarlo)."
    mas = leer_massive(ruta)
    m30, dia = bajar(sym, dias)
    if m30 is None:
        return None, f"{sym}: no se pudo bajar de Yahoo."
    hoy = pd.Timestamp.now(tz=NY).date()
    y = agrupar_1h(m30)
    y = y[[d.date() < hoy for d in y.index]]                   # sin el dia de hoy (vela incompleta)
    mas = mas[(mas.index >= y.index.min()) & (mas.index <= y.index.max())] if len(y) else mas.iloc[0:0]
    comunes = y.index.intersection(mas.index)
    if len(comunes) == 0:
        return None, f"{sym}: no hay velas en comun entre Yahoo y Massive en los ultimos {dias} dias."
    yy, mm = y.loc[comunes], mas.loc[comunes]
    dif = ((yy - mm) / mm * 100).abs()
    peor_vela = dif.max(axis=1)
    fuera = peor_vela > tol
    pct_ok = (1 - fuera.mean()) * 100
    med = dif.median().max()
    ok = pct_ok >= 99 and med <= 0.02
    sol_y, sol_m = len(y.index.difference(mas.index)), len(mas.index.difference(y.index))
    dias_c = sorted({d.date() for d in comunes})
    t = [f"{sym}: {len(comunes)} velas comparadas ({dias_c[0]} a {dias_c[-1]}, {len(dias_c)} dias)",
         "  diferencia absoluta     Open       High       Low        Close"]
    for nombre, f in [("mediana", lambda s: s.median()), ("percentil 95", lambda s: s.quantile(.95)), ("maxima", lambda s: s.max())]:
        t.append(f"  {nombre:<20}" + "".join(f"{pct(f(dif[c])):>11}" for c in COLS))
    t.append(f"  velas con alguna diferencia > {pct(tol, 2)}: {int(fuera.sum())} de {len(comunes)} ({pct(100 - pct_ok, 1)})")
    t.append(f"  velas solo en Yahoo: {sol_y} | solo en Massive: {sol_m}"
             + ("  (suelen ser velas post-cierre de medias jornadas)" if sol_m else ""))
    # diario: apertura = 1.a vela de Massive, cierre = ultima vela de Massive
    mm_dia = mas.groupby(mas.index.date).agg(Open=("Open", "first"), Close=("Close", "last"))
    dia = dia.copy()
    dia.index = [d.date() for d in dia.index]
    cd = [d for d in mm_dia.index if d in dia.index and d < hoy]
    if cd:
        do = ((dia.loc[cd, "Open"] - mm_dia.loc[cd, "Open"]) / mm_dia.loc[cd, "Open"] * 100).abs()
        dc = ((dia.loc[cd, "Close"] - mm_dia.loc[cd, "Close"]) / mm_dia.loc[cd, "Close"] * 100).abs()
        t.append(f"  diario (informativo): apertura Yahoo vs Massive: mediana {pct(do.median())}, max {pct(do.max())} | "
                 f"cierre: mediana {pct(dc.median())}, max {pct(dc.max())}")
    if not ok:
        t.append("  Velas con mayor diferencia:")
        for ini in peor_vela.sort_values(ascending=False).head(5).index:
            t.append(f"    {ini:%Y-%m-%d %H:%M}  " + " | ".join(
                f"{c}: Yahoo {yy.loc[ini, c]:.2f} vs Massive {mm.loc[ini, c]:.2f}" for c in COLS))
    t.append(f"  VEREDICTO {sym}: {'OK' if ok else 'REVISAR'}  ({pct(pct_ok, 1)} de las velas dentro de {pct(tol, 2)}; mediana max {pct(med)})")
    return ok, "\n".join(t)


def main():
    ap = argparse.ArgumentParser(description="Compara velas 1H de Yahoo con las exportadas de Massive")
    ap.add_argument("--tickers", default="SPY,QQQ,DIA,IWM", help="lista separada por comas (por defecto SPY,QQQ,DIA,IWM)")
    ap.add_argument("--dias", type=int, default=45, help="dias hacia atras (maximo ~58; por defecto 45)")
    ap.add_argument("--tolerancia", default="0,10", help="diferencia maxima aceptada por valor, en %% (por defecto 0,10)")
    ap.add_argument("--carpeta", default="old", help="carpeta con los <ticker>-1h-rth.csv (por defecto old)")
    a = ap.parse_args()
    if a.dias > 58:
        sys.exit("Yahoo solo guarda ~60 dias de velas de 30m: usa --dias 58 o menos.")
    tol = float(a.tolerancia.replace(",", "."))
    res = []
    for sym in [t.strip().upper() for t in a.tickers.split(",") if t.strip()]:
        ok, texto = comparar(sym, os.path.join(a.carpeta, f"{sym.lower()}-1h-rth.csv"), a.dias, tol)
        print(texto + "\n")
        res.append(ok)
        time.sleep(0.3)
    validos = [r for r in res if r is not None]
    if not validos:
        sys.exit("No se pudo comparar ningun ticker.")
    if all(validos) and len(validos) == len(res):
        print(f"RESULTADO GLOBAL: OK ({len(validos)} de {len(res)} tickers). Los datos de Yahoo coinciden con los de Massive.")
    else:
        print(f"RESULTADO GLOBAL: REVISAR ({sum(validos)} OK, {len(validos) - sum(validos)} REVISAR, {len(res) - len(validos)} sin comparar).")


if __name__ == "__main__":
    main()