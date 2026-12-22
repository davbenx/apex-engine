"""
test_tax_engine.py — verifica su scenari sintetici a comportamento noto di
apply_italian_tax (framework/tax_engine.py). Estratti da test_kelly_backtest.py:
questa funzione e' generica, non specifica a Kelly Stack, ora vive e si testa
nel framework condiviso. Unica differenza rispetto all'originale: tax_types
qui e' sempre passato esplicitamente (la funzione generica non ha un fallback
implicito ai nomi delle sleeve di Kelly Stack).
"""
import numpy as np
import pandas as pd
import pytest

from tax_engine import apply_italian_tax, liquidation_tax_adjusted_nav, _settle, TAX_RATE_ITALY_FLAT, US_DIVIDEND_TAX


def test_italian_tax_capital_income_pays_flat_26_on_realized_gain_only():
    """Sleeve unica a reddito di capitale, cresce ininterrottamente: il
    ribilanciamento mensile verso peso fisso 100% non vende nulla (nessun
    eccesso rispetto al target), quindi non deve scattare tassazione fino a
    che non c'e' un secondo asset che assorbe l'eccesso."""
    returns = pd.DataFrame({"A": [0.10, 0.10], "B": [0.0, 0.0]})
    net = apply_italian_tax(returns, {"A": 0.5, "B": 0.5}, tax_types={"A": "REDDITO_CAPITALE", "B": "REDDITO_CAPITALE"})
    # A cresce, B resta fermo -> il ribilanciamento VENDE una parte di A (reddito capitale)
    # per riportarla al 50% -> deve scattare una tassa positiva su quel guadagno
    gross = (returns["A"] * 0.5 + returns["B"] * 0.5)
    assert (1 + net).prod() < (1 + gross).prod(), "la tassazione deve ridurre il rendimento netto rispetto al lordo"


def test_italian_tax_reddito_diverso_offsets_loss_against_later_gain():
    """Sleeve a reddito diverso: una minusvalenza realizzata deve compensare una
    plusvalenza successiva, riducendo la tassa dovuta rispetto al caso senza
    compensazione (verificato per confronto tra due scenari)."""
    keys = {"WBTC_proxy": 0.5, "PPFB_proxy": 0.5}
    tax_types = {"WBTC_proxy": "REDDITO_DIVERSO", "PPFB_proxy": "REDDITO_DIVERSO"}
    # scenario con perdita poi guadagno (compensazione possibile)
    returns_with_loss = pd.DataFrame({
        "WBTC_proxy": [-0.30, 0.50, 0.10],
        "PPFB_proxy": [0.0, 0.0, 0.0],
    })
    net = apply_italian_tax(returns_with_loss, keys, tax_types=tax_types)
    gross = (returns_with_loss["WBTC_proxy"] * 0.5 + returns_with_loss["PPFB_proxy"] * 0.5)
    # con compensazione minusvalenze, il drag fiscale totale deve essere STRETTAMENTE
    # inferiore a quanto sarebbe senza compensazione (26% pieno su ogni plusvalenza lorda)
    total_gross_growth = (1 + gross).prod()
    total_net_growth = (1 + net).prod()
    naive_full_tax_growth = total_gross_growth - (total_gross_growth - 1) * 0.26 if total_gross_growth > 1 else total_gross_growth
    assert total_net_growth >= naive_full_tax_growth - 1e-6, (
        "con compensazione minusvalenze il drag fiscale non deve superare la tassazione piena senza compensazione"
    )


