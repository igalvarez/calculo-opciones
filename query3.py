"""
query3 v3.1 - Descarga velas historicas de Massive (antes Polygon) a CSV.
Los CSV se guardan en la carpeta "old" junto a este script (se crea si no existe); --salida la cambia.

Uso:
    python query3_1.py NVDA 5m
    python query3_1.py NVDA TSLA 1h --desde 2025-01-01 --hasta 2025-12-31
    python query3_1.py QQQ 1d --pausa 0          # plan de pago: sin espera entre peticiones
    python query3_1.py SPY QQQ DIA IWM 1h --rth --pausa 0   # solo horario de mercado

Temporalidad: <numero><unidad>, con unidad m (minutos), h (horas), d (dias), w (semanas), M (meses).
Ejemplos: 1m, 5m, 15m, 1h, 1d.

--rth: deja solo el horario regular (9:30-16:00 ET).
  - Con 1h: baja velas de 30m y las agrupa estilo TC2000 -> 7 velas por sesion
    (9:30-10:00, 10:00-11:00, ..., 15:00-16:00). La primera dura 30 min.
  - Con otras temporalidades (1m, 5m, 15m, 30m...): solo filtra 9:30-16:00.
  - Para d, w, M no tiene efecto practico (la API ya agrega por sesion).

La API key se lee de la variable de entorno MASSIVE_API_KEY (o POLYGON_API_KEY).
En PowerShell:  $env:MASSIVE_API_KEY = "tu_key"
Salida: <CARPETA_SALIDA>/<ticker>-<temporalidad>.csv  (por ejemplo nvda-5m.csv)
        con --rth: <ticker>-<temporalidad>-rth.csv  (por ejemplo spy-1h-rth.csv)
Formato: t_ms_utc (inicio de la vela, UTC en ms), open, high, low, close, volume.
"""
import argparse
import csv
import datetime
import os
import re
import sys
import time
from zoneinfo import ZoneInfo

import requests

BASE = os.environ.get("MASSIVE_BASE_URL", "https://api.polygon.io")
UNIDADES = {"m": "minute", "h": "hour", "d": "day", "w": "week", "M": "month"}
NY = ZoneInfo("America/New_York")
CARPETA_SALIDA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "old")  # carpeta "old" junto a este script


def parse_tf(tf):
    m = re.fullmatch(r"(\d+)([mhdwM])", tf.strip())
    if not m:
        sys.exit(f"Temporalidad no valida: {tf!r}. Usa por ejemplo 1m, 5m, 15m, 1h, 1d.")
    return int(m.group(1)), UNIDADES[m.group(2)]


def get(url, params, reintentos=5):
    """GET con reintentos ante cortes de red, 429 y errores 5xx."""
    for i in range(reintentos):
        try:
            r = requests.get(url, params=params, timeout=60)
        except requests.RequestException as e:
            espera = 5 * 2 ** i
            print(f"  error de red ({type(e).__name__}); reintento {i + 1}/{reintentos} en {espera}s")
            time.sleep(espera)
            continue
        if r.status_code == 429 or r.status_code >= 500:
            espera = 15 * (i + 1)
            print(f"  HTTP {r.status_code}; reintento {i + 1}/{reintentos} en {espera}s")
            time.sleep(espera)
            continue
        return r
    sys.exit("Demasiados fallos seguidos; abortado.")


def filtrar_rth(filas):
    """Deja solo velas que empiezan entre 9:30 y 15:59 ET (horario regular)."""
    out = []
    for f in filas:
        dt = datetime.datetime.fromtimestamp(f[0] / 1000, NY)
        minutos = dt.hour * 60 + dt.minute
        if 570 <= minutos < 960:  # 9:30 = 570, 16:00 = 960
            out.append(f)
    return out


