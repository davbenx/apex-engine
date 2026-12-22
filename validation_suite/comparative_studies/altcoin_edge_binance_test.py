"""
altcoin_edge_binance_test.py — Le altcoin danno un vantaggio reale? (22/12/2026)

Rifa' la prova del motore Crypto Frontier Venture su dati indipendenti: tutte le
coppie USDT di Binance, comprese quelle ritirate (LUNA, FTT, ...), con l'universo
dei token piu' scambiati scelto ogni mese con i soli dati disponibili allora.

Perche' i risultati di CRYPTO_VENTURE_SPEC.md non valgono:
  1. la "Top 25" era scelta sulla liquidita' MEDIANA DI TUTTA LA STORIA: nel 2019
     si compravano i token che sarebbero diventati grandi dopo;
  2. 16 file di prezzo su 132 non corrispondono al token (APT, ARB, UNI, SUI, PEPE, TON, TIA...:
     omonimi su Yahoo, o storia mescolata con un omonimo);
  3. il volume Yahoo e' gia' in dollari e veniva rimoltiplicato per il prezzo.

Risultati (ottobre 2018 - dicembre 2026). Guadagno medio per operazione oltre BTC, lordo:
  25 token scelti col senno di poi          +20%   (t = 3,1)
  top 10 / 25 / 50 / 100 dell'epoca         +4% / +4% / +9% / +15%   (t = 0,9 / 0,9 / 1,9 / 2,7)
I t ignorano che le operazioni cadono negli stessi pochi periodi. Contando tutti i segnali
e ricampionando per trimestre, l'intervallo al 90% comprende sempre lo zero (top 25:
+5%, da -3% a +12%) e token presi A CASO negli stessi giorni rendono quasi uguale (+4%):
il guadagno viene dalla salita generale delle altcoin, non dalla selezione.

Netto (0,4% per lato, tasse 33%), rendimento annuo contro solo BTC con lo stesso filtro:
              top 10   top 25   top 50   top 100   solo BTC
  2018-2021     62,9     66,5     68,9     117,3       50,3
  2022-2026     -0,9     -7,4      0,7       1,3        6,1
Il guadagno e' tutto nel 2020-21. Una quota del 2,5-10% dentro Convex non migliora lo
Sharpe in modo affidabile (probabilita' 16-49%). Decisione: niente altcoin.

Uso:  python altcoin_edge_binance_test.py [cartella_cache] [top_n]
      (il primo avvio scarica circa 50 MB da data-api.binance.vision: 3 minuti)
"""
from __future__ import annotations

import json
import pickle
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))
import crypto_frontier_venture_engine as venture  # noqa: E402

API = "https://data-api.binance.vision/api/v3/"
NOT_ALTCOINS = set("USDC BUSD TUSD PAX USDP USDS USDSB SUSD UST USTC DAI FDUSD EUR GBP AUD BKRW IDRT BIDR TRY RUB BRL "
                   "NGN UAH ZAR EURI AEUR USD1 XUSD BFUSD USDE RLUSD PYUSD VAI PAXG XAUT WBTC WBETH BETH WETH STETH "
                   "BNSOL U KGST".split())
REAL_TOKENS_ENDING_LIKE_LEVERAGED = {"JUP", "SYRUP"}


def _get(path):
    for attempt in range(4):
        try:
            request = urllib.request.Request(API + path, headers={"User-Agent": "Mozilla/5.0"})
            return json.loads(urllib.request.urlopen(request, timeout=30).read())
        except urllib.error.HTTPError as e:
            if e.code in (400, 404):
                return []
        except OSError:
            pass
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Binance non risponde: {path}")


def _daily(symbol):
    rows, start = [], 1_502_000_000_000
    while True:
        page = _get(f"klines?symbol={symbol}&interval=1d&startTime={start}&limit=1000")
        rows += [[k[0], *map(float, k[1:5]), float(k[7])] for k in page]
        if len(page) < 1000:
            return symbol, rows
        start = page[-1][0] + 1


