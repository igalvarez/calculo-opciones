"""
Posibles gaps AL ALZA del dia siguiente (CALL): V completa con tendencia previa, en velas de 1H.

MODO v (por defecto) - solo CALL
  1. El dia ABRE POR DEBAJO del cierre previo (C), con un hueco de al menos A (en rangos tipicos).
  2. Cierres de las velas 1H que BAJAN hasta un minimo (el cierre minimo cae en las 3 primeras velas),
     con una caida de al menos B (rangos tipicos) desde la apertura hasta el minimo.
  3. Despues del minimo, los cierres suben (al menos 2 velas seguidas). Se tolera una caida pequena entre
     cierres (--tol-sube, por defecto 10 % del rango tipico; 0 = estricto).
  4. El precio ya CRUZO C o hizo al menos --min-camino % del camino del minimo a C.
  5. TENDENCIA PREVIA bajista: el cierre C esta por debajo del cierre de 5 sesiones antes
     (en rangos tipicos; --min-tend exige un minimo).
  Se evalua con las velas 1H ya cerradas, desde 4 velas cerradas (~13:15 ET).
  PERSISTENCIA: un ticker se queda en la lista si cumplio el patron en cualquier cierre de vela de hoy
  (desde la 4.a vela), aunque una caida posterior pequena lo haga fallar ahora. La columna "Cumplio desde"
  dice a que cierre de vela lo cumplio por primera vez; "Por completar %" y "Cruzo" son el estado actual.
  --solo-ahora desactiva la persistencia y evalua solo el estado actual.
  BLOQUE: tras la tabla se imprime cuantos tickers cumplen el patron y que % del total son (los tickers
  de un mismo bloque se mueven juntos). En backtest, ademas, una tabla "por bloque" (tickers marcados cada
  dia -> % de tickers con gap al alza el dia siguiente). Sin umbral de decision: es informativo.

  Por que solo CALL: en el historico (29 tickers, 12/2024-11/2026) el lado PUT no mostro ventaja.
    V (con tolerancia) + camino>=70% + A>=0,5x + B>=0,5x, CALL con tendencia previa bajista, contando la
    primera vez que cumple en el dia: 57 senales, 75% de acierto del gap al alza (base 52%), 72% el
    primer ano y 79% el segundo (la version estricta: 51 senales, 77%). PUT: 50% (16 senales, base 46%).
    Son pocas senales y el porcentaje es una estimacion con mucha incertidumbre: esto ordena
    candidatos, no confirma el gap.

MODO regla (--modo regla): la regla anterior (CALL y PUT por forma de recuperacion), ver abajo.

Velas: velas de 1H estilo TC2000 (9:30-10:00, 10:00-11:00, ..., 15:00-16:00). Yahoo no da esa
alineacion en 1h, asi que baja velas de 30m y las agrupa. Una vela cuenta cuando ya paso su hora de
cierre mas el retraso de Yahoo (--retraso, por defecto 15 min).

Medidas (R = rango tipico del ticker = mediana de (maximo-minimo)/apertura de los ultimos 20 dias):
    A = hueco apertura-cierre previo / R      B = caida apertura-minimo / R
    Por completar % = lo que falta del minimo a C (0 = ya llego a C)
    Tend. 5d = (cierre previo / cierre 5 sesiones antes - 1) / R   (negativo = bajista)

USO
  En vivo (lee tickers.txt):
    python gap_candidatos.py
    python gap_candidatos.py --tickers SPY,QQQ,DIA,IWM
    python gap_candidatos.py --min-camino 80 --min-tend 1      # mas estricto

  Un dia pasado (como si fuera esa fecha y hora de Nueva York):
    python gap_candidatos.py --fecha 2026-11-25 --horas 13:20,14:20,15:20 --tickers SPY,QQQ,DIA,IWM
    Anade "Gap real" (apertura del dia siguiente vs cierre de ese dia) y "Acerto".

  Backtest de un rango (Yahoo guarda ~60 dias de velas de 30m):
    python gap_candidatos.py --desde 2026-10-05 --hasta 2026-11-27
    Evalua cada dia a las horas de --horas (por defecto 13:20,14:20,15:20), resume aciertos por hora
    contra la tasa base, y guarda las senales en backtest_gap.csv (separador ;). --detalle imprime
    cada dia con senales. Se omiten las horas posteriores a 1 h tras el cierre (medias jornadas).

Modo regla (--modo regla): lista A >= 0,8x, B >= 0,5x y Recuperado >= 100 % (CALL y PUT).
    Recuperado % = (P - L) / (O - L); en PUT es el espejo. Acerto historico: 58 % (220 senales, base 49 %).

Columna Cruzo cierre ant.:  Si = P esta del otro lado de C | No = todavia no
Gap real: apertura del siguiente dia habil vs cierre oficial de ese dia (en %).
Acerto: Si = CALL con gap al alza o PUT con gap a la baja (gap = 0 cuenta como No).
"""
import argparse
import datetime
import os
import sys
import time

