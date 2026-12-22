"""
tax_engine.py — simulazione della tassazione italiana su un portafoglio a
pesi target verso cui si ribilancia periodicamente, tassando SOLO la
porzione effettivamente venduta ad ogni ribilanciamento (mai l'intera
posizione per un aggiustamento parziale di peso — stesso principio del bug
di produzione corretto in backend.py, APEX_V2_SPEC.md §8.8).

Estratta da kelly_backtest.py (`_apply_italian_tax`) perche' generica —
nessuna dipendenza da Kelly Stack — e riusata da tre script indipendenti in
validation_suite/comparative_studies/. Unica differenza rispetto
all'originale: `tax_types` qui e' obbligatorio (l'originale aveva un
fallback implicito ai nomi delle sleeve di Kelly Stack, che non ha senso
per un modulo generico — kelly_backtest.py mantiene quel fallback nel
proprio wrapper `_apply_italian_tax`, per compatibilita' con le proprie
chiamate interne).
"""
from __future__ import annotations
from typing import Dict, Optional

import pandas as pd

TAX_RATE_ITALY_FLAT = 0.26  # aliquota unica su redditi di capitale e redditi diversi
TAX_RATE_GOVT = 0.125       # titoli di Stato italiani / white list (e la quota corrispondente degli ETF)
GOVT_LOSS_FRACTION = TAX_RATE_GOVT / TAX_RATE_ITALY_FLAT  # le minus sui titoli di Stato valgono il 48,08%
LOSS_CARRY_YEARS = 4        # una minus si usa nell'anno in cui nasce e nei quattro successivi
STAMP_DUTY = 0.002          # bollo (o IVAFE) annuo sul controvalore
US_DIVIDEND_TAX = 1 - 0.85 * (1 - TAX_RATE_ITALY_FLAT)  # 15% USA (W-8BEN) + 26% sul netto frontiera = 37,1%

TAX_TYPES = ("REDDITO_CAPITALE", "REDDITO_DIVERSO", "TITOLI_STATO")


def _settle(gains: Dict[str, float], tax_types: Dict[str, str], pool: Dict[int, float], year: int) -> float:
    """Imposta su un insieme di vendite simultanee; aggiorna lo zainetto `pool` (anno -> minus residue).

    Regola italiana (regime amministrato):
      - plus di ETF/fondi = redditi di CAPITALE: tassate sempre per intero, mai compensabili;
      - minus di ETF/fondi = redditi DIVERSI: entrano nello zainetto come quelle di azioni/ETC/ETP;
      - plus di azioni/ETC/ETP = redditi DIVERSI: si compensano con lo zainetto, prima le minus piu' vecchie.
    """
    for y in [y for y in pool if y < year - LOSS_CARRY_YEARS]:
        del pool[y]
    tax, losses, offsettable = 0.0, 0.0, 0.0
    for k, gain in gains.items():
        govt = tax_types[k] == "TITOLI_STATO"
        if gain < 0:
            losses += -gain * (GOVT_LOSS_FRACTION if govt else 1.0)
        elif tax_types[k] == "REDDITO_DIVERSO":
            offsettable += gain
        else:
            tax += gain * (TAX_RATE_GOVT if govt else TAX_RATE_ITALY_FLAT)
    if losses > 0:
        pool[year] = pool.get(year, 0.0) + losses
    for y in sorted(pool):
        used = min(pool[y], offsettable)
        pool[y] -= used
        offsettable -= used
    return tax + offsettable * TAX_RATE_ITALY_FLAT


