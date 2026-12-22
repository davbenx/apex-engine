"""
portfolio_manager.py — Modulo di Sintesi e Integrazione Dual-Engine (APEX CONVEX)
==================================================================================
Principi Guida: Lean, Frictionless, Robusto.
Combina il motore tattico attivo (Apex Engine) con il motore strategico passivo (Convex Stack).
Consente l'aggiornamento dei parametri utente (campi compilabili salvati in config.json).
"""

from __future__ import annotations
import datetime
import json
import os
from typing import Dict, Any, Tuple
import pandas as pd
import numpy as np

import convex_engine

CONFIG_FILE = os.path.join(os.path.dirname(__file__), "config.json")
CONVEX_FILE = os.path.join(os.path.dirname(__file__), "convex_portfolio.json")

# Soglia di scostamento (punti percentuali) sopra la quale il segnale macro corrente
# e la composizione EFFETTIVAMENTE detenuta (fissata all'ultima decisione mensile
# eseguita) sono considerati "non ancora riallineati" — usata da page_apex.py e
# home_app.py per evitare di dichiarare "portafoglio allineato" nei giorni centrali
# del mese, quando i due possono divergere molto per disegno (decisione/esecuzione
# solo mensile, §6 di APEX_V2_SPEC.md) pur non essendoci ancora ordini in coda.
MID_CYCLE_DRIFT_THRESHOLD_PP = 10.0


def compute_apex_signal_drift_pct(open_positions: Dict[str, Any], signal_allocations: Dict[str, float]) -> float:
    """Scostamento massimo (punti percentuali) tra il peso Azioni/Crypto detenuto ORA
    in open_positions e quello richiesto dal segnale macro corrente signal_allocations.
    Unica fonte per questo calcolo — prima duplicato indipendentemente in page_apex.py
    e home_app.py, rischiando un disallineamento silenzioso tra le due pagine se una
    veniva aggiornata (es. per un bug fix) e l'altra no."""
    held_eq_pct = sum(
        v.get("weight", 0.0) * 100.0 for k, v in open_positions.items()
        if not v.get("is_crypto", False) and k not in ("GLD", "IEF")
    )
    held_cr_pct = sum(
        v.get("weight", 0.0) * 100.0 for k, v in open_positions.items() if v.get("is_crypto", False)
    )
    signal_allocations = signal_allocations or {}
    drift_eq = abs(signal_allocations.get("Equities", 0.0) - held_eq_pct)
    drift_cr = abs(signal_allocations.get("Crypto", 0.0) - held_cr_pct)
    return max(drift_eq, drift_cr)


ASSET_CLASSES_INFO = {
    "Azioni": {
        "color": "#3DDC97",
        "short_name": "Azioni",
        "svg": '<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="{style}"><polyline points="22 7 13.5 15.5 8.5 10.5 2 17"></polyline><polyline points="16 7 22 7 22 13"></polyline></svg>',
    },
    "Obbligazioni": {
        "color": "#4E80EE",
        "short_name": "Obbligazioni",
        "svg": '<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="{style}"><line x1="3" y1="21" x2="21" y2="21"></line><line x1="3" y1="10" x2="21" y2="10"></line><polyline points="5 6 12 3 19 6"></polyline><line x1="6" y1="10" x2="6" y2="21"></line><line x1="10" y1="10" x2="10" y2="21"></line><line x1="14" y1="10" x2="14" y2="21"></line><line x1="18" y1="10" x2="18" y2="21"></line></svg>',
    },
    "Futures gestiti": {
        "color": "#E07A5F",
        "short_name": "Futures gestiti",
        "svg": '<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="{style}"><circle cx="12" cy="12" r="10"></circle><polygon points="16.24 7.76 14.12 14.12 7.76 16.24 9.88 9.88 16.24 7.76"></polygon></svg>',
    },
    "Oro": {
        "color": "#E5B233",
        "short_name": "Oro",
        "svg": '<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" style="{style}"><polygon points="8.5 6 15.5 6 17 12 7 12" /><polygon points="2.5 13 9.5 13 11 19 1 19" /><polygon points="14.5 13 21.5 13 23 19 13 19" /></svg>',
    },
    "Cryptovalute": {
        "color": "#F7931A",
        "short_name": "Cryptovalute",
        "svg": '<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="{style}"><path d="M7 6h6a3 3 0 0 1 0 6H7zm0 6h7a3 3 0 0 1 0 6H7z"></path><line x1="10" y1="3" x2="10" y2="6"></line><line x1="14" y1="3" x2="14" y2="6"></line><line x1="10" y1="18" x2="10" y2="21"></line><line x1="14" y1="18" x2="14" y2="21"></line><line x1="7" y1="6" x2="7" y2="18"></line></svg>',
    },
    "Liquidità": {
        "color": "#8E877F",
        "short_name": "Liquidità",
        "svg": '<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="{style}"><rect x="2" y="6" width="20" height="12" rx="2"></rect><circle cx="12" cy="12" r="2.5"></circle><line x1="6" y1="12" x2="6.01" y2="12"></line><line x1="18" y1="12" x2="18.01" y2="12"></line></svg>',
    },
}

