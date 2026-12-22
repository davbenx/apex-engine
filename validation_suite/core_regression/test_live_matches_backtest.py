"""Le regole che tengono allineati operativita' reale, backtest e dashboard (audit 22/12/2026)."""
import datetime
import json

import numpy as np
import pandas as pd
import pytest

import backend
import convex_engine
import convex_telegram_reminder
import portfolio_manager


def _daily(start, prices, adj=None):
    idx = pd.bdate_range(start, periods=len(prices))
    return pd.DataFrame({"Close": prices, "AdjClose": prices if adj is None else adj}, index=idx, dtype=float)


def test_signal_uses_only_completed_weeks_and_total_return():
    df = _daily("2026-12-14", range(100, 107), adj=range(90, 97))  # lun 14 -> mar 22 dicembre
    out = backend.completed_weeks(df, datetime.datetime(2026, 12, 22, 23))
    assert out.index[-1] == pd.Timestamp("2026-12-18")
    assert out["Close"].iloc[-1] == 94.0, "il segnale deve usare il prezzo con dividendi"
    assert df["Close"].iloc[-1] == 106.0, "i prezzi per gli ordini non si toccano"
    friday = backend.completed_weeks(df, datetime.datetime(2026, 12, 18, 23))
    assert friday.index[-1] == pd.Timestamp("2026-12-18")


def test_dividends_enter_the_nav_exactly_once():
    # prezzo fermo a 100, stacco di 2 il terzo giorno: rettificato prima = 98
    df = _daily("2026-12-14", [100, 100, 100, 100], adj=[98, 98, 100, 100])
    f = backend.dividend_factors({"KO": df}, "2026-12-15")
    assert f["KO"] == pytest.approx(100 / 98)
    assert backend.dividend_factors({"KO": df}, "2026-12-16")["KO"] == pytest.approx(1.0)
    pf = {"nav_usd": 1000.0, "open_positions": {"KO": {"entry_price": 100.0, "current_price": 100.0, "weight": 0.5}}}
    assert backend.mark_to_market_and_compound_nav(pf, {"KO": 100.0}, f) == pytest.approx(1000 * (1 + 0.5 * (100 / 98 - 1)))


def test_idle_cash_earns_the_euro_rate_on_the_uninvested_share():
    pf = {"nav_usd": 1000.0, "open_positions": {}}
    data = {backend.CASH_TICKER: _daily("2026-12-14", [140.0]), "EURUSD=X": _daily("2026-12-14", [1.10])}
    assert backend.cash_return_usd(pf, data) == 0.0  # prima volta: solo riferimento
    data = {backend.CASH_TICKER: _daily("2026-12-15", [140.14]), "EURUSD=X": _daily("2026-12-15", [1.10])}
    r = backend.cash_return_usd(pf, data)
    assert r == pytest.approx(0.001)
    assert backend.mark_to_market_and_compound_nav(pf, {}, None, r) == pytest.approx(1001.0)
    invested = {"nav_usd": 1000.0, "open_positions": {"KO": {"entry_price": 1.0, "current_price": 1.0, "weight": 0.75}}}
    assert backend.mark_to_market_and_compound_nav(invested, {"KO": 1.0}, None, r) == pytest.approx(1000.25)


def test_equity_curve_stores_todays_exchange_rate(tmp_path, monkeypatch):
    path = tmp_path / "equity.json"
    path.write_text(json.dumps({"history": [{"date": "2026-12-15", "value": 100.0, "live": True}]}))
    monkeypatch.setattr(backend, "EQUITY_FILE", str(path))
    backend.update_equity_curve(101.0, "2026-12-16", 1.12)
    old, today = json.loads(path.read_text())["history"]
    assert "eur_usd" not in old and today["eur_usd"] == 1.12