def apply_italian_tax(
    sleeve_returns: pd.DataFrame,
    target_weights,  # Dict[str, float] (fisso) oppure pd.DataFrame (un peso per mese, stesso indice di sleeve_returns)
    tax_types: Dict[str, str],
    rebalance_every: Optional[int] = 1,
    rebalance_threshold: Optional[float] = None,
    return_final_state: bool = False,
    stamp_duty: float = 0.0,
    dividend_yield: Optional[Dict[str, float]] = None,
    internal_turnover: Optional[Dict[str, pd.Series]] = None,
):
    """
    target_weights puo' essere un dict a pesi FISSI oppure un pd.DataFrame con
    un peso per ciascun asset per ciascun mese — stesso ciclo di
    ribilanciamento/tassazione in entrambi i casi, cambia solo il target verso
    cui ribilanciare ogni mese. Un peso implicito su un asset non elencato quel
    mese vale 0 (cash, mai tassato).

    rebalance_every: ogni quanti periodi eseguire l'aggiustamento verso il
    target (con relativo evento fiscale) — default 1 = ogni periodo
    (comportamento storico di questa funzione, invariato). None = MAI
    ribilanciare dopo l'allocazione iniziale (le posizioni derivano libere
    col proprio rendimento, nessuna vendita, nessuna tassa fino alla fine
    della serie) — la policy reale di Convex Stack ("mai vendere", vedi
    convex_engine.py), non modellabile prima di questo fix (il parametro
    esisteva nella firma ma non veniva mai letto nel corpo della funzione —
    bug trovato mentre si costruiva il test sul costo del never-sell,
    richiesto direttamente dall'utente). Con target_weights dinamico
    (DataFrame) rebalance_every si applica comunque: un target che CAMBIA
    da un periodo all'altro forza un evento anche in un periodo "silenzioso"
    solo se rebalance_every=1 lo raggiunge; con rebalance_every>1 o None il
    target intermedio viene ignorato fino al prossimo evento programmato —
    va usato con target dinamico solo se questo comportamento e' voluto.

    rebalance_threshold: alternativa a rebalance_every, per il ribilanciamento
    "a soglia di tolleranza" (Daryanani 2008, Masters 2003) — invece di
    ribilanciare a calendario, si ribilancia SOLO quando almeno una sleeve si
    e' allontanata dal proprio peso target (in punti di peso assoluti, dopo la
    rivalutazione di mercato del periodo, prima del ribilanciamento) di piu' di
    questa soglia (es. 0.05 = 5 punti percentuali). Se impostato, ha la
    PRECEDENZA su rebalance_every (che viene ignorato) — i due meccanismi non
    si combinano, sono due policy alternative. None (default) mantiene il
    comportamento a calendario invariato per tutti i chiamanti esistenti.

    tax_types[asset]: "REDDITO_CAPITALE" (ETF/fondi), "REDDITO_DIVERSO"
    (azioni/ETC/ETP) o "TITOLI_STATO" (12,5%). Regole in _settle().
    CORREZIONE (22/12/2026): fino a questa data le minus degli ETF erano
    considerate perse e lo zainetto non scadeva mai. In realta' le minus degli
    ETF entrano nello zainetto (compensano azioni/ETC/ETP, non altri ETF) e
    scadono dopo quattro anni. La scadenza richiede un DatetimeIndex; senza
    date tutte le minus restano utilizzabili.

    stamp_duty: bollo/IVAFE annuo (STAMP_DUTY = 0,2%), prelevato pro rata.
    dividend_yield: {asset: rendimento da dividendi annuo} gia' compreso nei
    rendimenti, tassato alla fonte con US_DIVIDEND_TAX.
    internal_turnover: {asset: serie con la quota venduta e ricomprata DENTRO
    la classe in ogni periodo} — es. la rotazione trimestrale dei 15 titoli,
    che realizza plusvalenze anche a peso di classe invariato.
    I tre parametri valgono zero di default: i costi di transazione restano
    fuori da questa funzione. Costo medio ponderato (PMC).

    Ritorna la serie dei rendimenti periodici NETTI di tassazione — oppure,
    se return_final_state=True, la tupla (serie, final_state) dove
    final_state = {"value", "cost_basis", "loss_pool_diverso", "nav"} e'
    lo stato di posizione all'ULTIMO periodo simulato, da passare a
    liquidation_tax_adjusted_nav() per calcolare la passivita' fiscale
    LATENTE su posizioni mai vendute (rilevante soprattutto con
    rebalance_every=None/rebalance_threshold molto larga: senza mai un
    ribilanciamento, questa funzione non tassa MAI, nemmeno alla fine della
    serie — la tassa non e' azzerata, e' solo posticipata oltre l'orizzonte
    simulato, e un confronto "a chi va meglio" contro una policy che paga le
    tasse lungo il percorso e' fuorviante senza rendere esplicita questa
    passivita' latente — concern d'audit, vedi README). Default False,
    nessuna regressione per i chiamanti esistenti.

    NAV (capitale proprio) e valore nozionale delle posizioni sono tenuti
    ESPLICITAMENTE separati: con leva (somma dei pesi target > 100%), il
    valore nozionale delle posizioni supera il NAV per costruzione — sommare
    i valori nozionali e trattarli come se fossero il NAV produce un errore
    di scala che si COMPONE ogni periodo (bug reale trovato e corretto
    durante lo sviluppo di questa funzione: un CAGR netto assurdo, >10.000%,
    causato esattamente da questa confusione).
    """
    is_dynamic = isinstance(target_weights, pd.DataFrame)
    first_weights = target_weights.iloc[0].to_dict() if is_dynamic else target_weights
    keys = list(first_weights.keys())
    missing_tax_types = [k for k in keys if tax_types.get(k) not in TAX_TYPES]
    if missing_tax_types:
        raise ValueError(
            f"tax_types manca la chiave per {missing_tax_types}: ogni asset in target_weights "
            f"deve avere un tax_type ('REDDITO_CAPITALE', 'REDDITO_DIVERSO' o 'TITOLI_STATO'), altrimenti la "
            f"funzione fallirebbe a meta' simulazione al primo ribilanciamento che lo tocca."
        )
    nav = 1.0  # capitale proprio — MAI ricavato sommando i valori nozionali delle posizioni
    value = {k: first_weights[k] * nav for k in keys}  # valori nozionali, la somma puo' superare nav (leva)
    cost_basis = dict(value)
    loss_pool: Dict[int, float] = {}  # zainetto fiscale: anno di realizzo -> minus residue
    has_dates = isinstance(sleeve_returns.index, pd.DatetimeIndex)
    periods_per_year = 1.0
    if has_dates and len(sleeve_returns) > 1:
        periods_per_year = (len(sleeve_returns) - 1) / max((sleeve_returns.index[-1] - sleeve_returns.index[0]).days / 365.25, 1e-9)
    elif stamp_duty or dividend_yield:
        raise ValueError("stamp_duty e dividend_yield richiedono un DatetimeIndex di almeno due periodi")

    net_returns = []
    ruined = False  # NAV azzerato (es. sleeve a leva a -100%): il fondo resta a zero, non risorge
    for i, (when, row) in enumerate(sleeve_returns.iterrows()):
        year = when.year if has_dates else 0
        target_weights_t = target_weights.iloc[i].to_dict() if is_dynamic else target_weights

        if ruined:
            # Senza questo guard, un NAV=0 (o negativo) da un periodo precedente farebbe
            # ripartire value[k]/nav in un NaN che si propaga per il resto della serie
            # (bug confermato da audit di robustezza indipendente: 3 periodi su 5 restavano
            # NaN dopo un singolo -100%, incluso con rebalance_every=None, la policy "mai
            # vendere" reale di Convex Stack su una sleeve a leva).
            net_returns.append(0.0)
            continue

        # Input difensivo: un NaN nel rendimento di un asset (gap nei dati, bar mancante)
        # viene trattato come rendimento nullo per quel periodo invece di propagarsi come
        # NaN per il resto della serie — stessa convenzione gia' applicata dai chiamanti
        # esistenti (es. apex_dashboard_stat_regeneration.py), ora garantita anche se un
        # futuro chiamante dimenticasse di farlo (bug confermato: un solo NaN iniettato in
        # un punto qualsiasi della serie rendeva NaN 5 periodi su 6 successivi).
        row_safe = {k: (float(row[k]) if pd.notna(row[k]) else 0.0) for k in keys}

        # 1. rendimento lordo di portafoglio del periodo dai pesi CORRENTI (rispetto al nav
        #    pre-rivalutazione) — stessa convenzione lineare gia' usata per port_gross
        weights_now = {k: value[k] / nav for k in keys}
        gross_port_return = sum(weights_now[k] * row_safe[k] for k in keys)
        nav_after_market = max(0.0, nav * (1 + gross_port_return))
        if nav_after_market <= 1e-12:
            # Azzeramento totale in questo periodo (plausibile per una sleeve a leva, es.
            # un ETP 3x su un -34% del sottostante): nessun capitale residuo da ribilanciare
            # o tassare. Niente floor storicamente presente: un rendimento oltre -100% o un
            # NAV negativo si propagava silenziosamente invece di essere contenuto qui.
            net_returns.append(-1.0)
            for k in keys:
                value[k] = 0.0
                cost_basis[k] = 0.0
            nav = 0.0
            ruined = True
            continue

        # 2. rivaluta ciascuna posizione al proprio rendimento
        for k in keys:
            value[k] *= (1 + row_safe[k])

        # 3. ribilancia le posizioni verso i pesi target SOLO nei periodi di
        #    ribilanciamento programmati (rebalance_every) — negli altri periodi
        #    le posizioni restano quelle appena rivalutate (nessuna vendita,
        #    nessun evento fiscale, esattamente la policy "mai vendere" di
        #    Convex Stack quando rebalance_every=None). Quando si ribilancia,
        #    la tassa colpisce solo il delta effettivamente venduto (mai
        #    l'intera posizione per un aggiustamento parziale di peso).
        if rebalance_threshold is not None:
            weights_after_market = {k: value[k] / nav_after_market for k in keys} if nav_after_market > 1e-12 else {k: 0.0 for k in keys}
            max_drift = max(abs(weights_after_market[k] - target_weights_t.get(k, 0.0)) for k in keys)
            should_rebalance = max_drift > rebalance_threshold
        else:
            should_rebalance = rebalance_every is not None and (i + 1) % rebalance_every == 0
        tax_due = 0.0
        for k, y in (dividend_yield or {}).items():
            paid = max(0.0, value[k]) * y / periods_per_year
            tax_due += paid * US_DIVIDEND_TAX
            cost_basis[k] += paid  # dividendo reinvestito: gia' tassato, alza il costo fiscale
        tax_due += nav_after_market * stamp_duty / periods_per_year
        gains: Dict[str, float] = {}
        for k, turnover in (internal_turnover or {}).items():
            f = float(turnover.iloc[i])
            if f > 0:
                realized = f * (value[k] - cost_basis[k])
                gains[k] = realized
                cost_basis[k] += realized
        if should_rebalance:
            for k in keys:
                target_val = target_weights_t.get(k, 0.0) * nav_after_market
                delta = target_val - value[k]
                if delta < 0:
                    sold_fraction = min(1.0, (-delta) / value[k]) if value[k] > 1e-12 else 0.0
                    cost_sold = cost_basis[k] * sold_fraction
                    gains[k] = gains.get(k, 0.0) + value[k] * sold_fraction - cost_sold
                    cost_basis[k] -= cost_sold
                else:
                    cost_basis[k] += delta  # acquisto: aggiorna il costo base (media ponderata, PMC)
                value[k] = target_val
        if gains:
            tax_due += _settle(gains, tax_types, loss_pool, year)

        nav_after_tax = nav_after_market - tax_due
        # la tassa riduce il capitale proprio: scala tutte le posizioni proporzionalmente
        # per mantenere la leva target costante dopo il prelievo fiscale
        if nav_after_market > 1e-12 and tax_due > 0:
            scale = nav_after_tax / nav_after_market
            for k in keys:
                value[k] *= scale
                cost_basis[k] *= scale

        net_returns.append(nav_after_tax / nav - 1)
        nav = nav_after_tax

    net_series = pd.Series(net_returns, index=sleeve_returns.index)
    if return_final_state:
        return net_series, {"value": value, "cost_basis": cost_basis, "loss_pool_diverso": sum(loss_pool.values()), "nav": nav}
    return net_series