CONVEX_INSTRUMENTS_METADATA = {
    "NTSG": {
        "isin": "IE00077IIPQ8",
        "name": "WisdomTree Global Efficient Core UCITS ETF",
        "exchange": "Borsa Italiana (MIL)",
        "currency": "EUR",
        "ter": 0.0025,
        "tax_regime": "Plus 26% non compensabili; minus nello zainetto",
        "tax_type": "capitale",
        "target_weight": convex_engine.CONVEX_INSTRUMENTS["NTSG"]["target_weight"],
        "trim_threshold": None,
        "role": "Nucleo bilanciato globale a leva 1.5x (90% azionario globale + 60% Treasury USA tramite futures incorporati senza debito a margine)",
        "driver": "Equity Risk Premium + Term Premium con leva strutturale e rebalancing dividend yield.",
    },
    "AVWS": {
        "isin": "IE0003R87OG3",
        "name": "Avantis World Small Cap Value UCITS ETF",
        "exchange": "XETRA (FRA)",
        "currency": "EUR",
        "ter": 0.0039,
        "tax_regime": "Plus 26% non compensabili; minus nello zainetto",
        "tax_type": "capitale",
        "target_weight": convex_engine.CONVEX_INSTRUMENTS["AVWS"]["target_weight"],
        "trim_threshold": None,
        "role": "Fattore Small Cap Value globale (esposizione Dimensional factor: Size + Value + Profitability)",
        "driver": "Premio accademico al fattore Value su titoli a bassa capitalizzazione e alta redditività.",
    },
    "DBMFE": {
        "isin": "LU2951555403",
        "name": "iMGP DBi Managed Futures Strategy UCITS",
        "exchange": "Euronext Paris (PAR)",
        "currency": "EUR",
        "ter": 0.0075,
        "tax_regime": "Plus 26% non compensabili; minus nello zainetto",
        "tax_type": "capitale",
        "target_weight": convex_engine.CONVEX_INSTRUMENTS["DBMFE"]["target_weight"],
        "trim_threshold": None,
        "role": "Trend-following sistematico multi-asset anti-crisi (Crisis Alpha che replica i 20 maggiori CTA mondiali)",
        "driver": "Long/Short sistematico su 40+ futures (valute, tassi, materie prime, indici) non correlato all'azionario.",
    },
    "PPFB": {
        "isin": "IE00B4ND3602",
        "name": "iShares Physical Gold ETC",
        "exchange": "London Stock Exchange (LSE) / XETRA",
        "currency": "EUR",
        "ter": 0.0012,
        "tax_regime": "Reddito Diverso (compensa minusvalenze)",
        "tax_type": "diverso",
        "target_weight": convex_engine.CONVEX_INSTRUMENTS["PPFB"]["target_weight"],
        "trim_threshold": convex_engine.CONVEX_INSTRUMENTS["PPFB"]["tolerance_max"],
        "role": "Riserva di valore reale tangibile contro svalutazione monetaria e shock geopolitici sistemici",
        "driver": "Bene rifugio reale. Si vende l'eccesso solo oltre 1,75 volte il target, a fine trimestre.",
    },
    "WBTC": {
        "isin": "GB00BJYDH287",
        "name": "WisdomTree Physical Bitcoin",
        "exchange": "Borsa Italiana (MIL) / XETRA",
        "currency": "EUR",
        "ter": 0.0015,
        "tax_regime": "Reddito Diverso (compensa minusvalenze)",
        "tax_type": "diverso",
        "target_weight": convex_engine.CONVEX_INSTRUMENTS["WBTC"]["target_weight"],
        "trim_threshold": convex_engine.CONVEX_INSTRUMENTS["WBTC"]["tolerance_max"],
        "role": "Convessità asimmetrica monetaria digitale e riserva antifragile a scarsità assoluta",
        "driver": "Crescita asimmetrica. Si vende l'eccesso solo oltre 1,75 volte il target, a fine trimestre, usando lo zainetto fiscale.",
    },
}