import numpy as np
import pandas as pd

NY = "America/New_York"
DIAS_30M = 58  # Yahoo guarda ~60 dias de velas de 30m


def hoy_ny():
    return pd.Timestamp.now(tz=NY).date()


def leer_tickers(arg):
    """arg: ruta a un archivo (un ticker por linea, # comentarios, primer campo) o lista SPY,QQQ,..."""
    if os.path.isfile(arg):
        out = []
        with open(arg, encoding="utf-8") as f:
            for linea in f:
                linea = linea.split("#")[0].strip()
                if linea:
                    out.append(linea.split()[0].upper())
    else:
        out = [t.strip().upper() for t in arg.replace(" ", ",").split(",") if t.strip()]
    return list(dict.fromkeys(out))


def bajar(sym, desde=None, hasta=None, reintentos=3):
    """Devuelve (velas 30m, velas diarias) de Yahoo, o (None, None).
    Sin fechas: en vivo. Con desde/hasta (datetime.date): rango historico, ampliado unos dias
    despues de `hasta` para tener la apertura del dia siguiente."""
    import yfinance as yf
    for i in range(reintentos):
        try:
            t = yf.Ticker(sym)
            if desde is None:
                m30 = t.history(period="5d", interval="30m", prepost=False, auto_adjust=False)
                diario = t.history(period="3mo", interval="1d", auto_adjust=False)
            else:
                fin = (min(hasta + datetime.timedelta(days=6), hoy_ny()) + datetime.timedelta(days=1)).isoformat()
                m30 = t.history(start=(desde - datetime.timedelta(days=1)).isoformat(), end=fin,
                                interval="30m", prepost=False, auto_adjust=False)
                diario = t.history(start=(desde - datetime.timedelta(days=100)).isoformat(), end=fin,
                                   interval="1d", auto_adjust=False)
            if len(m30) and len(diario):
                return m30, diario
        except Exception as e:
            print(f"  {sym}: {type(e).__name__}; reintento {i + 1}/{reintentos}")
        time.sleep(2 * (i + 1))
    return None, None


def velas_1h_cerradas(m30, ahora, retraso_min):
    """30m (indice en hora de NY) -> 1H estilo TC2000, solo las ya cerradas.
    Grupos: 9:30-10:00 (sola), 10:00-11:00, ..., 15:00-16:00."""
    minutos = m30.index.hour * 60 + m30.index.minute
    m30 = m30[(minutos >= 570) & (minutos < 960)]
    filas = []
    for (dia, h), g in m30.groupby([m30.index.date, m30.index.hour]):
        ini = g.index[0]
        fin = ini.normalize() + pd.Timedelta(hours=10 if h == 9 else h + 1)
        filas.append(dict(Ini=ini, Fin=fin, Open=g["Open"].iloc[0], High=g["High"].max(),
                          Low=g["Low"].min(), Close=g["Close"].iloc[-1]))
    if not filas:
        return pd.DataFrame()
    b = pd.DataFrame(filas).set_index("Ini")
    return b[b["Fin"] + pd.Timedelta(minutes=retraso_min) <= ahora]