def liquidation_tax_adjusted_nav(final_state: Dict, tax_types: Dict[str, str]) -> float:
    """NAV se si liquidasse TUTTA la posizione subito dopo l'ultimo periodo
    simulato da apply_italian_tax(..., return_final_state=True) — rende
    esplicita la passivita' fiscale LATENTE su posizioni mai vendute (mai
    zero, solo posticipata oltre l'orizzonte simulato con
    rebalance_every=None o una soglia mai raggiunta), per un confronto equo
    con varianti che pagano le tasse lungo il percorso (concern d'audit,
    vedi README — "Convex mai vendere non tassa mai, nemmeno a fine serie").

    Semplificazione dichiarata: tutte le posizioni REDDITO_DIVERSO sono
    liquidate INSIEME in un unico evento — guadagni e perdite tra loro (piu'
    l'eventuale loss_pool_diverso gia' accumulato) si compensano PRIMA di
    applicare l'aliquota, indipendentemente dall'ordine con cui i singoli
    asset sarebbero venduti nella realta' (l'ordine non dovrebbe contare per
    vendite simultanee, a differenza del ciclo per-periodo di
    apply_italian_tax, dove l'ordine di iterazione sugli asset puo' influire
    lievemente se piu' vendite avvengono nello stesso periodo — un limite
    preesistente di quella funzione, non introdotto qui)."""
    value, cost_basis, loss_pool = final_state["value"], final_state["cost_basis"], final_state["loss_pool_diverso"]
    # NAV di partenza dallo stato tracciato (mai la somma dei valori nozionali: con leva
    # quella somma supera il NAV per costruzione — stesso principio gia' documentato in
    # apply_italian_tax, l'errore di scala che aveva causato il bug del CAGR >10.000%).
    pool = {0: loss_pool} if loss_pool > 0 else {}
    gains = {k: value[k] - cost_basis[k] for k in value}
    return final_state["nav"] - _settle(gains, tax_types, pool, 0)