def get_macro_class_svg(classe: str, size: int = 15, color: str = None, style: str = "") -> str:
    """Restituisce l'icona SVG vettoriale ufficiale e univoca per la classe di attivo."""
    inline_style = f"display:inline-block; vertical-align:middle; flex-shrink:0; {style}"
    c = str(classe).strip().lower()
    if "obbligazion" in c or "bond" in c or c.startswith("obblig"):
        key = "Obbligazioni"
    elif "azion" in c or "equity" in c or "stock" in c:
        key = "Azioni"
    elif "oro" in c or "gold" in c:
        key = "Oro"
    elif "btc" in c or "bitcoin" in c or "crypto" in c or "cryptovalute" in c:
        key = "Cryptovalute"
    elif "future" in c or "cta" in c or "managed" in c:
        key = "Futures gestiti"
    elif "liquid" in c or "cash" in c:
        key = "Liquidità"
    else:
        key = "Liquidità"

    info = ASSET_CLASSES_INFO.get(key, ASSET_CLASSES_INFO.get("Cryptovalute" if "btc" in key.lower() or "crypto" in key.lower() else "Liquidità"))
    use_color = color if color is not None else info["color"]
    return info["svg"].format(size=size, color=use_color, style=inline_style)


def get_class_color(classe: str) -> str:
    """Restituisce il colore univoco ufficiale per ciascuna classe di attivo."""
    c = str(classe).strip().lower()
    if "obbligazion" in c or "bond" in c or c.startswith("obblig"):
        return ASSET_CLASSES_INFO["Obbligazioni"]["color"]
    elif "azion" in c or "equity" in c or "stock" in c:
        return ASSET_CLASSES_INFO["Azioni"]["color"]
    elif "oro" in c or "gold" in c:
        return ASSET_CLASSES_INFO["Oro"]["color"]
    elif "btc" in c or "bitcoin" in c or "crypto" in c or "cryptovalute" in c:
        return ASSET_CLASSES_INFO["Cryptovalute"]["color"]
    elif "future" in c or "cta" in c or "managed" in c:
        return ASSET_CLASSES_INFO["Futures gestiti"]["color"]
    elif "liquid" in c or "cash" in c:
        return ASSET_CLASSES_INFO["Liquidità"]["color"]
    return ASSET_CLASSES_INFO["Liquidità"]["color"]


def clean_crypto_ticker(sym: Any) -> str:
    """Restituisce il solo ticker standard della cryptovaluta (es. BTC, ETH, SOL, LUNC).

    Rimuove suffissi di coppia come -USD e normalizza denominazioni estese (es. Bitcoin Core Ballast -> BTC).
    """
    if sym is None or pd.isna(sym):
        return ""
    s = str(sym).strip()
    s_upper = s.upper()
    if s_upper in ("BITCOIN", "BITCOIN CORE BALLAST", "BITCOIN CORE", "BTC-USD", "BTC", "CORE BALLAST", "BALLAST"):
        return "BTC"
    if s_upper in ("ETHEREUM", "ETH-USD", "ETH"):
        return "ETH"
    if s_upper in ("SOLANA", "SOL-USD", "SOL"):
        return "SOL"
    if s_upper.endswith("-USD"):
        return s_upper[:-4]
    return s



def get_default_convex_holdings_100k(prices: Dict[str, float] = None, target_capital: float = 100000.0) -> Dict[str, Any]:
    """
    Calcola le quote di default per un capitale standard di 100.000 € in Convex Stack
    allineato ai pesi target di convex_engine.CONVEX_INSTRUMENTS.
    La liquidita residua non allocata in quote intere viene assegnata alla cassa fino a raggiungere esattamente 100.000 €.
    """
    base_prices = {"NTSG": 28.69, "AVWS": 25.64, "DBMFE": 123.50, "PPFB": 75.15, "WBTC": 16.60}
    p = {**base_prices, **(prices or {})}
    
    target_weights = {k: v["target_weight"] for k, v in convex_engine.CONVEX_INSTRUMENTS.items()}
    shares = {}
    for k, w in target_weights.items():
        price = max(0.01, float(p.get(k, base_prices.get(k, 1.0))))
        shares[k] = int((target_capital * w) / price)
        
    invested = sum(shares[k] * float(p.get(k, base_prices.get(k, 1.0))) for k in shares)
    cash = max(0.0, target_capital - invested)
    return {
        "cash_eur": round(cash, 2),
        "holdings": {k: {"shares": float(shares[k]), "last_price": float(p.get(k, base_prices.get(k, 1.0)))} for k in shares},
        "last_updated": datetime.date.today().strftime("%Y-%m-%d")
    }