def load_binance(cache: Path) -> dict[str, pd.DataFrame]:
    """OHLC + volume in USDT. Un buco oltre 3 giorni o un salto oltre 4 volte tra chiusura e
    apertura (LUNA -> LUNA 2.0, ridenominazioni) apre una serie nuova."""
    file = cache / "binance_usdt_daily.pkl"
    if not file.exists():
        cache.mkdir(parents=True, exist_ok=True)
        symbols = [s["symbol"] for s in _get("exchangeInfo?permissions=SPOT")["symbols"] if s["quoteAsset"] == "USDT"]
        with ThreadPoolExecutor(16) as pool:
            file.write_bytes(pickle.dumps(dict(pool.map(_daily, symbols))))
    out = {}
    for symbol, rows in pickle.loads(file.read_bytes()).items():
        base = symbol[:-4]
        leveraged = base.endswith(("UP", "DOWN", "BULL", "BEAR")) and base not in REAL_TOKENS_ENDING_LIKE_LEVERAGED
        if not rows or base in NOT_ALTCOINS or leveraged:
            continue
        df = pd.DataFrame(rows, columns=["t", "Open", "High", "Low", "Close", "Volume"])
        df.index = pd.to_datetime(df.pop("t"), unit="ms").dt.normalize()
        df = df[~df.index.duplicated()]
        new = (df.index.to_series().diff().dt.days > 3) | (np.log(df.Open / df.Close.shift(1)).abs() > np.log(4))
        for i, (_, part) in enumerate(df.groupby(new.cumsum())):
            if len(part) >= 30:
                out[f"{base}{f'_{i}' if i else ''}-USD"] = part
    return out


def point_in_time_matrices(data, cfg, top_n):
    """Matrici del motore, ma universo = top_n per volume mediano a 90 giorni, fissato a inizio mese."""
    m = venture.precompute_market_matrices(data, cfg)
    idx = m["df_close"].index
    rank = m["df_vol"].rolling(90, min_periods=30).median().rank(axis=1, ascending=False)
    eligible = rank.groupby([idx.year, idx.month]).transform("first").shift(1) <= top_n
    cfg.universe_mode = "ALL_LIQUID"
    m["active_universe"] = list(eligible.columns[eligible.any()])
    m["df_dollar_vol_med20"] = m["df_vol"].rolling(20).median().where(eligible, 0)
    close = m["df_close"].where(eligible)
    count = close.notna().sum(axis=1).replace(0, np.nan)
    excess30 = m["df_close"].pct_change(30, fill_method=None).where(eligible).sub(m["btc_c"].pct_change(30), axis=0)
    m["breadth_series"] = ((close > m["df_sma20w"]).sum(axis=1) / count * 100).fillna(0)
    m["rs_spread_30"] = ((excess30 > 0).sum(axis=1) / count * 100).fillna(0)
    m["eligible"] = eligible
    return m


def _stats(nav):
    r = nav.resample("ME").last().pct_change().dropna()
    years = (nav.index[-1] - nav.index[0]).days / 365.25
    return (f"{((nav.iloc[-1] / nav.iloc[0]) ** (1 / years) - 1) * 100:6.1f}%/anno, Sharpe {r.mean() / r.std() * 12 ** .5:4.2f}, "
            f"calo max {(nav / nav.cummax() - 1).min() * 100:5.1f}%")


def main(cache: Path, top_n: int):
    data = load_binance(cache)
    print(f"Serie Binance: {len(data)} (top {top_n} dell'epoca)")
    for label, bps, taxed in (("lordo, 0,1% per lato", 10, False), ("netto, 0,4% per lato e tasse 33%", 40, True)):
        cfg = venture.CryptoVentureConfig(slippage_bps=bps, tax_rate=0.33)
        m = point_in_time_matrices(data, cfg, top_n)
        alt = venture.run_crypto_venture_backtest(m, cfg, tax_enabled=taxed)
        only_btc = dict(m, breadth_series=m["breadth_series"] * 0 - 1)
        btc = venture.run_crypto_venture_backtest(only_btc, cfg, tax_enabled=taxed)["equity_curve"]
        print(f"\n{label}")
        for a, b in (("2018-10", "2026-12"), ("2018-10", "2021-12"), ("2022-01", "2026-12")):
            print(f"  {a} -> {b}  altcoin {_stats(alt['equity_curve'].loc[a:b])} | solo BTC {_stats(btc.loc[a:b])}")
        if taxed:
            continue
        trades = {}
        for t in alt["completed_trades"]:  # vendita parziale + chiusura = una sola operazione
            row = trades.setdefault((t.symbol, t.entry_date), [0.0, 0.0, None])
            row[0] += t.pnl_val
            row[1] = max(row[1], t.invested_amount)
            row[2] = t.exit_date
        price = m["btc_c"]
        excess = np.array([p / inv - (price.asof(end) / price.asof(start) - 1) for (_, start), (p, inv, end) in trades.items()])
        print(f"  {len(excess)} operazioni, media oltre BTC {excess.mean() * 100:.1f}%, "
              f"t = {excess.mean() / excess.std(ddof=1) * len(excess) ** .5:.2f}, mediana {np.median(excess) * 100:.1f}%")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else REPO_ROOT / "research" / "binance_cache",
         int(sys.argv[2]) if len(sys.argv) > 2 else 25)