# ---------------------------------------------------------------- modo regla (anterior)
def evaluar(b, c, rango):
    """b: velas 1H cerradas de HOY (Open/High/Low/Close). c: cierre previo. rango: rango tipico en %.
    Devuelve dict, o None si no hubo apertura contraria."""
    o = b["Open"].iloc[0]
    p = b["Close"].iloc[-1]
    if o < c:                       # abre por debajo: cae a L, rebota hacia C -> CALL
        gap = "CALL"
        ext = b["Low"].min()
        a = (c - o) / c * 100
        mov = (o - ext) / o * 100
        recup = (p - ext) / (o - ext) * 100 if o > ext else float("nan")
        completado = (p - ext) / (c - ext) * 100
        cruzado = p >= c
    elif o > c:                     # abre por encima: sube a H, cae hacia C -> PUT
        gap = "PUT"
        ext = b["High"].max()
        a = (o - c) / c * 100
        mov = (ext - o) / o * 100
        recup = (ext - p) / (ext - o) * 100 if ext > o else float("nan")
        completado = (ext - p) / (ext - c) * 100
        cruzado = p <= c
    else:
        return None
    return dict(Gap=gap, A=a / rango, B=mov / rango, Recup=recup,
                PorCompletar=max(0.0, 100 - completado), Cruzo="Si" if cruzado else "No", Tend5=float("nan"), Desde=None)


# ---------------------------------------------------------------- modo v (CALL)
def evaluar_v(b, c, rango, tend5, p):
    """V completa solo CALL. b: velas 1H cerradas de HOY. c: cierre previo. rango: rango tipico en %.
    tend5: tendencia previa de 5 sesiones en multiplos del rango. p: parametros.
    Devuelve dict si cumple todo, o None."""
    o = b["Open"].iloc[0]
    if not o < c:
        return None                                   # solo apertura por debajo del cierre previo
    cl = b["Close"].values
    ext = b["Low"].min()
    a = (c - o) / c * 100 / rango
    mov = (o - ext) / o * 100 / rango
    if a < p["min_a"] or mov < p["min_b"] or not tend5 < -p["min_tend"]:
        return None
    im = int(np.argmin(cl))                           # vela del cierre minimo
    if im > 2:
        return None
    if not all(cl[j] > cl[j + 1] for j in range(im)):  # cierres bajando hasta el minimo
        return None
    post = cl[im + 1:]
    seq = np.concatenate([[cl[im]], post])
    tol = p["tol_sube"] * rango / 100 * c             # caida maxima permitida entre cierres (en precio)
    if tol == 0:
        sube = all(seq[j + 1] > seq[j] for j in range(len(seq) - 1))
    else:
        sube = all(seq[j + 1] >= seq[j] - tol for j in range(len(seq) - 1))
    if len(post) < 2 or not sube:
        return None                                   # despues del minimo, los cierres suben
    pr = cl[-1]
    if c <= ext:
        return None
    camino = (pr - ext) / (c - ext) * 100
    if camino < p["min_camino"]:
        return None
    recup = (pr - ext) / (o - ext) * 100 if o > ext else float("nan")
    return dict(Gap="CALL", A=a, B=mov, Recup=recup, PorCompletar=max(0.0, 100 - camino),
                Cruzo="Si" if pr >= c else "No", Tend5=tend5, Desde=None)


def rango_tipico(diario, hoy):
    """Mediana de (max-min)/apertura en % de los ultimos 20 dias cerrados antes de hoy."""
    prev = diario[[d.date() < hoy for d in diario.index]].tail(20)
    return ((prev["High"] - prev["Low"]) / prev["Open"] * 100).median()