def load_config() -> Dict[str, Any]:
    """Carica la configurazione utente persistita o restituisce i valori standard."""
    defaults = {
        "apex_capital_eur": 100000.0,
        "convex_capital_eur": 100000.0,
        "monthly_pac_eur": 500.0,
        "pac_annual_growth": 0.04,
        "target_apex_ratio": 0.0,
        "target_convex_ratio": 1.0,
        "last_updated": "2026-09-14"
    }
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r") as f:
                data = json.load(f)
                defaults.update(data)
        except Exception:
            pass
    return defaults


def save_config(config_dict: Dict[str, Any]) -> bool:
    """Salva i parametri compilabili dell'utente in config.json."""
    try:
        with open(CONFIG_FILE, "w") as f:
            json.dump(config_dict, f, indent=4)
        return True
    except Exception:
        return False


def load_convex_portfolio(prices: Dict[str, float] = None) -> Dict[str, Any]:
    """Carica le posizioni attuali dei 5 asset in Convex Stack. Se assenti o vuote, restituisce il default istituzionale da 100k €."""
    if os.path.exists(CONVEX_FILE):
        try:
            with open(CONVEX_FILE, "r") as f:
                data = json.load(f)
                h = data.get("holdings", {})
                if bool(h) and (data.get("user_configured", False) or any(v.get("shares", 0.0) > 0 for v in h.values()) or float(data.get("cash_eur", 0.0)) > 0):
                    return data
        except Exception:
            pass
    return get_default_convex_holdings_100k(prices)


def save_convex_portfolio(data: Dict[str, Any]) -> bool:
    """Salva le posizioni di Convex Stack."""
    try:
        with open(CONVEX_FILE, "w") as f:
            json.dump(data, f, indent=4)
        return True
    except Exception:
        return False



# ==============================================================================
# METRICHE — calcolate dalle serie mensili, mai scritte a mano
# ==============================================================================
# Le serie sono in EURO e si rigenerano con:
#   Apex:   validation_suite/comparative_studies/apex_dashboard_stat_regeneration.py
#   Convex: validation_suite/comparative_studies/convex_netto_italia.py --scrivi
# "Netto" = tasse italiane pagate lungo il percorso, bollo compreso; per Convex anche
# la tassa che si pagherebbe vendendo tutto (Apex realizza gia' quasi tutto ogni anno).
# Lo Sharpe e' calcolato sul rendimento OLTRE la liquidita' in euro.
# La finestra recente (dal 2020-09) NON e' una prova fuori campione: i parametri di
# Apex sono stati ritoccati piu' volte guardandola. Vedi APEX_V2_SPEC.md §26.
RECENT_START = "2020-09-30"
LIVE_START = "2026-09-14"
SERIES_FILES = {
    "apex_gross": "apex_monthly_returns_extended_gross.csv",
    "apex_net": "apex_monthly_returns_extended.csv",
    "convex_gross": "convex_monthly_returns.csv",
    "convex_net": "convex_monthly_returns_net.csv",
    "cash": "cash_eur_monthly.csv",
}


def load_monthly_returns() -> pd.DataFrame:
    """Rendimenti mensili in euro di Apex, Convex e liquidita' (una colonna per serie)."""
    base_dir = os.path.dirname(__file__)
    series = {
        name: pd.read_csv(os.path.join(base_dir, fname), index_col=0, parse_dates=True).iloc[:, 0]
        for name, fname in SERIES_FILES.items()
    }
    # Convex riparte da zero a RECENT_START: chi inizia oggi non ha i trent'anni di
    # plusvalenze gia' maturate che renderebbero troppo bello il netto recente.
    fresh = pd.read_csv(os.path.join(base_dir, "convex_recent_returns.csv"), index_col=0, parse_dates=True)
    return pd.DataFrame({**series, "convex_gross_recent": fresh["gross"], "convex_net_recent": fresh["net"]})


def _max_drawdown(r: pd.Series) -> float:
    nav = pd.concat([pd.Series([1.0]), (1.0 + r).cumprod()])
    return float((nav / nav.cummax() - 1.0).min())