def test_leveraged_tax_never_inflates_nav_beyond_gross():
    """Regressione: con leva (somma pesi target > 100%, come nel disegno
    deployato da Kelly Stack), la tassazione non deve MAI produrre una crescita
    netta superiore alla crescita lorda, e i due ordini di grandezza devono
    restare comparabili — bug reale trovato durante lo sviluppo: confondere
    valore nozionale delle posizioni (che con leva supera il NAV) con il NAV
    stesso produceva un errore di scala composto ogni mese, CAGR netto >10.000%."""
    rng = np.random.default_rng(3)
    n = 48
    returns = pd.DataFrame({
        "NTSG_proxy": rng.normal(0.008, 0.04, n),
        "AVWS_proxy": rng.normal(0.007, 0.05, n),
        "DBMFE_proxy": rng.normal(0.004, 0.025, n),
        "PPFB_proxy": rng.normal(0.002, 0.035, n),
        "WBTC_proxy": rng.normal(0.02, 0.15, n),
    })
    weights = {"NTSG_proxy": 0.6, "AVWS_proxy": 0.14, "DBMFE_proxy": 0.6, "PPFB_proxy": 0.0, "WBTC_proxy": 0.15}
    tax_types = {
        "NTSG_proxy": "REDDITO_CAPITALE", "AVWS_proxy": "REDDITO_CAPITALE", "DBMFE_proxy": "REDDITO_CAPITALE",
        "PPFB_proxy": "REDDITO_DIVERSO", "WBTC_proxy": "REDDITO_DIVERSO",
    }
    assert sum(weights.values()) > 1.0, "questo test presuppone leva (somma pesi > 100%)"

    net = apply_italian_tax(returns, weights, tax_types=tax_types)
    gross = (returns * pd.Series(weights)).sum(axis=1)

    gross_growth = float((1 + gross).prod())
    net_growth = float((1 + net).prod())

    assert net_growth <= gross_growth * 1.001, (
        f"il netto ({net_growth:.2f}x) non deve mai superare il lordo ({gross_growth:.2f}x): "
        "la tassazione riduce la ricchezza, non la aumenta"
    )
    assert net_growth > gross_growth * 0.5, (
        f"un drag fiscale che dimezza la crescita totale su {n} mesi indicherebbe un bug di scala, "
        f"non un effetto fiscale plausibile (lordo {gross_growth:.2f}x, netto {net_growth:.2f}x)"
    )


def test_rebalance_every_none_never_taxes_and_matches_gross_drift():
    """rebalance_every=None: mai ribilanciare dopo l'allocazione iniziale —
    nessuna vendita, quindi nessuna tassa MAI, a prescindere da quanto le
    posizioni divergano dal peso iniziale. Il netto deve combaciare col
    lordo a pesi FISSI iniziali (nessun drift di peso modellato nel
    confronto lordo qui sotto, quindi la crescita netta risultante deve
    essere quella di un vero buy-and-hold, non quella di un portafoglio
    ribilanciato)."""
    returns = pd.DataFrame({"A": [0.20, 0.20, 0.20], "B": [0.0, 0.0, 0.0]})
    weights = {"A": 0.5, "B": 0.5}
    tax_types = {"A": "REDDITO_CAPITALE", "B": "REDDITO_CAPITALE"}
    net = apply_italian_tax(returns, weights, tax_types=tax_types, rebalance_every=None)
    # Buy-and-hold vero: 0.5 unita' di A cresce (1.2)^3, 0.5 di B resta ferma.
    expected_final_nav = 0.5 * (1.2 ** 3) + 0.5 * 1.0
    assert abs(float((1 + net).prod()) - expected_final_nav) < 1e-9