def _run_main(tmp_path, monkeypatch, now, state, trend):
    """Esegue backend.main() senza rete, con prezzi sintetici in salita (trend>0) o in discesa."""
    class FakeDatetime(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return now
    monkeypatch.setattr(backend.datetime, "datetime", FakeDatetime)
    for name in ("APEX_DATA_FILE", "PORTFOLIO_FILE", "EQUITY_FILE"):
        monkeypatch.setattr(backend, name, str(tmp_path / f"{name}.json"))
    (tmp_path / "APEX_DATA_FILE.json").write_text(json.dumps(state["data"]))
    (tmp_path / "PORTFOLIO_FILE.json").write_text(json.dumps(state["pf"]))
    (tmp_path / "EQUITY_FILE.json").write_text(json.dumps({"history": []}))
    monkeypatch.setattr(backend, "send_telegram_alert", lambda *a, **k: False)

    def fake_batch(tickers, max_workers=1, desc="", period="2y"):
        idx = pd.bdate_range(end=now.date(), periods=1300)
        out = {}
        for i, t in enumerate(tickers):
            noise = np.random.default_rng(i).normal(0, 0.004, len(idx))
            out[t] = pd.DataFrame({"Close": 100 * np.exp(np.cumsum(noise + trend))}, index=idx)
            out[t]["AdjClose"] = out[t]["Close"]
        return out
    monkeypatch.setattr(backend, "fetch_bulk_parallel", fake_batch)
    monkeypatch.setattr(backend, "get_sp500_tickers", lambda: [f"T{i}" for i in range(30)])
    monkeypatch.setattr(backend, "fetch_sector_map", lambda t, max_workers=1: {})
    backend.main()
    return {"data": json.loads((tmp_path / "APEX_DATA_FILE.json").read_text()),
            "pf": json.loads((tmp_path / "PORTFOLIO_FILE.json").read_text())}


def test_positions_change_only_with_the_monthly_decision(tmp_path, monkeypatch):
    """Il segnale puo' girare a meta' mese; pesi in vigore e posizioni no. Bitcoin compreso."""
    held = {"Equities": 0.0, "Bonds": 0.0, "Gold": 0.0, "Crypto": 40.0, "Cash": 60.0}
    state = {
        "data": {"allocations": held, "v2_state": {"hysteresis": {"Crypto": True}, "basket": [], "last_decision_month": "2026-10"}},
        "pf": {"v2_migrated": True, "nav_usd": 1000.0, "trade_history": [], "open_positions": {
            "BTC": {"entry_price": 100.0, "current_price": 100.0, "weight": 0.4, "is_crypto": True, "entry_date": "2026-10-26"}}},
    }
    # mercoledi' 11 novembre 2026: tutto in discesa, il segnale e' spento
    out = _run_main(tmp_path, monkeypatch, datetime.datetime(2026, 11, 11, 23), state, trend=-0.002)
    assert out["data"]["signal_allocations"]["Crypto"] == 0.0
    assert out["data"]["allocations"] == held
    assert "BTC" in out["pf"]["open_positions"] and not out["pf"]["pending_orders"]

    # ultimo venerdi' del mese: decide; lunedi': esegue
    out = _run_main(tmp_path, monkeypatch, datetime.datetime(2026, 11, 27, 23), out, trend=-0.002)
    assert [o["ticker"] for o in out["pf"]["pending_orders"]] == ["BTC"]
    assert "BTC" in out["pf"]["open_positions"]
    out = _run_main(tmp_path, monkeypatch, datetime.datetime(2026, 11, 30, 23), out, trend=-0.002)
    assert out["pf"]["open_positions"] == {} and out["data"]["allocations"]["Cash"] == 100.0


def test_uptrend_opens_fifteen_stocks_and_only_bitcoin_as_crypto(tmp_path, monkeypatch):
    state = {"data": {"v2_state": {"hysteresis": {}, "basket": [], "last_decision_month": "2026-10"}},
             "pf": {"v2_migrated": True, "nav_usd": 1000.0, "trade_history": [], "open_positions": {}}}
    out = _run_main(tmp_path, monkeypatch, datetime.datetime(2026, 11, 27, 23), state, trend=0.002)
    out = _run_main(tmp_path, monkeypatch, datetime.datetime(2026, 11, 30, 23), out, trend=0.002)
    pos = out["pf"]["open_positions"]
    assert sum(p["weight"] for p in pos.values()) == pytest.approx(out["data"]["allocations"]["Cash"] * -0.01 + 1, abs=1e-3)
    assert {t for t, p in pos.items() if p["is_crypto"]} <= {"BTC"}
    assert len([t for t in pos if t.startswith("T")]) == 15


def test_backtest_equity_return_ignores_the_same_week_signal():
    """Guardia contro il ritorno della fuga: il rendimento dipende dal peso gia' in vigore."""
    path = backend.os.path.join(backend.os.path.dirname(backend.os.path.abspath(backend.__file__)),
                                "validation_suite", "comparative_studies", "apex_dashboard_stat_regeneration.py")
    code = open(path, encoding="utf-8").read()
    assert 'if held_equity <= 0:\n            basket_ret = 0.0' in code
    assert 'if alloc.get("Equities", 0) <= 0' not in code


def test_reminder_matches_engine_weights():
    text = convex_telegram_reminder.build_message()
    for key, info in convex_engine.CONVEX_INSTRUMENTS.items():
        line = next(l for l in text.splitlines() if l.startswith(f"• {key} "))
        assert line.endswith(f": {info['target_weight'] * 100:.1f}%"), line
    for key in ("PPFB", "WBTC"):
        assert f"{convex_engine.CONVEX_INSTRUMENTS[key]['tolerance_max'] * 100:.2f}%" in text


def test_metrics_come_from_the_series_and_net_is_below_gross():
    r = portfolio_manager.load_monthly_returns()
    m = portfolio_manager.get_convex_metrics()
    recent = r["convex_gross_recent"].dropna()  # parte da zero: niente plusvalenze ereditate
    assert recent.index[0] == pd.Timestamp(portfolio_manager.RECENT_START)
    assert m["cagr_gross"] == pytest.approx((1 + recent).prod() ** (12 / len(recent)) - 1)
    for metrics in (m, portfolio_manager.get_apex_metrics(), portfolio_manager.get_combined_dual_engine_metrics(0.5)):
        assert metrics["cagr_net"] < metrics["cagr_gross"]
        assert metrics["max_drawdown_storico"] <= metrics["max_drawdown"] + 1e-12 < 0


def test_mix_with_zero_apex_is_exactly_convex():
    mix = portfolio_manager.load_combined_monthly_history(0.0, 1.0)
    pd.testing.assert_series_equal(mix["return"], portfolio_manager.load_convex_contiguous_history()["return"], check_names=False)


def test_home_metrics_with_zero_apex_equal_convex():
    home, convex = portfolio_manager.get_combined_dual_engine_metrics(0.0), portfolio_manager.get_convex_metrics()
    for key in ("cagr_gross", "cagr_net", "sharpe", "max_drawdown", "max_drawdown_storico", "test_period"):
        assert home[key] == pytest.approx(convex[key]) if key != "test_period" else home[key] == convex[key]


def test_live_equity_is_shown_in_euro(tmp_path, monkeypatch):
    real_open = open
    p = tmp_path / "equity.json"
    p.write_text(json.dumps({"history": [
        {"date": "2026-10-01", "value": 999.0},                     # periodo ricostruito: ignorata
        {"date": "2027-01-04", "value": 110.0, "eur_usd": 1.10},
        {"date": "2027-01-05", "value": 110.0, "eur_usd": 1.00},
        {"date": "2027-01-06", "value": 500.0}]}))                  # senza cambio: non si mostra
    monkeypatch.setattr("builtins.open", lambda f, *a, **k: real_open(p if str(f).endswith("equity.json") else f, *a, **k))
    df = portfolio_manager.load_apex_contiguous_history()
    assert df.index[-1] == pd.Timestamp("2027-01-05") and df.index.is_unique
    assert df["return"].iloc[-1] == pytest.approx(0.10)
    assert abs(df.loc["2026-09-14":"2027-01-04", "return"]).max() < 0.05, "nessuno scalino al raccordo"
