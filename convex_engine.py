"""
convex_engine.py — Motore Quantitativo Istituzionale Convex Stack (Versione UCITS)
===================================================================================
Principi Guida: Lean, Frictionless, Robusto.
Unione tra rigore matematico istituzionale e massima semplicità operativa retail.

Specifiche Strutturali:
  - 100% Capitale Versato (Zero debito a margine personale).
  - 5 Strumenti UCITS/ETC armonizzati con ISIN verificati.
  - Leva implicita: NTSG vale 1,5x (90% azioni mondiali + 60% Treasury tramite futures).
  - Esposizione Nozionale Totale = 122.5% del capitale.
  - Ribilanciamento a costo fiscale zero tramite PAC mensile ("Water-Filling").
  - Monitoraggio delle soglie di Trim asimmetriche con compensazione minusvalenze (ETC).
"""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple, Any
import numpy as np
import pandas as pd

# ==============================================================================
# PARAMETRI STRUTTURALI CONVEX STACK (5 ASSET UCITS)
# ==============================================================================
# Pesi 45/15/25/7,5/7,5. Riverificati il 22/12/2026 al NETTO delle tasse italiane, in euro,
# 1990-2026 (validation_suite/comparative_studies/convex_netto_italia.py): nessuna
# combinazione provata ha un rapporto rendimento/rischio migliore in modo significativo.
# Unica fonte per pesi e soglie: dashboard, promemoria e backtest leggono da qui.
TRIM_MULTIPLE = 1.75  # oro e Bitcoin: si vende l'eccesso solo oltre 1,75 volte il target, a fine trimestre
MIN_ORDER_EUR = 500.0  # sotto questa cifra non si apre un secondo ordine: commissioni e fatica inutili

CONVEX_INSTRUMENTS = {
    "NTSG": {
        "name": "WisdomTree Global Efficient Core",
        "ticker": "NTSG.MI",
        "isin": "IE00077IIPQ8",  # verificato: justETF/WisdomTree, quotazione EUR Borsa Italiana, TER 0.25% (combacia)
        "target_weight": 0.45,       # 45% del capitale in cassa
        "tolerance_min": 0.40,       # Banda min: 40%
        "tolerance_max": 0.50,       # Banda max: 50%
        "ter": 0.0025,               # 0.25% annuo
        "tax_type": "REDDITO_CAPITALE", # ETF: le plus non si compensano, le minus entrano nello zainetto
        "asset_class": "Azionario Globale + Obbligazionario a Leva",
        "equity_leg": 0.90,          # 45% * 0.90 = 40.5% esposizione azionaria
        "bond_leg": 0.60,            # 45% * 0.60 = 27.0% esposizione obbligazionaria
    },
    "AVWS": {
        "name": "Avantis World Small Cap Value",
        "ticker": "AVWS.DE",
        "isin": "IE0003R87OG3",  # verificato: justETF/Avantis, quotazione Xetra, TER 0.39% (combacia)
        "target_weight": 0.15,       # 15% del capitale
        "tolerance_min": 0.10,
        "tolerance_max": 0.20,
        "ter": 0.0039,               # 0.39% annuo
        "tax_type": "REDDITO_CAPITALE", # ETF
        "asset_class": "Small Cap Value Equity",
        "equity_leg": 1.00,
        "bond_leg": 0.00,
    },
    "DBMFE": {
        "name": "iMGP DBi Managed Futures",
        "ticker": "DBMFE.PA",         # BUG corretto: "DBMF" era il ticker US (NYSE Arca,
                                      # iMGP DBi Managed Futures Strategy ETF, USD) usato
                                      # come proxy per il prezzo live — un prodotto
                                      # diverso dalla vera quota UCITS (ISIN LU2951555403,
                                      # EUR), stesso schema di leva/strategia ma NAV e
                                      # valuta differenti. DBMFE.PA (Euronext Paris) e' il
                                      # vero ticker di questo ISIN, verificato: EUR
                                      # 123.43/quota, longName "iMGP DBi Managed Futures R
                                      # EUR ETF" (Yahoo chart API; ticker Bloomberg
                                      # DBMFE:FP, fonte justETF/Euronext).
        "isin": "LU2951555403",
        "target_weight": 0.25,       # 25% del capitale
        "tolerance_min": 0.20,
        "tolerance_max": 0.30,
        "ter": 0.0075,               # 0.75% annuo
        "tax_type": "REDDITO_CAPITALE", # Fondo/ETF UCITS
        "asset_class": "Protezione Attiva nelle Crisi (Trend Following)",
        "equity_leg": 0.00,
        "bond_leg": 0.00,
    },
    "PPFB": {
        "name": "iShares Physical Gold ETC",
        "ticker": "EGLN.L",          # BUG corretto: "PPFB" e' letteralmente il ticker reale di
                                      # iShares Physical Gold ETC (ISIN IE00B4ND3602, TER 0.12%
                                      # gia' presente qui - combacia), non di Invesco Physical
                                      # Gold ETC (ISIN IE00B579F325, usato per errore fin
                                      # dall'origine del progetto). EGLN.L e' la quotazione LSE
                                      # in EUR dello stesso ISIN iShares (confermato fetchable,
                                      # ~EUR 74/quota, verificato contro il prezzo reale noto
                                      # dell'utente). SGLN.L e' l'alternativa in GBp.
        "isin": "IE00B4ND3602",
        "target_weight": 0.075,      # 7.5% del capitale
        "tolerance_min": 0.045,
        "tolerance_max": 0.075 * TRIM_MULTIPLE,
        "ter": 0.0012,               # 0.12% annuo
        "tax_type": "REDDITO_DIVERSO", # ETC: COMPENSA MINUSVALENZE!
        "asset_class": "Oro Fisico (Riserva Reale)",
        "equity_leg": 0.00,
        "bond_leg": 0.00,
    },
    "WBTC": {
        "name": "WisdomTree Physical Bitcoin",
        "ticker": "WBTC-ETFP.MI",    # BUG corretto: "BTC-USD" dava il prezzo grezzo di Bitcoin
                                      # (decine di migliaia di $), non il prezzo per quota
                                      # dell'ETP (frazione di BTC). Verificato: WBTC-ETFP.MI
                                      # (Borsa Italiana, stesso ISIN GB00BJYDH287) e' realmente
                                      # quotabile via Yahoo, ~EUR 16/quota, plausibile.
        "isin": "GB00BJYDH287",
        "target_weight": 0.075,      # 7.5% del capitale
        "tolerance_min": 0.035,
        "tolerance_max": 0.075 * TRIM_MULTIPLE,
        "ter": 0.0015,               # 0.15% annuo
        "tax_type": "REDDITO_DIVERSO", # ETP: COMPENSA MINUSVALENZE!
        "asset_class": "Bitcoin (Crescita Asimmetrica)",
        "equity_leg": 0.00,
        "bond_leg": 0.00,
    }
}