def _metrics(gross: pd.Series, net: pd.Series, cash: pd.Series, recent_pair=None) -> Dict[str, Any]:
    """recent_pair: serie (lorda, netta) del periodo recente, se diverse dalla coda di quelle storiche."""
    def stats(r: pd.Series) -> Dict[str, float]:
        excess = r - cash.reindex(r.index)
        cagr = float((1.0 + r).prod() ** (12.0 / len(r)) - 1.0)
        mdd = _max_drawdown(r)
        downside = float(np.sqrt((np.minimum(excess, 0.0) ** 2).mean()) * np.sqrt(12))
        return {
            "cagr": cagr, "volatility": float(r.std() * np.sqrt(12)),
            "sharpe": float(excess.mean() / r.std() * np.sqrt(12)),
            "sortino": float(excess.mean() * 12 / downside) if downside > 0 else 0.0,
            "max_drawdown": mdd, "calmar": cagr / -mdd if mdd < 0 else 0.0,
        }

    gross, net = gross.dropna(), net.dropna()
    recent_gross, recent_net = recent_pair or (gross.loc[RECENT_START:], net.loc[RECENT_START:])
    recent, recent_net = stats(recent_gross.dropna()), stats(recent_net.dropna())
    full, full_net = stats(gross), stats(net)
    end = gross.index[-1].year
    return {
        **{k: v for k, v in recent.items() if k != "cagr"},
        "cagr_gross": recent["cagr"], "cagr_net": recent_net["cagr"],
        "max_drawdown_storico": full["max_drawdown"], "max_drawdown_netto_recente": recent_net["max_drawdown"],
        "cagr_net_storico": full_net["cagr"], "sharpe_netto_storico": full_net["sharpe"],
        "max_drawdown_netto_storico": full_net["max_drawdown"],
        "test_period": f"2020–{end} ({len(gross.loc[RECENT_START:])} mesi)",
        "storico_period": f"{gross.index[0].year}–{end} ({len(gross)} mesi)",
        "storico_inizio": gross.index[0].year,
    }


def get_apex_metrics() -> Dict[str, Any]:
    """Metriche in euro di Apex: periodo recente (dal 2020-09) e storico completo."""
    r = load_monthly_returns()
    return {"name": "Apex Engine (Tattico)", **_metrics(r["apex_gross"], r["apex_net"], r["cash"])}


def get_convex_metrics() -> Dict[str, Any]:
    """Metriche in euro di Convex con i pesi di produzione e le regole reali (PAC, trim trimestrale)."""
    r = load_monthly_returns()
    leverage = sum(v["target_weight"] * max(1.0, v["equity_leg"] + v["bond_leg"])
                   for v in convex_engine.CONVEX_INSTRUMENTS.values())
    return {
        "name": "Convex Stack (Strategico PAC)", **_metrics(
            r["convex_gross"], r["convex_net"], r["cash"], (r["convex_gross_recent"], r["convex_net_recent"])),
        "embedded_leverage": f"Esposizione amplificata a {leverage:.3f}x senza debito personale",
    }


def get_combined_dual_engine_metrics(target_apex: float = None) -> Dict[str, Any]:
    """Metriche in euro del mix Apex/Convex alla quota obiettivo (default: config.json)."""
    if target_apex is None:
        target_apex = float(load_config()["target_apex_ratio"])
    r = load_monthly_returns()
    both = r.dropna(subset=["apex_gross", "convex_gross"])
    # Senza Apex nel mix si usano anche i mesi piu' recenti, che la sua serie non copre ancora.
    base = both if target_apex > 0 else r.dropna(subset=["convex_gross"]).fillna({"apex_gross": 0.0, "apex_net": 0.0})
    mix = {k: target_apex * base[f"apex_{k}"] + (1 - target_apex) * base[f"convex_{k}"] for k in ("gross", "net")}
    recent = base.loc[RECENT_START:]
    recent_mix = tuple(target_apex * recent[f"apex_{k}"] + (1 - target_apex) * recent[f"convex_{k}_recent"] for k in ("gross", "net"))
    m = _metrics(mix["gross"], mix["net"], r["cash"], recent_mix)
    apex, convex = (_metrics(both[f"{e}_gross"], both[f"{e}_net"], r["cash"]) for e in ("apex", "convex"))

    fresh = get_convex_metrics()

    def it(x: float) -> str:
        return f"{x * 100:.1f}%".replace(".", ",")

    m.update({
        "name": "APEX CONVEX",
        "correlation": float(both["apex_gross"].corr(both["convex_gross"])),
        "synergy_summary": (
            f"Al netto delle tasse italiane, dal {m['storico_inizio']} a oggi Convex da solo ha reso il {it(convex['cagr_net_storico'])} "
            f"l'anno con un calo massimo del {it(convex['max_drawdown_netto_storico'])}; Apex da solo il {it(apex['cagr_net_storico'])} "
            f"con un calo massimo del {it(apex['max_drawdown_netto_storico'])}. Apex compra e vende spesso e paga le tasse ogni anno; "
            f"Convex non vende quasi mai e le rimanda. Per questo l'obiettivo è {(1 - target_apex) * 100:.0f}% Convex e {target_apex * 100:.0f}% Apex. "
            f"Dal 2020 Apex ha reso il {it(apex['cagr_net'])} con un calo del {it(apex['max_drawdown_netto_recente'])}, "
            f"Convex il {it(fresh['cagr_net'])} con un calo del {it(fresh['max_drawdown_netto_recente'])}; ma le regole di Apex "
            "sono state scelte guardando proprio quegli anni."
        ),
    })
    return m


