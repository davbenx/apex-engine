"""Ogni serie di prezzo deve appartenere davvero alla societa' indicata dalla sigla."""
import json
from pathlib import Path

import pandas as pd
import pytest

from validation_suite.comparative_studies.apex_stocks_vs_etf_backtest import SAME_COMPANY, load_weekly_sp500

SUITE = Path(__file__).resolve().parents[1]
MAP = json.loads((SUITE / "pointintime_data" / "delisted_proxy_map.json").read_text())
# I prezzi completi dei titoli spariti non sono pubblicati: la licenza di alcune fonti non e' verificata.
# Servono solo a rifare i backtest di Apex, la dashboard non li usa. Vedi APEX_V2_SPEC.md §26.2.
FULL_PRICES = (SUITE / "comparative_studies" / "apex_stocks_data" / "sp500_ABMD_weekly.csv").exists()
needs_full_prices = pytest.mark.skipif(not FULL_PRICES, reason="prezzi completi non presenti in questa copia")
ACQUIRED = sorted(t for t, m in MAP.items() if m.get("successor") and t not in SAME_COMPANY)


@needs_full_prices
@pytest.mark.parametrize("ticker", ACQUIRED)
def test_acquired_company_never_uses_the_acquirer_prices(ticker):
    try:
        own, other = load_weekly_sp500(ticker), load_weekly_sp500(MAP[ticker]["successor"])
    except FileNotFoundError:
        return  # senza dati e' corretto: il titolo resta fuori dal paniere
    both = pd.concat([own, other], axis=1).dropna().pct_change().dropna()
    assert len(both) < 20 or both.corr().iloc[0, 1] < 0.98, f"{ticker} ha i prezzi di {MAP[ticker]['successor']}"


@needs_full_prices
def test_no_reused_ticker_inside_the_index_years():
    """Una sigla riassegnata si riconosce da salti assurdi mentre la societa' era nell'S&P 500."""
    snapshots = json.loads((SUITE / "pointintime_data" / "sp500_pointintime_snapshots.json").read_text())
    wrong = []
    for ticker in sorted(set().union(*snapshots.values())):
        years = [int(y) for y in snapshots if ticker in snapshots[y]]
        try:
            weekly = load_weekly_sp500(ticker.replace(".", "-"))
        except FileNotFoundError:
            continue
        jump = weekly.loc[f"{min(years)}":f"{max(years)}"].pct_change().max()
        if jump > 1.5:
            wrong.append((ticker, round(float(jump), 2)))
    assert wrong == []


@needs_full_prices
def test_index_coverage_is_almost_complete():
    """Il paniere si sceglie tra i titoli che erano davvero nell'indice, anche quelli poi spariti."""
    snapshots = json.loads((SUITE / "pointintime_data" / "sp500_pointintime_snapshots.json").read_text())
    prices = {}
    for ticker in set().union(*(m for y, m in snapshots.items() if int(y) >= 2012)):
        try:
            prices[ticker] = load_weekly_sp500(ticker)
        except FileNotFoundError:
            pass
    for year, members in snapshots.items():
        if int(year) < 2012:
            continue
        found = sum(t in prices and len(prices[t].loc[f"{year}-01-01":f"{year}-06-30"]) >= 11 for t in members)
        assert found / len(members) > (0.92 if int(year) < 2014 else 0.955), f"{year}: {found}/{len(members)}"


def test_pre_2002_bond_proxy_behaves_like_ief():
    """Prima del 2002 il sostituto di IEF deve avere volatilita' da 7-10 anni, non da trentennale."""
    folder = SUITE / "comparative_studies" / "apex_macro_extended_data"
    vol = lambda f: pd.read_csv(folder / f, index_col=0, parse_dates=True).iloc[:, 0].pct_change().std() * 52 ** 0.5
    assert vol("IEF_proxy_weekly.csv") == pytest.approx(vol("IEF_weekly.csv"), rel=0.25)