@dataclass
class ConvexAssetStatus:
    key: str
    name: str
    isin: str
    target_weight: float
    current_shares: float
    current_price: float
    current_value: float
    current_weight: float
    weight_diff: float              # target_weight - current_weight (positivo = sottopesato)
    tolerance_min: float
    tolerance_max: float
    is_underweight: bool
    is_overweight: bool
    requires_trim: bool
    trim_amount_eur: float
    tax_type: str


@dataclass
class PACOrder:
    asset: str
    name: str
    price: float
    shares: int
    amount_eur: float
    weight_after: float


@dataclass
class PACAction:
    recommended_asset: str          # lo strumento piu' lontano dal target, in proporzione
    asset_name: str
    deposit_amount_eur: float
    estimated_price: float
    estimated_shares: int
    remaining_cash: float
    reason: str
    orders: List[PACOrder] = field(default_factory=list)  # tutti gli acquisti, dal piu' urgente


@dataclass
class ConvexPortfolioReport:
    total_value: float
    assets: Dict[str, ConvexAssetStatus]
    pac_action: Optional[PACAction]
    trim_alerts: List[Dict[str, Any]]
    macro_exposure: Dict[str, float]
    ter_weighted: float


def split_deposit(values: Dict[str, float], targets: Dict[str, float], deposit: float) -> Dict[str, float]:
    """Divide un versamento riempiendo prima lo strumento piu' lontano dal target (in proporzione),
    poi il successivo, fino a esaurirlo: nessuno supera gli altri. Una rata piccola va quindi tutta
    su uno strumento, una somma grande si divide. Gli ordini sotto MIN_ORDER_EUR vengono accorpati."""
    chosen = sorted((k for k in targets if targets[k] > 0), key=lambda k: values[k] / targets[k])
    while chosen:
        # Livello comune valore/target raggiunto comprando solo i primi n strumenti
        for n in range(1, len(chosen) + 1):
            level = (deposit + sum(values[k] for k in chosen[:n])) / sum(targets[k] for k in chosen[:n])
            if n == len(chosen) or level <= values[chosen[n]] / targets[chosen[n]]:
                break
        amounts = {k: level * targets[k] - values[k] for k in chosen[:n]}
        small = [k for k in chosen[1:n] if amounts[k] < MIN_ORDER_EUR]
        if not small:
            return amounts
        chosen.remove(min(small, key=amounts.get))
    return {}