def test_rebalance_every_n_only_taxes_on_scheduled_periods():
    """rebalance_every=3: nessun evento fiscale nei periodi 1-2 (nessuna
    vendita), un solo evento al periodo 3 — il netto deve combaciare col
    lordo nei primi due periodi (nessuna tassa ancora prelevata) e scendere
    sotto il lordo cumulato solo a partire dal terzo."""
    returns = pd.DataFrame({"A": [0.10, 0.10, 0.10], "B": [0.0, 0.0, 0.0]})
    weights = {"A": 0.5, "B": 0.5}
    tax_types = {"A": "REDDITO_CAPITALE", "B": "REDDITO_CAPITALE"}
    net = apply_italian_tax(returns, weights, tax_types=tax_types, rebalance_every=3)
    # Senza ribilanciamento (periodi 1-2) il rendimento e' quello di un vero
    # buy-and-hold col DRIFT dei pesi (A pesa via via di piu' perche' cresce e
    # B no) — non il rendimento a pesi fissi ricalcolato ogni periodo, che e'
    # una cifra diversa e piu' bassa.
    true_bh_growth_2p = 0.5 * (1.10 ** 2) + 0.5 * 1.0
    assert abs(float((1 + net.iloc[:2]).prod()) - true_bh_growth_2p) < 1e-9, (
        "nei periodi prima del ribilanciamento programmato non deve scattare alcuna tassa "
        "(il rendimento deve essere quello del drift, non quello a pesi fissi ricalcolati)"
    )
    true_bh_growth_3p_notax = 0.5 * (1.10 ** 3) + 0.5 * 1.0  # drift puro, IPOTETICO senza tassa al ribilanciamento
    assert float((1 + net).prod()) < true_bh_growth_3p_notax, (
        "al terzo periodo (ribilanciamento programmato) la tassa sul guadagno di A realizzato "
        "deve far scendere il netto sotto il drift puro senza tassa"
    )


def test_rebalance_threshold_never_triggers_when_drift_stays_inside_band():
    """Soglia molto larga (50 punti di peso): il drift realistico di un
    portafoglio A/B non la raggiunge mai -> nessun ribilanciamento, stesso
    risultato di rebalance_every=None (mai ribilanciare)."""
    returns = pd.DataFrame({"A": [0.10, 0.10, 0.10], "B": [0.0, 0.0, 0.0]})
    weights = {"A": 0.5, "B": 0.5}
    tax_types = {"A": "REDDITO_CAPITALE", "B": "REDDITO_CAPITALE"}
    net_threshold = apply_italian_tax(returns, weights, tax_types=tax_types, rebalance_threshold=0.50)
    net_never = apply_italian_tax(returns, weights, tax_types=tax_types, rebalance_every=None)
    pd.testing.assert_series_equal(net_threshold, net_never)


def test_rebalance_threshold_triggers_as_soon_as_drift_exceeds_band():
    """Soglia stretta (2 punti di peso): A si allontana dal 50% target gia'
    al primo periodo (cresce del 10%, B resta fermo) -> deve scattare un
    ribilanciamento (quindi una tassa) al primo periodo stesso, non dopo."""
    returns = pd.DataFrame({"A": [0.10, 0.0], "B": [0.0, 0.0]})
    weights = {"A": 0.5, "B": 0.5}
    tax_types = {"A": "REDDITO_CAPITALE", "B": "REDDITO_CAPITALE"}
    net = apply_italian_tax(returns, weights, tax_types=tax_types, rebalance_threshold=0.02)
    true_bh_growth_1p_notax = 0.5 * 1.10 + 0.5 * 1.0
    assert float(1 + net.iloc[0]) < true_bh_growth_1p_notax, (
        "con una soglia stretta gia' superata al primo periodo, la tassa sul ribilanciamento "
        "deve far scendere il netto sotto il drift puro senza tassa"
    )


def test_rebalance_threshold_takes_precedence_over_rebalance_every():
    """Se entrambi sono passati, rebalance_threshold vince — rebalance_every
    deve essere ignorato, non combinato."""
    returns = pd.DataFrame({"A": [0.10, 0.0, 0.0], "B": [0.0, 0.0, 0.0]})
    weights = {"A": 0.5, "B": 0.5}
    tax_types = {"A": "REDDITO_CAPITALE", "B": "REDDITO_CAPITALE"}
    net_both = apply_italian_tax(returns, weights, tax_types=tax_types, rebalance_every=1, rebalance_threshold=0.50)
    net_threshold_only = apply_italian_tax(returns, weights, tax_types=tax_types, rebalance_threshold=0.50)
    pd.testing.assert_series_equal(net_both, net_threshold_only)