def compute_unified_portfolio(
    apex_val: float,
    convex_report: convex_engine.ConvexPortfolioReport,
    monthly_pac: float = 500.0,
    target_apex_ratio: float = 0.0,
    apex_allocations: Dict[str, float] = None
) -> Dict[str, Any]:
    """
    Consolida il patrimonio totale e genera la vista unificata ad alto livello.

    apex_allocations: pesi REALI correnti di Apex per classe, nella stessa scala
    0-100 di apex_data.json["allocations"] (es. {"Equities": 32.65, "Bonds": 0.0,
    "Gold": 0.0, "Crypto": 32.65, "Cash": 34.7}). Sommano sempre a 100 perché Apex
    non usa leva — a differenza di Convex, dove la leva incorporata di NTSG fa
    sommare l'esposizione nozionale oltre il 100% del capitale.
    Se None (dato live non disponibile), usa un fallback esplicito — MAI un dato
    fabbricato spacciato per reale.
    """
    APEX_ALLOC_FALLBACK_USED = apex_allocations is None
    if apex_allocations is None:
        # Fallback esplicito, solo se il dato live non è disponibile — non è
        # una stima di Apex, è un placeholder dichiarato tale a chi legge.
        apex_allocations = {"Equities": 65.0, "Bonds": 15.0, "Gold": 10.0, "Crypto": 10.0, "Cash": 0.0}
    convex_val = convex_report.total_value
    tot_wealth = apex_val + convex_val
    if tot_wealth <= 0:
        tot_wealth = 1.0

    current_apex_w = apex_val / tot_wealth
    current_convex_w = convex_val / tot_wealth

    # Se Apex è sotto il target (es. < 40%), consiglia di dirigere parte del PAC
    # verso Apex; altrimenti versa normalmente in Convex Stack sull'asset più
    # sottopesato (la stessa logica di convex_engine.evaluate_convex_stack).
    smart_flow_note = ""
    smart_flow_destination = "Convex Stack"
    split = f"{current_apex_w*100:.1f}% Apex / {current_convex_w*100:.1f}% Convex"
    balanced = abs(current_apex_w - target_apex_ratio) <= 0.05
    equilibrio_note = f"I due motori sono in equilibrio ({split})." if balanced else f"Oggi hai {split}."
    if monthly_pac <= 0:
        # Nessun versamento impostato per questo mese — non c'è nulla da
        # consigliare (né qui né sotto: convex_report.pac_action è None in
        # questo caso, va gestito esplicitamente per non andare in crash).
        smart_flow_destination = "Nessuno"
        smart_flow_note = "Nessun versamento PAC impostato per questo mese — nessuna azione da consigliare."
    elif current_apex_w < (target_apex_ratio - 0.05):
        smart_flow_destination = "Apex Engine (o metà e metà)"
        smart_flow_note = (
            f"Apex Engine è sottopesato ({current_apex_w*100:.1f}% contro un obiettivo del {target_apex_ratio*100:.1f}%). "
            f"Versa la rata mensile di {monthly_pac:.0f} € su Apex Engine (oppure metà e metà) "
            f"per riequilibrare l'allocazione tramite nuovi apporti di liquidità."
        )
    elif convex_report.pac_action is not None:
        smart_flow_note = (
            f"{equilibrio_note} "
            f"Versa l'intera rata di {monthly_pac:.0f} € su Convex Stack, acquistando "
            f"{convex_report.pac_action.recommended_asset} ({convex_report.pac_action.estimated_shares} quote)."
        )
    else:
        # monthly_pac > 0 ma pac_action è comunque None (es. tutti gli
        # strumenti già al target esatto) — non c'è nulla da consigliare, non
        # è un errore da nascondere con un crash.
        smart_flow_note = f"{equilibrio_note} Nessun asset risulta sottopesato al momento."

    if current_apex_w > target_apex_ratio + 0.05:
        smart_flow_note += (
            f" Apex pesa {current_apex_w*100:.0f}% contro un obiettivo del {target_apex_ratio*100:.0f}%: sposta l'eccesso "
            f"({(current_apex_w - target_apex_ratio) * tot_wealth:,.0f} €) su Convex quando Apex è in liquidità, così non realizzi plusvalenze."
        ).replace(",", ".")

    # Raggi X aggregati delle macro-asset class su tutto il patrimonio.
    # Apex: pesi REALI correnti (v. apex_allocations sopra) — mai sommano oltre
    # il 100% del capitale Apex, perché Apex non usa leva. Possono includere
    # una quota di Cash reale anche ampia (fino al 100% nei bear market macro).
    apex_eq  = apex_val * (apex_allocations.get("Equities", 0.0) / 100.0)
    apex_bd  = apex_val * (apex_allocations.get("Bonds", 0.0) / 100.0)
    apex_gld = apex_val * (apex_allocations.get("Gold", 0.0) / 100.0)
    apex_cr  = apex_val * (apex_allocations.get("Crypto", 0.0) / 100.0)
    apex_cash = apex_val * (apex_allocations.get("Cash", 0.0) / 100.0)

    # Convex: da convex_report.macro_exposure. Queste 5 categorie sommano a
    # ~122.5% del capitale Convex (NON un bug — è la leva 1.5x di NTSG,
    # interamente incorporata nell'ETF, nessun debito a margine personale).
    conv_eq  = convex_val * convex_report.macro_exposure["Azionario Globale (Large/Mid + Small SCV)"]
    conv_bd  = convex_val * convex_report.macro_exposure["Obbligazionario Governativo (Treasury Futures)"]
    conv_cta = convex_val * convex_report.macro_exposure["Managed Futures (Crisis Alpha CTA)"]
    conv_gld = convex_val * convex_report.macro_exposure["Oro Fisico (Riserva Reale)"]
    conv_cr  = convex_val * convex_report.macro_exposure.get("Cryptovalute (Convessità Asimmetrica)", 0.0)
    conv_cash = convex_val * convex_report.macro_exposure.get("Liquidità Cassa", 0.0)

    macro_breakdown = {
        "Azioni": (apex_eq + conv_eq) / tot_wealth,
        "Obbligazioni": (apex_bd + conv_bd) / tot_wealth,
        "Futures gestiti": conv_cta / tot_wealth,
        "Oro": (apex_gld + conv_gld) / tot_wealth,
        "Cryptovalute": (apex_cr + conv_cr) / tot_wealth,
    }
    # Liquidità reale (mai negativa) ed esposizione nozionale totale (può
    # legittimamente superare il 100% per via della leva incorporata di Convex)
    # sono due numeri concettualmente diversi — non vanno confusi in un'unica
    # voce "resto" che prima si azzerava silenziosamente quando negativa.
    idle_cash_pct = (apex_cash + conv_cash) / tot_wealth
    total_notional_pct = sum(macro_breakdown.values()) + idle_cash_pct

    return {
        "total_wealth_eur": tot_wealth,
        "apex_value_eur": apex_val,
        "convex_value_eur": convex_val,
        "apex_weight": current_apex_w,
        "convex_weight": current_convex_w,
        "target_apex_ratio": target_apex_ratio,
        "smart_flow_destination": smart_flow_destination,
        "smart_flow_note": smart_flow_note,
        "macro_breakdown": macro_breakdown,
        "idle_cash_pct": idle_cash_pct,
        "total_notional_pct": total_notional_pct,
        "apex_allocation_is_fallback": APEX_ALLOC_FALLBACK_USED
    }


