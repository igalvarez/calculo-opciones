"""
Descarga velas historicas de Massive (antes Polygon) a CSV.

Uso:
    python query2.py NVDA 5m
    python query2.py NVDA TSLA 1h --desde 2025-01-01 --hasta 2025-12-31
    python query2.py QQQ 1d --pausa 0          # plan de pago: sin espera entre peticiones

Temporalidad: <numero><unidad>, con unidad m (minutos), h (horas), d (dias), w (semanas), M (meses).
Ejemplos: 1m, 5m, 15m, 1h, 1d.

La API key se lee de la variable de entorno MASSIVE_API_KEY (o POLYGON_API_KEY).
En PowerShell:  $env:MASSIVE_API_KEY = "tu_key"
Salida: <ticker>-<temporalidad>.csv  (por ejemplo nvda-5m.csv), mismo formato que query.py.
"""
import argparse
import csv
import datetime
import os
import re
import sys
import time

import requests

BASE = os.environ.get("MASSIVE_BASE_URL", "https://api.polygon.io")
UNIDADES = {"m": "minute", "h": "hour", "d": "day", "w": "week", "M": "month"}
MASSIVE_API_KEY = "Mpn2_vOr7WER_ieJWytP6tMWp_Ez2wLA"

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


def bajar(simbolo, tf, desde, hasta, key, pausa):
    mult, unidad = parse_tf(tf)
    url = f"{BASE}/v2/aggs/ticker/{simbolo.upper()}/range/{mult}/{unidad}/{desde}/{hasta}"
    params = {"adjusted": "true", "sort": "asc", "limit": 50000, "apiKey": key}
    salida = f"{simbolo.lower()}-{tf}.csv"
    n = 0
    with open(salida, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t_ms_utc", "open", "high", "low", "close", "volume"])
        while url:
            r = get(url, params)
            d = r.json()
            if r.status_code != 200 or "results" not in d:
                if r.status_code == 200 and d.get("resultsCount") == 0:
                    break  # rango sin datos
                print(f"  {simbolo}: respuesta inesperada ({r.status_code}): {d}")
                break
            w.writerows((x["t"], x["o"], x["h"], x["l"], x["c"], x["v"]) for x in d["results"])
            f.flush()  # lo ya bajado queda en disco aunque falle mas adelante
            n += len(d["results"])
            url = d.get("next_url")
            params = {"apiKey": key}
            if url and pausa:
                time.sleep(pausa)
    print(f"{simbolo.upper()} {tf}: {n} velas -> {salida}")


def main():
    ap = argparse.ArgumentParser(description="Descarga velas de Massive a CSV")
    ap.add_argument("args", nargs="+", help="uno o varios tickers seguidos de la temporalidad (ej: NVDA TSLA 5m)")
    ap.add_argument("--desde", default="2024-11-06", help="YYYY-MM-DD (por defecto 2024-11-06)")
    ap.add_argument("--hasta", default=datetime.date.today().isoformat(), help="YYYY-MM-DD (por defecto hoy)")
    ap.add_argument("--pausa", type=float, default=13, help="segundos entre peticiones paginadas (plan gratis: 13; 0 = sin espera)")
    a = ap.parse_args()

    if len(a.args) < 2:
        ap.error("indica al menos un ticker y la temporalidad, ej: python query2.py NVDA 5m")
    *tickers, tf = a.args
    parse_tf(tf)

    key = os.environ.get("MASSIVE_API_KEY") or os.environ.get("POLYGON_API_KEY")
    if not key:
        sys.exit('Falta la API key. En PowerShell:  $env:MASSIVE_API_KEY = "tu_key"')

    for i, t in enumerate(tickers):
        bajar(t, tf, a.desde, a.hasta, key, a.pausa)
        if a.pausa and i < len(tickers) - 1:
            time.sleep(a.pausa)


if __name__ == "__main__":
    main()