def evaluate_convex_stack(
    current_holdings: Dict[str, float],      # {sym: shares}
    market_prices: Dict[str, float],         # {sym: price_in_eur}
    monthly_pac_eur: float = 500.0,
    cash_balance: float = 0.0,
    instruments: Optional[Dict[str, Any]] = None
) -> ConvexPortfolioReport:
    """
    Valuta lo stato di Convex Stack, calcola i pesi, genera la raccomandazione PAC
    e identifica eventuali alert di Trim/Ribilanciamento.

    instruments: set di strumenti da usare al posto di CONVEX_INSTRUMENTS (5
    strumenti di produzione) — usato dai test per scenari con prezzi/pesi
    diversi senza duplicare la logica di valutazione.
    """
    instruments = instruments if instruments is not None else CONVEX_INSTRUMENTS
    total_val = cash_balance
    values = {}

    for k in instruments:
        # max(0.0, ...) come difesa: quote/prezzi negativi (input malformato o
        # una fonte prezzi futura non passata dalla UI, che già vieta i negativi
        # con min_value=0.0) non devono produrre pesi/valori negativi a valle.
        shares = max(0.0, float(current_holdings.get(k, 0.0)))
        px = max(0.0, float(market_prices.get(k, 1.0)))
        val = shares * px
        values[k] = val
        total_val += val

    actual_total_val = total_val
    denom = total_val if total_val > 0 else 1.0

    asset_status = {}
    trim_alerts = []

    for k, info in instruments.items():
        # max(0.0, ...) come difesa: quote/prezzi negativi (input malformato o
        # una fonte prezzi futura non passata dalla UI, che già vieta i negativi
        # con min_value=0.0) non devono produrre pesi/valori negativi a valle.
        shares = max(0.0, float(current_holdings.get(k, 0.0)))
        px = max(0.0, float(market_prices.get(k, 1.0)))
        val = values[k]
        w_cur = val / denom
        w_tgt = info["target_weight"]
        diff = w_tgt - w_cur  # Positivo = sottopesato (deficit), usato per display/trim (weight_diff sotto)
        # (la scelta degli acquisti usa invece lo scostamento in PROPORZIONE al target: v. split_deposit)
        is_under = w_cur < info["tolerance_min"]
        is_over = w_cur > info["tolerance_max"]
        req_trim = False
        trim_eur = 0.0

        # Il trim (vendita forzata) scatta SOLO per gli strumenti a Reddito
        # Diverso (WBTC/PPFB), mai per Reddito di Capitale (NTSG/AVWS/DBMFE) —
        # coerente con research/convex/convex_operational_rules.py ("trim rule
        # only ever applied to WBTC/PPFB per this task's scope"), il backtest
        # validato che ha prodotto le metriche ufficiali di questo progetto.
        # BUG corretto: prima scattava per qualunque strumento sopra banda,
        # generando un consiglio di vendita che l'app stessa segnalava come
        # fiscalmente svantaggioso (ritenuta 26% non compensabile) — un
        # consiglio che il backtest validato non ha mai eseguito.
        if is_over and info["tax_type"] == "REDDITO_DIVERSO":
            req_trim = True
            excess_eur = (w_cur - w_tgt) * total_val
            trim_eur = max(0.0, excess_eur)

            tax_note = (
                "Plusvalenza COMPENSABILE con minusvalenze pregresse, comprese quelle degli ETF (Reddito Diverso ETC/ETP). "
                f"Vendi l'eccesso solo se a fine trimestre il peso supera il {info['tolerance_max']*100:.2f}% (1,75 volte il target)."
            )

            trim_alerts.append({
                "asset": k,
                "name": info["name"],
                "current_weight": w_cur,
                "threshold_max": info["tolerance_max"],
                "excess_eur": trim_eur,
                "shares_to_sell": int(trim_eur / px) if px > 0 else 0,
                "tax_note": tax_note,
                "urgency": "ALTA" if k == "WBTC" and w_cur > info["tolerance_max"] else "MEDIA"
            })

        asset_status[k] = ConvexAssetStatus(
            key=k,
            name=info["name"],
            isin=info["isin"],
            target_weight=w_tgt,
            current_shares=shares,
            current_price=px,
            current_value=val,
            current_weight=w_cur,
            weight_diff=diff,
            tolerance_min=info["tolerance_min"],
            tolerance_max=info["tolerance_max"],
            is_underweight=is_under,
            is_overweight=is_over,
            requires_trim=req_trim,
            trim_amount_eur=trim_eur,
            tax_type=info["tax_type"]
        )

    # --------------------------------------------------------------------------
    # ALGORITMO PAC WATER-FILLING: Zero calcoli manuali per l'investitore
    # --------------------------------------------------------------------------
    # BUG corretto (24/12/2026, segnalato dall'utente): l'intero versamento andava su un solo
    # strumento qualunque fosse la cifra: una somma grande finiva tutta sull'oro.
    pac_action = None
    if monthly_pac_eur > 0:
        amounts = split_deposit(values, {k: i["target_weight"] for k, i in instruments.items()}, monthly_pac_eur)
        orders = []
        for k, amount in amounts.items():
            px = max(0.0, float(market_prices.get(k, 1.0)))
            n_shares = int(amount // px) if px > 0 else 0
            orders.append(PACOrder(k, instruments[k]["name"], px, n_shares, n_shares * px,
                                   (values[k] + n_shares * px) / (total_val + monthly_pac_eur)))
        if orders:
            first = orders[0]
            reason = (
                f"{first.asset} è il più lontano dal target (peso attuale {asset_status[first.asset].current_weight*100:.1f}% "
                f"vs target {instruments[first.asset]['target_weight']*100:.1f}%). "
            )
            reason += ("Il versamento è diviso per avvicinare tutti al target, senza vendere nulla."
                       if len(orders) > 1 else
                       "Il versamento su questo strumento riequilibra il portafoglio a costo fiscale zero.")
            pac_action = PACAction(
                recommended_asset=first.asset,
                asset_name=first.name,
                deposit_amount_eur=monthly_pac_eur,
                estimated_price=first.price,
                estimated_shares=first.shares,
                remaining_cash=monthly_pac_eur - sum(o.amount_eur for o in orders),
                reason=reason,
                orders=orders,
            )

    # --------------------------------------------------------------------------
    # SCOMPOSIZIONE RAGGI X DELL'ESPOSIZIONE MACRO AGGREGATA
    # --------------------------------------------------------------------------
    # NTSG: 90% Equity + 60% Treasuries
    ntsg_val = values.get("NTSG", 0.0)
    avws_val = values.get("AVWS", 0.0)
    dbmf_val = values.get("DBMFE", 0.0)
    gold_val = values.get("PPFB", 0.0)
    btc_val  = values.get("WBTC", 0.0)

    equity_tot = (ntsg_val * 0.90) + avws_val
    bonds_tot  = (ntsg_val * 0.60)
    cta_tot    = dbmf_val
    gld_tot    = gold_val
    cr_tot     = btc_val
    cash_tot   = cash_balance

    macro_exposure = {
        "Azionario Globale (Large/Mid + Small SCV)": equity_tot / denom,
        "Obbligazionario Governativo (Treasury Futures)": bonds_tot / denom,
        "Managed Futures (Crisis Alpha CTA)": cta_tot / denom,
        "Oro Fisico (Riserva Reale)": gld_tot / denom,
        # BUG corretto: esisteva anche una chiave "Bitcoin (Convessità Asimmetrica)"
        # duplicata con lo stesso identico valore — mai letta da nessun chiamante
        # (portfolio_manager.compute_unified_portfolio la usava solo come fallback
        # irraggiungibile dietro questa chiave), puro rischio di disallineamento
        # silenzioso se in futuro una delle due copie viene aggiornata e l'altra no.
        "Cryptovalute (Convessità Asimmetrica)": cr_tot / denom,
        "Liquidità Cassa": cash_tot / denom,
        "Esposizione Nozionale Totale": (equity_tot + bonds_tot + cta_tot + gld_tot + cr_tot + cash_tot) / denom
    }

    # TER ponderato reale
    ter_weighted = sum(asset_status[k].current_weight * instruments[k]["ter"] for k in asset_status)

    return ConvexPortfolioReport(
        total_value=actual_total_val,
        assets=asset_status,
        pac_action=pac_action,
        trim_alerts=trim_alerts,
        macro_exposure=macro_exposure,
        ter_weighted=ter_weighted
    )


# ==============================================================================
# TEST RAPIDO DI INTEGRITÀ UNITARIA
# ==============================================================================
if __name__ == "__main__":
    print("Test rapido convex_engine.py:")
    holdings_example = {
        "NTSG": 585,    # es. a 100€ = 58.500€
        "AVWS": 390,    # es. a 50€  = 19.500€
        "DBMFE": 1300,  # es. a 25€  = 32.500€
        "PPFB": 195,    # es. a 50€  =  9.750€
        "WBTC": 97.5    # es. a 100€ =  9.750€
    }
    prices_example = {
        "NTSG": 100.0, "AVWS": 50.0, "DBMFE": 25.0, "PPFB": 50.0, "WBTC": 100.0
    }

    rep = evaluate_convex_stack(holdings_example, prices_example, monthly_pac_eur=500.0)
    print(f"Valore Totale Convex: € {rep.total_value:,.2f}")
    print(f"TER Ponderato: {rep.ter_weighted*100:.3f}%")
    print(f"Esposizione Nozionale Totale: {rep.macro_exposure['Esposizione Nozionale Totale']*100:.1f}%")
    print(f"Azione PAC Consigliata: Compra {rep.pac_action.recommended_asset} ({rep.pac_action.estimated_shares} quote)")
    print("convex_engine.py operativo con successo!")