def a_horas_rth(filas30):
    """Velas de 30m (ya filtradas a RTH) -> 1H de mercado.
    Grupos: 9:30-10:00 (sola), 10:00-11:00, 11:00-12:00, ..., 15:00-16:00."""
    grupos = {}
    for f in filas30:
        dt = datetime.datetime.fromtimestamp(f[0] / 1000, NY)
        grupos.setdefault((dt.date(), dt.hour), []).append(f)
    out = []
    for k in sorted(grupos):
        g = sorted(grupos[k])
        out.append((
            g[0][0],                    # inicio de la primera sub-vela
            g[0][1],                    # open
            max(x[2] for x in g),       # high
            min(x[3] for x in g),       # low
            g[-1][4],                   # close
            sum(x[5] for x in g),       # volume
        ))
    return out


def bajar(simbolo, tf, desde, hasta, key, pausa, rth=False, carpeta=CARPETA_SALIDA):
    mult, unidad = parse_tf(tf)
    a_horas = rth and (mult, unidad) == (1, "hour")
    bmult, bunidad = (30, "minute") if a_horas else (mult, unidad)

    url = f"{BASE}/v2/aggs/ticker/{simbolo.upper()}/range/{bmult}/{bunidad}/{desde}/{hasta}"
    params = {"adjusted": "true", "sort": "asc", "limit": 50000, "apiKey": key}
    os.makedirs(carpeta, exist_ok=True)
    salida = os.path.join(carpeta, f"{simbolo.lower()}-{tf}{'-rth' if rth else ''}.csv")

    filas = []
    while url:
        r = get(url, params)
        d = r.json()
        if r.status_code != 200 or "results" not in d:
            if r.status_code == 200 and d.get("resultsCount") == 0:
                break  # rango sin datos
            print(f"  {simbolo}: respuesta inesperada ({r.status_code}): {d}")
            break
        filas += [(x["t"], x["o"], x["h"], x["l"], x["c"], x["v"]) for x in d["results"]]
        url = d.get("next_url")
        params = {"apiKey": key}
        if url and pausa:
            time.sleep(pausa)

    if rth:
        filas = filtrar_rth(filas)
        if a_horas:
            filas = a_horas_rth(filas)

    with open(salida, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t_ms_utc", "open", "high", "low", "close", "volume"])
        w.writerows(filas)
    print(f"{simbolo.upper()} {tf}{' RTH' if rth else ''}: {len(filas)} velas -> {salida}")


def main():
    ap = argparse.ArgumentParser(description="Descarga velas de Massive a CSV")
    ap.add_argument("args", nargs="+", help="uno o varios tickers seguidos de la temporalidad (ej: NVDA TSLA 5m)")
    ap.add_argument("--desde", default="2024-11-06", help="YYYY-MM-DD (por defecto 2024-11-06)")
    ap.add_argument("--hasta", default=datetime.date.today().isoformat(), help="YYYY-MM-DD (por defecto hoy)")
    ap.add_argument("--pausa", type=float, default=13, help="segundos entre peticiones paginadas (plan gratis: 13; 0 = sin espera)")
    ap.add_argument("--salida", default=CARPETA_SALIDA, help="carpeta donde se guardan los CSV (por defecto la de CARPETA_SALIDA)")
    ap.add_argument("--rth", action="store_true", help="solo horario regular 9:30-16:00 ET (1h = 7 velas, la primera 9:30-10:00)")
    a = ap.parse_args()

    if len(a.args) < 2:
        ap.error("indica al menos un ticker y la temporalidad, ej: python query3_1.py NVDA 5m")
    *tickers, tf = a.args
    parse_tf(tf)

    key = os.environ.get("MASSIVE_API_KEY") or os.environ.get("POLYGON_API_KEY")
    if not key:
        sys.exit('Falta la API key. En PowerShell:  $env:MASSIVE_API_KEY = "tu_key"')

    for i, t in enumerate(tickers):
        bajar(t, tf, a.desde, a.hasta, key, a.pausa, a.rth, a.salida)
        if a.pausa and i < len(tickers) - 1:
            time.sleep(a.pausa)


if __name__ == "__main__":
    main()