def gap_real(diario, dia):
    """Apertura del siguiente dia habil vs cierre de `dia`, en %. None si aun no hay dato."""
    fechas = [d.date() for d in diario.index]
    if dia not in fechas:
        return None
    i = fechas.index(dia)
    if i + 1 >= len(fechas):
        return None
    return (float(diario["Open"].iloc[i + 1]) / float(diario["Close"].iloc[i]) - 1) * 100


def num(x, d=1, signo=False):
    if pd.isna(x):
        return "-"
    return (f"{x:+.{d}f}" if signo else f"{x:.{d}f}").replace(".", ",")


def evaluar_en(datos, ahora, p):
    """datos: {ticker: (m30 en hora NY, diario)}. Evalua como si fuera `ahora`.
    Devuelve (filas, sin_datos, sin_velas, fin de la ultima vela cerrada, max de velas cerradas)."""
    hoy = ahora.date()
    filas, sin_datos, sin_velas, ultima, nmax = [], [], 0, None, 0
    evaluados = abren_abajo = 0
    for sym, (m30, diario) in datos.items():
        m30h = m30[m30.index.date == hoy]
        b = velas_1h_cerradas(m30h, ahora, p["retraso"]) if len(m30h) else pd.DataFrame()
        previos = diario[[d.date() < hoy for d in diario.index]]
        if b.empty or previos.empty:
            sin_velas += 1
            continue
        ultima = b["Fin"].max() if ultima is None else max(ultima, b["Fin"].max())
        nmax = max(nmax, len(b))
        if len(b) < p["min_velas"]:
            sin_velas += 1
            continue
        rango = rango_tipico(diario, hoy)
        if pd.isna(rango) or rango <= 0:
            sin_datos.append(sym)
            continue
        c = float(previos["Close"].iloc[-1])
        evaluados += 1
        abren_abajo += int(float(b["Open"].iloc[0]) < c)
        if p["modo"] == "v":
            if len(previos) < 6:
                sin_datos.append(sym)
                continue
            tend5 = (c / float(previos["Close"].iloc[-6]) - 1) * 100 / rango
            ks = [len(b)] if p["solo_ahora"] else range(p["min_velas"], len(b) + 1)
            r, k1 = None, None
            for k in ks:                              # primer cierre de vela en que cumple el patron
                rk = evaluar_v(b.iloc[:k], c, rango, tend5, p)
                if rk is not None:
                    r, k1 = rk, k
                    break
            if r is None:
                continue
            ext_ahora, pr = b["Low"].min(), float(b["Close"].iloc[-1])      # estado actual
            camino_ahora = (pr - ext_ahora) / (c - ext_ahora) * 100 if c > ext_ahora else float("nan")
            r["PorCompletar"] = max(0.0, 100 - camino_ahora) if not pd.isna(camino_ahora) else float("nan")
            r["Cruzo"] = "Si" if pr >= c else "No"
            r["Desde"] = b["Fin"].iloc[k1 - 1].strftime("%H:%M")
        else:
            r = evaluar(b, c, rango)
            if r is None or pd.isna(r["Recup"]):
                continue
            if not (r["A"] >= p["min_a"] and r["B"] >= p["min_b"] and r["Recup"] >= p["min_recup"]):
                continue
        r["Ticker"] = sym
        gr = gap_real(diario, hoy)
        r["GapReal"] = gr
        r["Acerto"] = None if gr is None else (gr > 0 if r["Gap"] == "CALL" else gr < 0)
        filas.append(r)
    bloque = dict(evaluados=evaluados, abren_abajo=abren_abajo, marcados=len(filas))
    return filas, sin_datos, sin_velas, ultima, nmax, bloque