def _history_frame(returns: pd.Series) -> pd.DataFrame:
    df = pd.DataFrame({"return": returns})
    df["value"] = (1.0 + returns).cumprod() * 100.0
    return df


def _add_drawdown(df: pd.DataFrame) -> pd.DataFrame:
    df["roll_max"] = df["value"].cummax()
    df["drawdown"] = (df["value"] / df["roll_max"] - 1.0) * 100.0
    return df


def load_apex_contiguous_history() -> pd.DataFrame:
    """Serie storica lorda di Apex in euro, proseguita con l'operativita' reale dal 14/09/2026.

    Dal 14/09 al 22/12/2026 legge apex_live_eur_2026.csv: ricostruito dallo storico git con
    il cambio applicato solo alla quota investita (la liquidita' era in euro, a tasso zero).
    Dopo, equity.json: in dollari, convertito col cambio salvato ogni giorno da backend.py.
    Le voci senza cambio non si mostrano.
    Restituisce ['return', 'value', 'roll_max', 'drawdown']."""
    df = _history_frame(load_monthly_returns()["apex_gross"].dropna())
    eq_file = os.path.join(os.path.dirname(__file__), "equity.json")
    try:
        with open(eq_file, "r") as f:
            history = json.load(f).get("history", [])
    except (OSError, ValueError):
        history = []
    past = pd.read_csv(os.path.join(os.path.dirname(__file__), "apex_live_eur_2026.csv"), index_col=0, parse_dates=True)["value"]
    live = {
        pd.Timestamp(h["date"]): h["value"] / h["eur_usd"] for h in history
        if pd.Timestamp(h.get("date", LIVE_START)) >= past.index[-1] and h.get("value", 0) > 0 and h.get("eur_usd")
    }
    s = past
    if live:
        new = pd.Series(live).sort_index()
        s = pd.concat([past.iloc[:-1] if new.index[0] == past.index[-1] else past, new / new.iloc[0] * past.iloc[-1]])
    s = s / s.iloc[0] * df["value"].iloc[-1]
    return _add_drawdown(pd.concat([df, pd.DataFrame({"return": s.pct_change().fillna(0.0), "value": s})]))