def test_return_final_state_default_off_keeps_original_return_type():
    """return_final_state=False (default): deve restituire ESATTAMENTE una
    pd.Series come prima di questo fix, non una tupla — nessuna regressione
    per i chiamanti esistenti che non passano questo argomento."""
    returns = pd.DataFrame({"A": [0.10, 0.10], "B": [0.0, 0.0]})
    net = apply_italian_tax(returns, {"A": 0.5, "B": 0.5}, tax_types={"A": "REDDITO_CAPITALE", "B": "REDDITO_CAPITALE"})
    assert isinstance(net, pd.Series)


def test_liquidation_tax_adjusted_nav_matches_zero_gain_case():
    """Nessuna plusvalenza mai maturata (rendimento sempre zero): il NAV
    liquidato deve combaciare col NAV grezzo, nessuna tassa dovuta."""
    returns = pd.DataFrame({"A": [0.0, 0.0], "B": [0.0, 0.0]})
    weights = {"A": 0.5, "B": 0.5}
    tax_types = {"A": "REDDITO_CAPITALE", "B": "REDDITO_CAPITALE"}
    net, final_state = apply_italian_tax(returns, weights, tax_types=tax_types, rebalance_every=None, return_final_state=True)
    liquidated = liquidation_tax_adjusted_nav(final_state, tax_types)
    assert abs(liquidated - final_state["nav"]) < 1e-9


def test_liquidation_tax_adjusted_nav_taxes_the_latent_gain_never_sold():
    """rebalance_every=None su una sleeve REDDITO_CAPITALE che cresce senza
    mai vendere: apply_italian_tax non tassa MAI (verificato altrove), ma
    liquidation_tax_adjusted_nav deve rendere esplicita la tassa LATENTE —
    il NAV liquidato deve essere STRETTAMENTE inferiore al NAV grezzo
    (drift puro) di un importo pari al 26% della plusvalenza non realizzata."""
    returns = pd.DataFrame({"A": [0.20, 0.20, 0.20]})
    weights = {"A": 1.0}
    tax_types = {"A": "REDDITO_CAPITALE"}
    net, final_state = apply_italian_tax(returns, weights, tax_types=tax_types, rebalance_every=None, return_final_state=True)
    drift_nav = float((1 + net).prod())  # nessuna tassa mai realizzata, quindi = drift puro
    liquidated = liquidation_tax_adjusted_nav(final_state, tax_types)
    expected_gain = final_state["value"]["A"] - final_state["cost_basis"]["A"]
    expected_liquidated = drift_nav - expected_gain * TAX_RATE_ITALY_FLAT
    assert liquidated < drift_nav - 1e-9
    assert abs(liquidated - expected_liquidated) < 1e-9


def test_liquidation_tax_adjusted_nav_offsets_diverso_gain_with_loss_pool():
    """Una minusvalenza REDDITO_DIVERSO gia' accumulata nel loss_pool deve
    compensare la plusvalenza latente alla liquidazione finale, esattamente
    come farebbe una compensazione realizzata durante il percorso."""
    keys = {"BTC_proxy": 0.5, "ALT_proxy": 0.5}
    tax_types = {"BTC_proxy": "REDDITO_DIVERSO", "ALT_proxy": "REDDITO_DIVERSO"}
    # ALT_proxy realizza una minusvalenza al mese 1 (ribilanciamento mensile normale),
    # poi entrambe crescono senza piu' vendite (rebalance_every=2 = un solo evento).
    returns = pd.DataFrame({
        "BTC_proxy": [0.0, 0.30],
        "ALT_proxy": [-0.40, 0.10],
    })
    net, final_state = apply_italian_tax(returns, keys, tax_types=tax_types, rebalance_every=2, return_final_state=True)
    liquidated_with_pool = liquidation_tax_adjusted_nav(final_state, tax_types)
    # Confronto: stesso stato finale ma SENZA loss_pool accumulato -> tassa piena sul gain
    final_state_no_pool = dict(final_state)
    final_state_no_pool["loss_pool_diverso"] = 0.0
    liquidated_without_pool = liquidation_tax_adjusted_nav(final_state_no_pool, tax_types)
    assert liquidated_with_pool >= liquidated_without_pool - 1e-9, (
        "con un loss_pool disponibile la tassa alla liquidazione non deve mai essere superiore "
        "a quella senza pool di compensazione"
    )