def tabla(filas, con_gap_real, modo):
    df = pd.DataFrame(filas).sort_values("PorCompletar", ascending=True)
    out = pd.DataFrame({
        "Ticker": df["Ticker"],
        "Gap manana": df["Gap"],
        "A (x rango)": df["A"].map(lambda x: num(x, 2)),
        "B (x rango)": df["B"].map(lambda x: num(x, 2)),
    })
    if modo == "regla":
        out["Recuperado %"] = df["Recup"].map(num)
    out["Por completar %"] = df["PorCompletar"].map(num)
    out["Cruzo cierre ant."] = df["Cruzo"]
    if modo == "v":
        out["Tend. 5d (x rango)"] = df["Tend5"].map(lambda x: num(x, 2))
        out["Cumplio desde"] = df["Desde"]
    if con_gap_real:
        out["Gap real %"] = df["GapReal"].map(lambda x: num(x, 2, True))
        out["Acerto"] = df["Acerto"].map(lambda x: "-" if x is None or pd.isna(x) else ("Si" if x else "No"))
    return out


def fin_sesion(datos, dia):
    """Hora en que termino la sesion de `dia` (ultima vela de 30m + 30 min), o None si no hubo."""
    for m30, _ in datos.values():
        x = m30[m30.index.date == dia]
        if len(x):
            return x.index.max() + pd.Timedelta(minutes=30)
    return None


def resumen(df, base):
    """df: senales con Acerto conocido. Imprime aciertos por hora, por lado y vs tasa base."""
    d = df[df["Acerto"].notna()].copy()
    d["Acerto"] = d["Acerto"].astype(bool)
    if d.empty:
        print("Sin senales con gap real conocido.")
        return

    def fila(nombre, x):
        c, p = x[x.Gap == "CALL"], x[x.Gap == "PUT"]
        return {"": nombre, "Senales": len(x), "Aciertos": int(x.Acerto.sum()),
                "% acierto": num(x.Acerto.mean() * 100, 0) if len(x) else "-",
                "CALL (ac/n)": f"{int(c.Acerto.sum())}/{len(c)}", "PUT (ac/n)": f"{int(p.Acerto.sum())}/{len(p)}"}

    filas = [fila(f"a las {h}", d[d.Hora == h]) for h in sorted(d.Hora.unique())]
    unica = d.sort_values("Hora").drop_duplicates(["Fecha", "Ticker"], keep="first")
    filas.append(fila("cualquier hora (cada ticker-dia 1 vez)", unica))
    print(pd.DataFrame(filas).to_string(index=False))
    print(f"\nDias con al menos 1 senal: {unica.Fecha.nunique()} | tickers-dia distintos: {len(unica)}")
    print(f"Tasa base (todos los tickers-dia del rango): gap al alza {num(base['up'] * 100, 0)} % | "
          f"gap a la baja {num(base['down'] * 100, 0)} % ({base['n']} casos)")
    if base.get("call_n"):
        print(f"Tasa base CALL (solo dias con apertura bajo el cierre previo): gap al alza "
              f"{num(base['call_up'] * 100, 0)} % ({base['call_n']} casos)")


REF_BLOQUE = ("Referencia historica (32 tickers, 2025-2026): con 6 o mas tickers marcados el mismo dia, "
              "el gap al dia siguiente fue al alza en el 84 % de los tickers (solo 3 dias: muestra muy chica).")


def linea_bloque(b):
    """Resumen de bloque: cuantos tickers cumplen el patron hoy."""
    m, k, n = b["evaluados"], b["abren_abajo"], b["marcados"]
    if m == 0:
        return None
    txt = (f"BLOQUE: {n} de {m} tickers cumplen el patron ({n / m * 100:.0f} % del total); "
           f"{k} abrieron por debajo del cierre previo" + (f" ({n / k * 100:.0f} % de ellos)." if k else "."))
    if n >= 6:
        txt += "\n" + REF_BLOQUE
    return txt


