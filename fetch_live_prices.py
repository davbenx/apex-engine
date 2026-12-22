"""
fetch_live_prices.py — Recupero programmato di prezzi live (Yahoo Finance).

Perché esiste: il fetch live a runtime dalla dashboard (Streamlit Community
Cloud) fallisce spesso perché Yahoo Finance limita/blocca il pool di IP
condivisi degli host cloud — la dashboard mostrava "Benchmark SPY non
raggiungibile" e i prezzi Convex ricadevano silenziosamente sui valori
segnaposto. Questo script gira invece su un runner GitHub Actions (IP non
condiviso con altri utenti Streamlit Cloud, stesso meccanismo già usato e
funzionante per backend.py/update_data.yml) e scrive un file cache che la
dashboard legge localmente — nessun fetch a runtime, nessuna esposizione al
rate-limit.

Esecuzione manuale: python fetch_live_prices.py
"""
import datetime
import json
import os
import urllib.request

CONVEX_TICKERS = {
    "NTSG": "NTSG.MI",
    "AVWS": "AVWS.DE",
    "DBMFE": "DBMFE.PA",   # BUG corretto: "DBMF" era il ticker US (NYSE Arca, iMGP DBi
                            # Managed Futures Strategy ETF, USD) usato come proxy del
                            # tutto diverso dalla vera quota UCITS (ISIN LU2951555403,
                            # EUR). DBMFE.PA (Euronext Paris) e' il vero ticker di
                            # quell'ISIN, confermato: EUR 123.43/quota, longName "iMGP
                            # DBi Managed Futures R EUR ETF" (fonte: Yahoo chart API +
                            # justETF/Euronext, ticker Bloomberg DBMFE:FP).
    "PPFB": "EGLN.L",      # BUG corretto: "PPFB" e' il vero ticker di iShares Physical
                            # Gold ETC (ISIN IE00B4ND3602, TER 0.12% - combacia), non di
                            # Invesco Physical Gold ETC (ISIN IE00B579F325) usato per
                            # errore fin dall'origine del progetto. EGLN.L (LSE, EUR)
                            # e' la quotazione dello stesso ISIN iShares, confermata
                            # EUR 74.00/quota — corrisponde al prezzo reale noto
                            # dell'utente, contro i ~EUR 367 del prodotto Invesco sbagliato.
    "WBTC": "WBTC-ETFP.MI",
}

# Stesso strumento, in euro, su un'altra borsa: si usa solo se ha una chiusura piu'
# recente (a dicembre 2026 NTSG.MI e' rimasto fermo per giorni su Yahoo).
FALLBACK_TICKERS = {"NTSG": ("NTSG.DE",), "PPFB": ("PPFB.DE",), "WBTC": ("WBTC.PA",)}

OUTPUT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "live_prices_cache.json")


def _fetch_chart(ticker, rng="5d", interval="1d"):
    url = f"https://query2.finance.yahoo.com/v8/finance/chart/{ticker}?range={rng}&interval={interval}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=10) as res:
        return json.loads(res.read().decode())


def _last_close(ticker):
    """(data, prezzo) dell'ultima chiusura disponibile."""
    result = _fetch_chart(ticker, rng="5d")["chart"]["result"][0]
    closes = result["indicators"]["quote"][0]["close"]
    ts, price = next((t, c) for t, c in zip(reversed(result["timestamp"]), reversed(closes)) if c is not None)
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).date(), float(price)


def fetch_convex_prices():
    prices = {}
    for key, ticker in CONVEX_TICKERS.items():
        quotes = []
        for candidate in (ticker, *FALLBACK_TICKERS.get(key, ())):
            try:
                quotes.append((*_last_close(candidate), candidate))
            except Exception as e:
                print(f"  {key:6s} ({candidate:14s}): ERRORE - {e}")
        if quotes:
            day, price, used = max(quotes, key=lambda q: q[0])  # a parita' di data vince la prima
            prices[key] = price
            print(f"  {key:6s} ({used:14s}): {price:.4f} del {day}")
    return prices


def fetch_spy_history(rng="10y"):
    try:
        data = _fetch_chart("SPY", rng=rng)
        result = data["chart"]["result"][0]
        timestamps = result["timestamp"]
        quote = result["indicators"]["quote"][0]
        history = []
        for ts, o, h, l, c in zip(timestamps, quote["open"], quote["high"], quote["low"], quote["close"]):
            if c is None:
                continue
            date = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%d")
            history.append({
                "date": date,
                "open": o if o is not None else c,
                "high": h if h is not None else c,
                "low": l if l is not None else c,
                "close": c,
            })
        print(f"  SPY: {len(history)} punti, {history[0]['date']} -> {history[-1]['date']}")
        return history
    except Exception as e:
        print(f"  SPY: ERRORE - {e}")
        return []


def main():
    print("[*] Recupero prezzi Convex...")
    convex_prices = fetch_convex_prices()
    print("[*] Recupero storico SPY...")
    spy_history = fetch_spy_history()

    existing_cache = {}
    if os.path.exists(OUTPUT_FILE):
        try:
            with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
                existing_cache = json.load(f)
        except Exception as e:
            print(f"[*] Impossibile leggere cache preesistente: {e}")

    merged_convex_prices = existing_cache.get("convex_prices", {})
    merged_convex_prices.update(convex_prices)

    if not spy_history and "spy_history" in existing_cache:
        spy_history = existing_cache["spy_history"]

    cache = {
        "fetched_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "convex_prices": merged_convex_prices,
        "spy_history": spy_history,
    }

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(cache, f, indent=2)

    ok_convex = len(merged_convex_prices) == len(CONVEX_TICKERS)
    ok_spy = len(spy_history) > 0
    print(f"\n[{'OK' if ok_convex and ok_spy else 'PARZIALE'}] Scritto {OUTPUT_FILE}: "
          f"{len(merged_convex_prices)}/{len(CONVEX_TICKERS)} prezzi Convex, "
          f"{len(spy_history)} punti SPY")


if __name__ == "__main__":
    main()