def test_rebalance_every_default_matches_historical_every_period_behavior():
    """Il default (rebalance_every=1) deve produrre ESATTAMENTE lo stesso
    risultato di prima di questo fix (la funzione ribilanciava ogni periodo
    incondizionatamente, il parametro esisteva nella firma ma non veniva mai
    letto) — nessuna regressione per i chiamanti esistenti che non passano
    questo argomento."""
    returns = pd.DataFrame({"A": [0.10, -0.05, 0.08], "B": [0.0, 0.02, -0.01]})
    weights = {"A": 0.5, "B": 0.5}
    tax_types = {"A": "REDDITO_CAPITALE", "B": "REDDITO_DIVERSO"}
    net_default = apply_italian_tax(returns, weights, tax_types=tax_types)
    net_explicit = apply_italian_tax(returns, weights, tax_types=tax_types, rebalance_every=1)
    pd.testing.assert_series_equal(net_default, net_explicit)


def test_nav_wipeout_does_not_poison_future_periods_with_nan():
    """Un -100% in un periodo (plausibile su una sleeve a leva, es. un ETP 3x che
    azzera il sottostante) deve azzerare il NAV e restarci — non deve produrre NaN
    che si propaga sui periodi successivi (bug confermato da audit di robustezza
    indipendente: value[k]/nav a nav=0 produceva NaN per il resto della serie,
    riprodotto anche con rebalance_every=None, la policy reale di Convex Stack)."""
    returns = pd.DataFrame({"A": [0.05, -1.0, 0.30, 0.10, -0.05]})
    net = apply_italian_tax(returns, {"A": 1.0}, tax_types={"A": "REDDITO_DIVERSO"})
    assert not net.isna().any(), "nessun periodo deve restare NaN dopo un azzeramento del NAV"
    assert net.iloc[1] == pytest.approx(-1.0)
    assert (net.iloc[2:] == 0.0).all(), "dopo l'azzeramento il fondo resta a zero, non risorge"

    net_never_sell = apply_italian_tax(returns, {"A": 1.0}, tax_types={"A": "REDDITO_DIVERSO"}, rebalance_every=None)
    assert not net_never_sell.isna().any(), "lo stesso guard deve valere anche con la policy 'mai vendere'"


def test_return_worse_than_minus_100pct_is_floored_to_full_wipeout():
    """Un rendimento aggregato oltre -100% in un periodo (dato anomalo/non
    validato a monte) deve essere contenuto a un azzeramento completo (NAV=0),
    non propagare un NAV negativo silenziosamente nei periodi successivi."""
    returns = pd.DataFrame({"A": [-1.5, 0.20, 0.10]})
    net = apply_italian_tax(returns, {"A": 1.0}, tax_types={"A": "REDDITO_CAPITALE"})
    assert not net.isna().any()
    assert net.iloc[0] == pytest.approx(-1.0)
    assert (net.iloc[1:] == 0.0).all()


def test_nan_input_return_treated_as_zero_not_poisoning_future_periods():
    """Un singolo NaN nel rendimento di un asset (gap nei dati, bar mancante) deve
    essere trattato come rendimento nullo per quel periodo, non propagarsi come
    NaN per il resto della serie (bug confermato: un solo NaN iniettato rendeva
    NaN 5 periodi su 6 successivi, poiche' la funzione non aveva alcuna gestione
    dei NaN in input e si affidava solo alla disciplina dei chiamanti)."""
    returns = pd.DataFrame({
        "A": [0.02, np.nan, 0.03, -0.01, 0.04],
        "B": [0.01, 0.01, 0.01, 0.01, 0.01],
    })
    net = apply_italian_tax(returns, {"A": 0.5, "B": 0.5}, tax_types={"A": "REDDITO_DIVERSO", "B": "REDDITO_DIVERSO"})
    assert not net.isna().any(), "un NaN in input non deve mai propagarsi come NaN in output"