def bloque_resumen(datos, dias, df):
    """Backtest por dias: cuantos tickers marcados hubo cada dia y que % de todos los tickers
    tuvo gap al alza el dia siguiente."""
    marc = df.drop_duplicates(["Fecha", "Ticker"]).groupby("Fecha").size() if len(df) else pd.Series(dtype=int)
    filas = []
    for dia in dias:
        grs = [x for x in (gap_real(dd, dia) for _, dd in datos.values()) if x is not None]
        if grs:
            filas.append(dict(dia=dia, n=int(marc.get(dia, 0)), up=sum(x > 0 for x in grs) / len(grs) * 100))
    d = pd.DataFrame(filas)
    if d.empty:
        return
    d["tramo"] = pd.cut(d.n, [-1, 0, 1, 2, 5, 10 ** 6], labels=["0", "1", "2", "3-5", "6 o mas"])
    t = d.groupby("tramo", observed=True).agg(Dias=("n", "size"), pct=("up", "mean"),
                                              ge70=("up", lambda x: (x >= 70).mean() * 100)).reset_index()
    t.columns = ["Tickers marcados en el dia", "Dias", "% medio de tickers con gap al alza", "% de dias con >=70 % al alza"]
    t["% medio de tickers con gap al alza"] = t["% medio de tickers con gap al alza"].map(lambda x: num(x, 0))
    t["% de dias con >=70 % al alza"] = t["% de dias con >=70 % al alza"].map(lambda x: num(x, 0))
    print("\nPOR BLOQUE (numero de tickers marcados cada dia -> gap al dia siguiente de todos los tickers):")
    print(t.to_string(index=False))
    print(f"Todos los dias: {num(d.up.mean(), 0)} % de los tickers con gap al alza (media).")
    g3 = d[d.n >= 3].sort_values("dia")
    if len(g3):
        print("Dias con 3 o mas tickers marcados:")
        print(g3.assign(dia=g3.dia.astype(str), up=g3.up.map(lambda x: num(x, 0)))
              .rename(columns={"dia": "Fecha", "n": "Marcados", "up": "% tickers gap al alza"})
              [["Fecha", "Marcados", "% tickers gap al alza"]].to_string(index=False))


def tasa_base(datos, dias):
    up = dn = n = cu = cn = 0
    for dia in dias:
        for _, diario in datos.values():
            gr = gap_real(diario, dia)
            if gr is None:
                continue
            n += 1
            up += gr > 0
            dn += gr < 0
            fechas = [d.date() for d in diario.index]
            i = fechas.index(dia)
            if i >= 1 and float(diario["Open"].iloc[i]) < float(diario["Close"].iloc[i - 1]):
                cn += 1
                cu += gr > 0
    nan = float("nan")
    return {"up": up / n if n else nan, "down": dn / n if n else nan, "n": n,
            "call_up": cu / cn if cn else nan, "call_n": cn}