def load_convex_contiguous_history() -> pd.DataFrame:
    """Serie storica lorda di Convex in euro, con i pesi di produzione.
    Restituisce ['return', 'value', 'roll_max', 'drawdown']."""
    return _add_drawdown(_history_frame(load_monthly_returns()["convex_gross"].dropna()))


def load_combined_monthly_history(target_apex: float = 0.50, target_convex: float = 0.50) -> pd.DataFrame:
    """Serie lorda in euro del mix, sui mesi comuni ai motori con quota maggiore di zero."""
    r = load_monthly_returns()
    parts = [(w, r[c]) for w, c in ((target_apex, "apex_gross"), (target_convex, "convex_gross")) if w > 0]
    if not parts:
        return pd.DataFrame()
    mix = pd.concat([w * s for w, s in parts], axis=1).dropna().sum(axis=1)
    return _add_drawdown(_history_frame(mix))


def load_monthly_benchmark_spy(start_date=None) -> pd.Series:
    """
    Storico mensile dell'S&P 500 in EURO con dividendi reinvestiti (1986–2026), da file locale.
    Garantisce allineamento temporale al 100%, zero latenza e zero chiamate di rete a runtime.
    """
    base_dir = os.path.dirname(__file__)
    path = os.path.join(base_dir, "spy_monthly_history.csv")
    if not os.path.exists(path):
        return pd.Series(dtype=float)
    try:
        df = pd.read_csv(path, index_col=0, parse_dates=True)
        s = df["Close"].dropna()
        if start_date is not None:
            start_ts = pd.to_datetime(start_date)
            s = s[s.index >= start_ts]
        return s
    except Exception:
        return pd.Series(dtype=float)




if __name__ == "__main__":
    cfg = load_config()
    holdings = {
        "NTSG": 500, "AVWS": 300, "DBMFE": 1000, "PPFB": 150, "WBTC": 75
    }
    prices = {"NTSG": 100.0, "AVWS": 50.0, "DBMFE": 25.0, "PPFB": 50.0, "WBTC": 100.0}
    c_rep = convex_engine.evaluate_convex_stack(holdings, prices, monthly_pac_eur=cfg["monthly_pac_eur"])
    unified = compute_unified_portfolio(cfg["apex_capital_eur"], c_rep, cfg["monthly_pac_eur"], cfg["target_apex_ratio"])

    print("Test rapido portfolio_manager.py:")
    print(f"Patrimonio Totale Consolidato: € {unified['total_wealth_eur']:,.2f}")
    print(f"Allocazione Attuale: Apex {unified['apex_weight']*100:.1f}% | Convex {unified['convex_weight']*100:.1f}%")
    print("[OK] portfolio_manager.py operativo con successo!")