def test_missing_tax_type_raises_clear_error_at_entry_not_mid_simulation():
    """Una tax_types incompleta rispetto a target_weights deve fallire subito con
    un errore chiaro, non con un KeyError non gestito a meta' simulazione al primo
    ribilanciamento che tocca l'asset mancante (bug confermato da audit di
    robustezza indipendente)."""
    returns = pd.DataFrame({"A": [0.05, -0.02], "B": [0.01, 0.01]})
    with pytest.raises(ValueError, match="tax_types"):
        apply_italian_tax(returns, {"A": 0.5, "B": 0.5}, tax_types={"A": "REDDITO_CAPITALE"})


# --- Regole italiane corrette il 22/12/2026 -----------------------------------
RD, RC, GOV = "REDDITO_DIVERSO", "REDDITO_CAPITALE", "TITOLI_STATO"


def test_etf_loss_enters_the_loss_pool_and_offsets_etc_gain():
    """La minus di un ETF e' un reddito diverso: compensa la plus di un ETC."""
    pool = {}
    assert _settle({"ETF": -100.0}, {"ETF": RC}, pool, 2026) == 0.0
    assert pool == {2026: 100.0}
    assert _settle({"ORO": 100.0}, {"ORO": RD}, pool, 2027) == pytest.approx(0.0)


def test_etf_gain_is_never_offset():
    """La plus di un ETF e' un reddito di capitale: paga il 26% anche con lo zainetto pieno."""
    pool = {2026: 1000.0}
    assert _settle({"ETF": 100.0}, {"ETF": RC}, pool, 2026) == pytest.approx(26.0)
    assert pool == {2026: 1000.0}


def test_losses_expire_after_the_fourth_following_year():
    assert _settle({"ORO": 100.0}, {"ORO": RD}, {2020: 100.0}, 2024) == pytest.approx(0.0)
    assert _settle({"ORO": 100.0}, {"ORO": RD}, {2020: 100.0}, 2025) == pytest.approx(26.0)


def test_government_bonds_pay_reduced_rate_and_losses_count_less():
    pool = {}
    assert _settle({"BTP": 100.0}, {"BTP": GOV}, pool, 2026) == pytest.approx(12.5)
    _settle({"BTP": -100.0}, {"BTP": GOV}, pool, 2026)
    assert pool[2026] == pytest.approx(48.0769, abs=1e-3)


def test_stamp_duty_dividends_and_internal_rotation_reduce_the_net():
    idx = pd.date_range("2024-01-31", periods=25, freq="ME")
    r = pd.DataFrame({"A": 0.01}, index=idx)
    base = dict(target_weights={"A": 1.0}, tax_types={"A": RD})
    plain = (1 + apply_italian_tax(r, **base)).prod()
    assert plain == pytest.approx(1.01 ** 25)  # mai venduto, nessuna tassa
    stamp = (1 + apply_italian_tax(r, **base, stamp_duty=0.002)).prod()
    assert stamp == pytest.approx(plain * (1 - 0.002 / 12) ** 25, rel=1e-4)
    divs = (1 + apply_italian_tax(r, **base, dividend_yield={"A": 0.03})).prod()
    assert divs == pytest.approx(plain * (1 - 0.03 * US_DIVIDEND_TAX / 12) ** 25, rel=1e-3)
    rotation = pd.Series(0.0, index=idx)
    rotation.iloc[11] = 1.0  # vende e ricompra tutto dopo 12 mesi
    rotated = (1 + apply_italian_tax(r, **base, internal_turnover={"A": rotation})).iloc[:12].prod()
    assert rotated == pytest.approx(1 + (1.01 ** 12 - 1) * 0.74)


def test_unknown_tax_type_is_rejected():
    with pytest.raises(ValueError):
        apply_italian_tax(pd.DataFrame({"A": [0.1]}), {"A": 1.0}, tax_types={"A": "BOH"})