def main():
    ap = argparse.ArgumentParser(description="Posibles gaps al alza del dia siguiente (Yahoo Finance, velas 1H)")
    ap.add_argument("--tickers", default="tickers.txt", help="archivo de tickers o lista SPY,QQQ,... (por defecto tickers.txt)")
    ap.add_argument("--modo", choices=["v", "regla"], default="v", help="v = V completa con tendencia (CALL, por defecto); regla = la regla anterior")
    ap.add_argument("--min-a", default=None, help="A minimo en rangos tipicos (v: 0,5; regla: 0,8)")
    ap.add_argument("--min-b", default=None, help="B minimo en rangos tipicos (por defecto 0,5)")
    ap.add_argument("--min-camino", default="70", help="modo v: %% minimo del camino del minimo a C (por defecto 70)")
    ap.add_argument("--min-tend", default="0", help="modo v: tendencia previa bajista minima en rangos tipicos (por defecto 0 = cualquier caida)")
    ap.add_argument("--tol-sube", default="0,1", help="modo v: caida permitida entre cierres tras el minimo, en rangos tipicos (por defecto 0,1; 0 = estricto)")
    ap.add_argument("--solo-ahora", action="store_true", help="modo v: evalua solo el estado actual (sin persistencia)")
    ap.add_argument("--min-recup", default="100", help="modo regla: %% minimo recuperado (por defecto 100)")
    ap.add_argument("--min-velas", type=int, default=4, help="velas 1H cerradas minimas para evaluar (por defecto 4, ~13:15 ET)")
    ap.add_argument("--retraso", type=float, default=15, help="retraso de Yahoo en minutos (por defecto 15)")
    ap.add_argument("--fecha", help="simular un dia pasado, YYYY-MM-DD")
    ap.add_argument("--desde", help="backtest: primer dia, YYYY-MM-DD")
    ap.add_argument("--hasta", help="backtest: ultimo dia, YYYY-MM-DD (por defecto ayer)")
    ap.add_argument("--horas", help="horas de NY separadas por coma (ej: 13:20,14:20,15:20)")
    ap.add_argument("--detalle", action="store_true", help="en backtest, imprimir la tabla de cada dia con senales")
    ap.add_argument("--salida", default="candidatos_gap.csv", help="CSV de salida en vivo (separador ;)")
    ap.add_argument("--salida-bt", default="backtest_gap.csv", help="CSV del backtest (separador ;)")
    ap.add_argument("--pausa", type=float, default=0.3, help="segundos entre tickers")
    a = ap.parse_args()
    f = lambda s: float(s.replace(",", "."))
    p = dict(modo=a.modo,
             min_a=f(a.min_a or ("0,5" if a.modo == "v" else "0,8")), min_b=f(a.min_b or "0,5"),
             min_camino=f(a.min_camino), min_tend=f(a.min_tend), min_recup=f(a.min_recup),
             tol_sube=f(a.tol_sube), solo_ahora=a.solo_ahora,
             min_velas=a.min_velas, retraso=a.retraso)

    if a.fecha and a.desde:
        ap.error("usa --fecha (un dia) o --desde/--hasta (rango), no ambos")
    if a.hasta and not a.desde:
        ap.error("--hasta se usa junto con --desde")
    if a.horas and not (a.fecha or a.desde):
        ap.error("--horas se usa con --fecha o --desde")

    hoy = hoy_ny()
    if a.desde:
        desde = datetime.date.fromisoformat(a.desde)
        hasta = datetime.date.fromisoformat(a.hasta) if a.hasta else hoy - datetime.timedelta(days=1)
        modo_ej = "backtest"
        horas = [h.strip() for h in (a.horas or "13:20,14:20,15:20").split(",")]
    elif a.fecha:
        desde = hasta = datetime.date.fromisoformat(a.fecha)
        modo_ej = "simulacion"
        horas = [h.strip() for h in (a.horas or "13:20,14:20,15:20").split(",")]
    else:
        desde = hasta = None
        modo_ej = "vivo"
    if desde and (hoy - desde).days > DIAS_30M:
        sys.exit(f"Yahoo solo guarda ~60 dias de velas de 30m: la fecha mas antigua usable es "
                 f"{hoy - datetime.timedelta(days=DIAS_30M)}.")

    tickers = leer_tickers(a.tickers)
    cab = {"vivo": f"en vivo {pd.Timestamp.now(tz=NY):%Y-%m-%d %H:%M} ET",
           "simulacion": f"SIMULACION {desde}",
           "backtest": f"BACKTEST {desde} -> {hasta}"}[modo_ej]
    if p["modo"] == "v":
        crit = (f"V completa CALL | A >= {num(p['min_a'])}x | B >= {num(p['min_b'])}x | camino >= {num(p['min_camino'], 0)} % | "
                f"tendencia 5d < -{num(p['min_tend'])}x | tolera caidas de {num(p['tol_sube'], 2)}x | "
                f"{'solo estado actual' if p['solo_ahora'] else 'con persistencia'}")
    else:
        crit = f"regla anterior | A >= {num(p['min_a'])}x | B >= {num(p['min_b'])}x | recuperado >= {num(p['min_recup'], 0)} %"
    print(f"{len(tickers)} tickers | {cab} | velas 1H | {crit}")

    datos, sin_bajar = {}, []
    for sym in tickers:
        m30, diario = bajar(sym, desde, hasta)
        time.sleep(a.pausa)
        if m30 is None:
            sin_bajar.append(sym)
            continue
        m30.index = m30.index.tz_convert(NY)
        datos[sym] = (m30, diario)
    if not datos:
        sys.exit("No se pudo bajar ningun ticker.")

    # ---------------- backtest ----------------
    if modo_ej == "backtest":
        ref = next(iter(datos.values()))[1]
        dias = sorted({d.date() for d in ref.index if desde <= d.date() <= hasta})
        todas = []
        for dia in dias:
            fin = fin_sesion(datos, dia)
            if fin is None:
                continue
            for h in horas:
                ahora = pd.Timestamp(f"{dia} {h}", tz=NY)
                if ahora - fin >= pd.Timedelta(minutes=60):
                    continue  # media jornada: esa hora ya queda muy despues del cierre
                filas, _, _, ultima, _, _ = evaluar_en(datos, ahora, p)
                if ultima is None:
                    continue
                for r in filas:
                    r["Fecha"], r["Hora"] = dia, h
                todas.extend(filas)
                if a.detalle and filas:
                    print(f"\n=== {dia} {h} ET ===")
                    print(tabla(filas, True, p["modo"]).to_string(index=False))
        print(f"\nDias evaluados: {len(dias)} ({dias[0]} a {dias[-1]}) | horas: {', '.join(horas)}\n")
        if todas:
            df = pd.DataFrame(todas)
            resumen(df, tasa_base(datos, dias))
            bloque_resumen(datos, dias, df)
            cols = ["Fecha", "Hora", "Ticker", "Gap", "A", "B", "Recup", "PorCompletar", "Cruzo", "Tend5", "Desde", "GapReal", "Acerto"]
            df[cols].to_csv(a.salida_bt, sep=";", index=False, decimal=",", float_format="%.3f")
            print(f"\nTodas las senales guardadas en {a.salida_bt}")
        else:
            print("Ninguna senal en el rango.")
        if sin_bajar:
            print("\nSin datos de Yahoo:", ", ".join(sin_bajar))
        return

    # ---------------- en vivo / simulacion ----------------
    momentos = ([pd.Timestamp(f"{desde} {h}", tz=NY) for h in horas] if modo_ej == "simulacion"
                else [pd.Timestamp.now(tz=NY)])
    hubo_velas = False
    for ahora in momentos:
        filas, sin_datos, sin_velas, ultima, nmax, bloque = evaluar_en(datos, ahora, p)
        print(f"\n=== Como a las {ahora:%H:%M} ET" + (f" del {ahora:%Y-%m-%d}" if modo_ej == "simulacion" else "") + " ===")
        if ultima is None:
            print("Aun no hay velas de 1H cerradas (mercado cerrado o antes de las 10:00 + retraso).")
            continue
        hubo_velas = True
        print(f"Ultima vela 1H cerrada: termina a las {ultima:%H:%M} ({nmax} velas cerradas)")
        if nmax < p["min_velas"]:
            print(f"Aviso: hay menos de {p['min_velas']} velas cerradas; la estrategia se valido con {p['min_velas']} o mas "
                  f"(desde ~13:15 ET). Todavia no se evalua.")
        elif filas:
            out = tabla(filas, modo_ej == "simulacion", p["modo"])
            print(out.to_string(index=False))
            if modo_ej == "vivo":
                out.to_csv(a.salida, sep=";", index=False)
                print(f"\nGuardado en {a.salida}")
        else:
            print("Ningun ticker cumple el patron.")
        lb = linea_bloque(bloque) if p["modo"] == "v" else None
        if lb and nmax >= p["min_velas"]:
            print("\n" + lb)
        if sin_datos:
            print("Sin rango tipico / datos suficientes:", ", ".join(sin_datos))
    if sin_bajar:
        print("\nSin datos de Yahoo:", ", ".join(sin_bajar))
    if not hubo_velas and modo_ej == "vivo":
        sys.exit(1)


if __name__ == "__main__":
    main()