"""
convex_netto_italia.py — Quale portafoglio conviene a un residente in Italia, al
netto delle tasse, con le regole operative reali di Convex Stack.

Simula in euro, mese per mese: capitale iniziale 100.000 €, PAC mensile versato
sullo strumento piu' sottopesato, nessuna vendita tranne il trim trimestrale di oro
e Bitcoin oltre 1,75 volte il target. Il valore netto di ogni mese e' quello che
resterebbe vendendo tutto: quindi la tassa differita e' compresa.

Fiscalita' (regime amministrato, dicembre 2026): 26%; plus degli ETF mai compensabili,
minus degli ETF nello zainetto (4 anni); ETC oro ed ETP Bitcoin compensano;
bollo 0,2% annuo. Prudenza: NTSG e' trattato tutto al 26%, senza la quota al 12,5%.

Dati: eur_data/pannello_mensile_eur.csv, rendimenti mensili in EUR al netto dei costi
dei fondi e delle ritenute interne, 1990-07 -> 2026-11:
  WLD   azioni sviluppate: Fama-French fino al 2012-01, poi URTH
  SCV   small cap value: Fama-French (-1,2%/anno di costi) fino al 2019-09, poi 65% AVUV + 35% DISVX
  NTSG  90% WLD + 60% Treasury 7-10 anni finanziati a breve (contro NTSG.MI reale: correlazione 0,91)
  MF    managed futures come DBMFE, cioe' NON coperti dal cambio: AQR TSMOM fino al 2007 portato a
        rendimento e volatilita' del BTOP50 (gestori veri, dopo le commissioni), fondi reali
        (RYMFX, AQMIX, ABYIX, PQTIX, AMFAX) fino al 2019-05, poi DBMF. Contro DBMFE vero,
        2025-04 -> 2026-11: +40,4% contro +41,4%, correlazione 0,91
  MFH   gli stessi coperti in euro, come la classe MFEH
  GLD   oro spot/futures, poi GLD;  BTC  Bitcoin spot, solo dal 2014-10
  BND   Treasury 7-10 anni coperti EUR;  SPX  S&P 500 total return
Cambio: BIS. Tasso a breve: FRED IR3TIB01DEM156N.
Limite: prima del 2007 i mesi di MF vengono dal modello; media e volatilita' dai gestori veri.

Uso:  python convex_netto_italia.py            confronto a video
      python convex_netto_italia.py --scrivi   rigenera anche le serie della dashboard
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "validation_suite" / "framework"))

from convex_engine import CONVEX_INSTRUMENTS, TRIM_MULTIPLE
from metrics import cagr, max_drawdown
from tax_engine import STAMP_DUTY, _settle

EUR_DATA = Path(__file__).parent / "eur_data"
COLUMN_OF = {"NTSG": "NTSG", "AVWS": "SCV", "DBMFE": "MF", "PPFB": "GLD", "WBTC": "BTC"}
TRIMMABLE = {"GLD", "BTC"}
TRADE_COST = 0.001


def load_panel() -> tuple[pd.DataFrame, pd.Series]:
    panel = pd.read_csv(EUR_DATA / "pannello_mensile_eur.csv", index_col=0, parse_dates=True)
    cash = pd.read_csv(EUR_DATA / "cambio_e_liquidita_mensile.csv", index_col=0, parse_dates=True)["CASH_EUR"]
    return panel, cash.reindex(panel.index)


def production_weights() -> dict[str, float]:
    return {COLUMN_OF[k]: v["target_weight"] for k, v in CONVEX_INSTRUMENTS.items()}


def simulate_pac(returns: pd.DataFrame, weights: dict[str, float], initial=100_000.0, monthly=500.0,
                 growth=0.04, taxed=True, trim_multiple=TRIM_MULTIPLE) -> pd.Series:
    """Rendimenti mensili (time-weighted, il PAC non li altera) del portafoglio gestito con le regole reali.
    Uno strumento senza dati (Bitcoin prima del 2014-10) non viene comprato: il suo peso va agli altri."""
    cols = list(weights)
    r = returns[cols].to_numpy()
    target = np.array([weights[c] for c in cols])
    can_trim = np.array([c in TRIMMABLE for c in cols])
    types = {c: "REDDITO_DIVERSO" if c in TRIMMABLE else "REDDITO_CAPITALE" for c in cols}
    value, cost, pool = np.zeros(len(cols)), np.zeros(len(cols)), {}
    out, previous, start = [], 0.0, returns.index[0].year

    for t, when in enumerate(returns.index):
        live = ~np.isnan(r[t])
        w = target * live / (target * live).sum()
        cash_in = initial if t == 0 else monthly * (1 + growth) ** (when.year - start)
        if t == 0:
            buy = w * cash_in
        else:  # tutto sullo strumento col deficit relativo piu' grande (come convex_engine)
            deficit = np.where(w > 0, 1 - value / (value.sum() + cash_in) / np.where(w > 0, w, 1), -np.inf)
            buy = np.zeros(len(cols))
            buy[int(np.argmax(deficit))] = cash_in
        value, cost = value + buy * (1 - TRADE_COST), cost + buy
        value = value * (1 + np.nan_to_num(r[t]))
        if taxed:
            value = value * (1 - STAMP_DUTY / 12)

        if when.month % 3 == 0:
            total = value.sum()
            excess = np.where(can_trim & (w > 0) & (value > trim_multiple * w * total), value - w * total, 0.0)
            if excess.sum() > 0:
                sold = excess / np.maximum(value, 1e-12)
                gains = dict(zip(cols, sold * (value - cost)))
                tax = _settle({k: g for k, g in gains.items() if g}, types, pool, when.year) if taxed else 0.0
                value, cost = value - excess, cost * (1 - sold)
                proceeds = excess.sum() * (1 - TRADE_COST) - tax
                need = np.maximum(w * (value.sum() + proceeds) - value, 0)
                bought = need / need.sum() * proceeds
                value, cost = value + bought, cost + bought

        latent = _settle(dict(zip(cols, value - cost)), types, dict(pool), when.year) if taxed else 0.0
        nav = value.sum() - latent
        out.append(nav / (previous + cash_in) - 1)
        previous = nav
    return pd.Series(out, returns.index)


def summary(x: pd.Series, cash: pd.Series, taxed=True) -> dict:
    excess = x - cash.reindex(x.index) * ((1 - 0.26) if taxed else 1)
    return {"CAGR %": cagr(x) * 100, "Sharpe": excess.mean() / x.std() * 12 ** 0.5,
            "MaxDD %": max_drawdown(x) * 100, "Calmar": cagr(x) / -max_drawdown(x)}


def main(write: bool) -> None:
    panel, cash = load_panel()
    chosen = production_weights()
    candidates = {
        "Convex in produzione": chosen,
        "45/10/25/15/5 (piu' oro, meno BTC)": {"NTSG": .45, "SCV": .10, "MF": .25, "GLD": .15, "BTC": .05},
        "Trend meta' coperto EUR": {"NTSG": .45, "SCV": .15, "MF": .125, "MFH": .125, "GLD": .075, "BTC": .075},
        "45/10/30/10/5": {"NTSG": .45, "SCV": .10, "MF": .30, "GLD": .10, "BTC": .05},
        "45/10/25/12,5/7,5": {"NTSG": .45, "SCV": .10, "MF": .25, "GLD": .125, "BTC": .075},
        "Solo azioni mondo": {"WLD": 1.0},
    }
    for a, b in (("1990-07", "2012-12"), ("2013-01", "2026-11"), ("2020-09", "2026-11"), ("1990-07", "2026-11")):
        table = {k: summary(simulate_pac(panel.loc[a:b], w), cash) for k, w in candidates.items()}
        print(f"\nNETTO, se si vendesse tutto — {a} -> {b}")
        print(pd.DataFrame(table).T.round(2).to_string())
    if write:
        gross = simulate_pac(panel, chosen, taxed=False)
        net = simulate_pac(panel, chosen)
        gross.to_csv(REPO_ROOT / "convex_monthly_returns.csv")
        net.to_csv(REPO_ROOT / "convex_monthly_returns_net.csv")
        fresh = panel.loc["2020-09":]  # chi parte da zero nel periodo recente
        pd.DataFrame({"gross": simulate_pac(fresh, chosen, taxed=False), "net": simulate_pac(fresh, chosen)}).to_csv(
            REPO_ROOT / "convex_recent_returns.csv")
        cash.to_csv(REPO_ROOT / "cash_eur_monthly.csv")
        print(f"\n[*] Serie della dashboard rigenerate: {len(gross)} mesi, fino a {gross.index[-1].date()}")


if __name__ == "__main__":
    main("--scrivi" in sys.argv)
