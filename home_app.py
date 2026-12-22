"""
home_app.py — Vista d'Insieme APEX CONVEX
==================================================================================
Pagina iniziale della dashboard unificata (navigazione multipagina, vedi main.py).
Principi guida: lean, senza attrito, robusto, semplice da mantenere.
Impianto grafico e visivo al 100% coerente con il canone Apex Engine:
stessi font (Fraunces, Inter, JetBrains Mono), palette dark glassmorphism calda,
stessa struttura a 3 schede (Portafoglio, Metriche, Guida), barra di allocazione
segmentata con icone SVG, scorecard metriche a due livelli e tabelle HTML custom.
==================================================================================
"""

import datetime
import json
import os
import urllib.request

import importlib
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import convex_engine
import portfolio_manager

try:
    importlib.reload(portfolio_manager)
    importlib.reload(convex_engine)
except Exception as _reload_err:
    print(f"[WARN] importlib.reload fallito: {_reload_err}")

# st.set_page_config() rimosso: la pagina gira dentro main.py (st.navigation), che lo imposta una sola volta.

# ==============================================================================
# HTML RENDERING HELPERS & STYLING (DA UI_COMPONENTS CONDIVISO)
# ==============================================================================
from ui_components import (
    st_html, inject_page_styles, section_title, sub_hero_metric, clamp_for_widget,
    render_monthly_returns_html_table,
    POS, NEG, MUTED_DOT, ACCENT, ACCENT_SOFT, SURFACE, BORDER, BORDER_STRONG,
    BORDER_GOLD, MUTED, MUTED_2, BADGE_TEXT, FRAUNCES, MONO, MESI_IT
)

inject_page_styles()

get_macro_class_svg = portfolio_manager.get_macro_class_svg


# ==============================================================================
# CACHE PREZZI
# ==============================================================================
_PRICE_CACHE_PATH = os.path.join(os.path.dirname(__file__), "live_prices_cache.json")


# ==============================================================================
# CARICAMENTO DATI REALI
# ==============================================================================
_BASE_DIR = os.path.dirname(__file__)

def _load_json(filename):
    p = os.path.join(_BASE_DIR, filename)
    if os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

apex_portfolio = _load_json("portfolio.json")
apex_data = _load_json("apex_data.json")
convex_portfolio = portfolio_manager.load_convex_portfolio()
cfg = portfolio_manager.load_config()

# Dati di tracking del modello
_nav_usd = float(apex_portfolio.get("nav_usd", 0.0))
_eur_usd_rate = float(apex_data.get("eur_usd", 1.085))
_apex_live_eur = (_nav_usd / _eur_usd_rate) if (_nav_usd > 0 and _eur_usd_rate > 0) else None
apex_val_eur = float(cfg.get("apex_capital_eur", _apex_live_eur if _apex_live_eur else 100000.0))

# Prezzi e strumenti Convex
_active_instruments = convex_engine.CONVEX_INSTRUMENTS
_base_prices = {"NTSG": 28.69, "AVWS": 25.64, "DBMFE": 123.50, "PPFB": 75.15, "WBTC": 16.60}
if os.path.exists(_PRICE_CACHE_PATH):
    try:
        with open(_PRICE_CACHE_PATH, "r") as f:
            _cache_pr = json.load(f).get("convex_prices", {})
            for k in _base_prices:
                if k in _cache_pr:
                    _base_prices[k] = float(_cache_pr[k])
    except Exception:
        pass

convex_holdings_saved = convex_portfolio.get("holdings", {})
convex_cash_eur = float(convex_portfolio.get("cash_eur", 0.0))
cx_holdings_dict = {k: v.get("shares", 0.0) for k, v in convex_holdings_saved.items()}

convex_val_eur = sum(cx_holdings_dict.get(k, 0.0) * _base_prices.get(k, 0.0) for k in cx_holdings_dict) + convex_cash_eur

_tot = apex_val_eur + convex_val_eur
_real_apex_ratio = (apex_val_eur / _tot) if _tot > 0 else 0.50
_real_convex_ratio = (convex_val_eur / _tot) if _tot > 0 else 0.50
_target_apex = float(cfg.get("target_apex_ratio", 0.0))

_cx_rep = convex_engine.evaluate_convex_stack(
    current_holdings=cx_holdings_dict,
    market_prices=_base_prices,
    monthly_pac_eur=float(cfg.get("monthly_pac_eur", 500.0)),
    cash_balance=convex_cash_eur,
    instruments=_active_instruments
)

_apex_allocs = apex_data.get("allocations")
unified_data = portfolio_manager.compute_unified_portfolio(
    apex_val=apex_val_eur,
    convex_report=_cx_rep,
    monthly_pac=float(cfg.get("monthly_pac_eur", 500.0)),
    target_apex_ratio=_target_apex,
    apex_allocations=_apex_allocs
)

# ==============================================================================
# INTESTAZIONE BRANDING
# ==============================================================================
# Scostamento tra il segnale macro CORRENTE e la composizione EFFETTIVAMENTE detenuta
# (fissata all'ultima decisione mensile eseguita) — stessa logica anti-falso-positivo
# di page_apex.py, ora condivisa via portfolio_manager.compute_apex_signal_drift_pct
# (bug corretto: senza questo controllo, questa card mostrava "Tutti i sistemi
# allineati" nei giorni centrali del mese anche quando il segnale si era gia' mosso
# rispetto al portafoglio detenuto, solo perche' non c'erano ancora ordini in coda —
# un'inconsistenza visibile con la card "Ordini Operativi & Stato Allineamento" della
# pagina Apex Engine, che nello stesso istante mostrava correttamente un banner ambra
# di segnale-non-ancora-riallineato).
_max_drift_pct_home = portfolio_manager.compute_apex_signal_drift_pct(
    apex_portfolio.get("open_positions", {}), apex_data.get("signal_allocations") or apex_data.get("allocations")
)
_apex_aligned = not (apex_portfolio.get("pending_orders")) and _max_drift_pct_home <= portfolio_manager.MID_CYCLE_DRIFT_THRESHOLD_PP

_last_sync_str = apex_data.get("timestamp", datetime.date.today().strftime("%Y-%m-%d"))
_both_ok = _apex_aligned and not (_cx_rep.trim_alerts)
_status_dot_color = POS if _both_ok else ACCENT
_status_label_text = "Tutti i sistemi allineati" if _both_ok else "Intervento suggerito"

col_title, col_stat = st.columns([3, 2])
with col_title:
    st_html(f"""
    <div style="padding: 2px 0 8px 0;">
        <div style="font-size: 13px; font-weight: 600; color: {MUTED}; text-transform: uppercase; letter-spacing: 0.5px;">
            Visione d'Insieme · <span style="color: {ACCENT}; font-weight: 700;">Portafoglio Integrato</span>
        </div>
    </div>
    """)
with col_stat:
    st_html(f"""
    <div style="text-align: right; padding-top: 2px;">
        <div style="font-size: 11px; color: {MUTED};">
            <span style="width:6px; height:6px; border-radius:50%; background:{_status_dot_color}; display:inline-block; margin-right:5px;"></span>{_status_label_text}
        </div>
        <div style="font-size: 11px; color: {MUTED_2}; margin-top: 2px;">
            Sincronizzazione: {_last_sync_str}
        </div>
    </div>
    """)

# ==============================================================================
# SCHEDE PRINCIPALI: PORTAFOGLIO, METRICHE, GUIDA (CANONICO APEX ENGINE)
# ==============================================================================
tab_pf, tab_perf, tab_guide = st.tabs([
    "Portafoglio",
    "Metriche",
    "Guida"
])

# ==============================================================================
# TAB 1: PORTAFOGLIO COMBINATO
# ==============================================================================
with tab_pf:
    # 1. Hero Value Banner
    st_html(f"""
    <div style="padding: 14px 2px 8px;">
        <div style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.8px; color: {MUTED}; margin-bottom: 8px;">Patrimonio Consolidato Globale</div>
        <div style="display:flex; align-items:baseline; gap:14px; flex-wrap:wrap;">
            <span style="font-family:{MONO}; font-size:40px; font-weight:800; letter-spacing:-1px;">€ {_tot:,.0f}</span>
        </div>
    </div>
    """)

    # 2. Stato Operativo dei Due Motori (Sintesi e Operazioni)
    st_html(section_title("Stato Operativo dei Due Motori"))
    _pending_orders = apex_portfolio.get("pending_orders") or []
    
    col_mot1, col_mot2 = st.columns(2)
    with col_mot1:
        if _pending_orders:
            _apex_badge_html = f'<span style="background:rgba(236,101,123,0.12); color:{NEG}; border:1px solid rgba(236,101,123,0.3); padding:4px 9px; border-radius:6px; font-size:11.5px; font-weight:700; display:inline-flex; align-items:center; gap:5px;"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="{NEG}" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="8" x2="12" y2="12"></line><line x1="12" y1="16" x2="12.01" y2="16"></line></svg> {len(_pending_orders)} ordini pronti per lunedì ore 15:30 CET</span>'
        elif not _apex_aligned:
            _apex_badge_html = f'<span style="background:rgba(201,164,76,0.15); color:{ACCENT}; border:1px solid rgba(201,164,76,0.35); padding:4px 9px; border-radius:6px; font-size:11.5px; font-weight:700; display:inline-flex; align-items:center; gap:5px;"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="{ACCENT}" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="8" x2="12" y2="12"></line><line x1="12" y1="16" x2="12.01" y2="16"></line></svg> Segnale e portafoglio non ancora riallineati</span>'
        else:
            _apex_badge_html = f'<span style="background:rgba(61,220,151,0.10); color:{POS}; border:1px solid rgba(61,220,151,0.25); padding:4px 9px; border-radius:6px; font-size:11.5px; font-weight:700; display:inline-flex; align-items:center; gap:5px;"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="{POS}" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"></polyline></svg> Portafoglio allineato · Nessun ordine da eseguire</span>'

        st_html(f"""
        <div style="background:{SURFACE}; border:1px solid {BORDER}; border-radius:10px; padding:16px 18px; height:100%;">
            <div style="display:flex; align-items:center; justify-content:space-between; margin-bottom:8px;">
                <div style="font-family:{FRAUNCES}; font-size:16px; font-weight:700; color:#3DDC97; display:flex; align-items:center; gap:8px;">
                    Apex Engine
                </div>
                <div style="font-size:11px; color:{MUTED};">Aggiornato venerdì sera</div>
            </div>
            <div style="font-size:12px; color:{MUTED}; margin-bottom:12px;">
                Motore attivo dinamico · 15 azioni stabili S&P 500 + Trend su obbligazioni, oro e Bitcoin
            </div>
            <div style="display:flex; justify-content:space-between; align-items:baseline; padding:10px 12px; background:rgba(255,247,237,0.02); border:1px solid {BORDER_STRONG}; border-radius:6px; margin-bottom:12px;">
                <span style="font-size:12px; color:{MUTED};">Quota Reale:</span>
                <span style="font-family:{MONO}; font-weight:700; font-size:13px; color:{BADGE_TEXT};">€ {apex_val_eur:,.0f} ({_real_apex_ratio*100:.1f}%)</span>
                <span style="font-size:11px; color:{MUTED}; margin-left:6px;">Obiettivo {_target_apex*100:.0f}%</span>
            </div>
            <div>{_apex_badge_html}</div>
        </div>
        """)

    with col_mot2:
        if _cx_rep.trim_alerts:
            _cx_badge_html = f'<span style="background:rgba(236,101,123,0.12); color:{NEG}; border:1px solid rgba(236,101,123,0.3); padding:4px 9px; border-radius:6px; font-size:11.5px; font-weight:700; display:inline-flex; align-items:center; gap:5px;"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="{NEG}" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"></path><line x1="12" y1="9" x2="12" y2="13"></line><line x1="12" y1="17" x2="12.01" y2="17"></line></svg> Ribilanciamento consigliato: {len(_cx_rep.trim_alerts)} strumento/i sopra soglia</span>'
        else:
            _cx_badge_html = f'<span style="background:rgba(61,220,151,0.10); color:{POS}; border:1px solid rgba(61,220,151,0.25); padding:4px 9px; border-radius:6px; font-size:11.5px; font-weight:700; display:inline-flex; align-items:center; gap:5px;"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="{POS}" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"></polyline></svg> Portafoglio bilanciato · Nessun trim necessario</span>'

        st_html(f"""
        <div style="background:{SURFACE}; border:1px solid {BORDER}; border-radius:10px; padding:16px 18px; height:100%;">
            <div style="display:flex; align-items:center; justify-content:space-between; margin-bottom:8px;">
                <div style="font-family:{FRAUNCES}; font-size:16px; font-weight:700; color:#C9A44C; display:flex; align-items:center; gap:8px;">
                    Convex Stack
                </div>
                <div style="font-size:11px; color:{MUTED};">Aggiornato mensilmente con il PAC</div>
            </div>
            <div style="font-size:12px; color:{MUTED}; margin-bottom:12px;">
                Portafoglio strategico PAC · Azioni mondiali, piccole aziende di valore, protezione anticrisi, oro e Bitcoin
            </div>
            <div style="display:flex; justify-content:space-between; align-items:baseline; padding:10px 12px; background:rgba(255,247,237,0.02); border:1px solid {BORDER_STRONG}; border-radius:6px; margin-bottom:12px;">
                <span style="font-size:12px; color:{MUTED};">Quota Reale:</span>
                <span style="font-family:{MONO}; font-weight:700; font-size:13px; color:{BADGE_TEXT};">€ {convex_val_eur:,.0f} ({_real_convex_ratio*100:.1f}%)</span>
                <span style="font-size:11px; color:{MUTED}; margin-left:6px;">Obiettivo {(1-_target_apex)*100:.0f}%</span>
            </div>
            <div>{_cx_badge_html}</div>
        </div>
        """)

    # 3. Ribilanciamento consigliato tra i due motori
    st_html(section_title("Ribilanciamento consigliato"))
    st_html(f"""
    <div class="glass-card-accent">
        <div style="font-size:14px; font-weight:700; color:{ACCENT}; margin-bottom:4px;">
            DIREZIONE CONSIGLIATA PER IL PROSSIMO VERSAMENTO PAC: {unified_data['smart_flow_destination'].upper()}
        </div>
        <div style="font-size:12.5px; color:{BADGE_TEXT}; line-height:1.5;">
            {unified_data['smart_flow_note']}
        </div>
    </div>
    """)

    # 4. Distribuzione del Patrimonio per Classe di Attivo
    st_html(section_title("Distribuzione del Patrimonio per Classe di Attivo"))
    _macro = unified_data["macro_breakdown"]
    canonical_classes = [
        "Azioni",
        "Obbligazioni",
        "Futures gestiti",
        "Oro",
        "Cryptovalute",
    ]
    macro_segs = [(k, _macro.get(k, 0.0) * 100.0, portfolio_manager.get_class_color(k)) for k in canonical_classes]
    if unified_data.get("idle_cash_pct", 0.0) > 0.001:
        macro_segs.append(("Liquidità", unified_data["idle_cash_pct"] * 100.0, portfolio_manager.get_class_color("Liquidità")))

    _tot_pct = sum(p for _, p, _ in macro_segs)
    if _tot_pct > 0:
        bar_segs = "".join(f'<div style="height:100%; width:{(pct/_tot_pct)*100:.2f}%; background:{col};" title="{label}: {pct:.1f}%"></div>' for label, pct, col in macro_segs)
        legend_items = "".join(
            f'<div style="display:flex; align-items:center; gap:6px;">{get_macro_class_svg(label, size=14, color=col)} <span style="opacity:0.85;">{label}</span> <b style="font-family:{MONO}; font-weight:700;">{pct:.1f}%</b></div>'
            for label, pct, col in macro_segs
        )
        st_html(f'<div style="display:flex; height:12px; border-radius:6px; overflow:hidden; border:1px solid {BORDER_STRONG}; margin-bottom:12px;">{bar_segs}</div>')
        st_html(f'<div style="display:flex; flex-wrap:wrap; gap:12px 20px; margin-bottom:20px; font-size:11.5px;">{legend_items}</div>')


    # 7. Parametri di Simulazione e Rata PAC
    with st.expander("Parametri Globali e Rata PAC (Simulazione)", expanded=False):
        st.caption("Configura i capitali di riferimento standard, il target di allocazione e la rata PAC per la simulazione globale.")
        p_c1, p_c2 = st.columns(2)
        with p_c1:
            cfg_apex_cap = st.number_input("Capitale di Riferimento Apex (€)", min_value=1000.0, value=clamp_for_widget(float(cfg.get("apex_capital_eur", 100000.0)), 1000.0), step=5000.0, format="%.0f")
            cfg_target_apex = st.slider("Target Allocazione Apex (%)", min_value=0, max_value=100, value=int(clamp_for_widget(cfg.get("target_apex_ratio", 0.0)*100, 0, 100)), step=5) / 100.0
        with p_c2:
            cfg_convex_cap = st.number_input("Capitale di Riferimento Convex (€)", min_value=1000.0, value=clamp_for_widget(float(cfg.get("convex_capital_eur", 100000.0)), 1000.0), step=5000.0, format="%.0f")
            # min_value=0.0 (non 50.0): un PAC a zero e' un input legittimo, gia' gestito
            # esplicitamente da portfolio_manager.compute_unified_portfolio come "nessun
            # versamento questo mese" — e page_convex.py lo permette con lo stesso minimo
            # (vedi clamp_for_widget per il bug reale che questo disallineamento ha causato).
            cfg_pac = st.number_input("Rata PAC Mensile (€)", min_value=0.0, value=clamp_for_widget(float(cfg.get("monthly_pac_eur", 500.0)), 0.0), step=50.0, format="%.0f")
        
        if st.button("Salva Parametri Globali", use_container_width=True, key="home_save_cfg"):
            new_cfg = {
                **cfg,
                "apex_capital_eur": cfg_apex_cap,
                "convex_capital_eur": cfg_convex_cap,
                "target_apex_ratio": cfg_target_apex,
                "target_convex_ratio": 1.0 - cfg_target_apex,
                "monthly_pac_eur": cfg_pac,
                "last_updated": datetime.date.today().strftime("%Y-%m-%d")
            }
            if portfolio_manager.save_config(new_cfg):
                st.toast("Parametri globali aggiornati per questa sessione.")
                st.rerun()
            else:
                st.error("Errore nel salvataggio.")




# ==============================================================================
# TAB 2: METRICHE COMBINATE & BACKTEST
# ==============================================================================
with tab_perf:
    _dual = portfolio_manager.get_combined_dual_engine_metrics(_target_apex)
    _dual_mdd_storico = _dual.get("max_drawdown_storico", _dual["max_drawdown"])

    st_html(f"""
    <div style="display:flex; gap:24px; flex-wrap:wrap; margin-bottom:16px;">
        {sub_hero_metric("Crescita Annua Lorda", f"{_dual['cagr_gross']*100:.2f}%", f"Netto, vendendo tutto: {_dual['cagr_net']*100:.2f}% annuo", POS if _dual['cagr_gross'] >= 0 else NEG, primary=True)}
        {sub_hero_metric("Indice di Sharpe", f"{_dual['sharpe']:.2f}", "Rendimento oltre la liquidità, rispetto al rischio", POS if _dual['sharpe'] >= 1.0 else None, primary=True)}
        {sub_hero_metric("Calo Massimo Storico", f"{_dual_mdd_storico*100:.2f}%", f"Massima discesa temporanea dal {_dual['storico_inizio']}", primary=True)}
    </div>
    <div style="display:flex; gap:20px; flex-wrap:wrap; margin-bottom:24px; padding-top:12px; border-top:1px solid {BORDER};">
        {sub_hero_metric("Volatilità Annua", f"{_dual['volatility']*100:.1f}%", "Oscillazione media annua del capitale")}
        {sub_hero_metric("Indice di Sortino", f"{_dual['sortino']:.2f}", "Protezione ed efficienza sui soli ribassi")}
        {sub_hero_metric("Correlazione tra Motori", f"{_dual['correlation']:.2f}", "0 = si muovono in modo indipendente, 1 = insieme")}
    </div>
    """)
    st.caption(
        f"Metriche in euro, al lordo delle imposte · Periodo di verifica recente: {_dual.get('test_period', '')} · "
        f"Storico completo: {_dual.get('storico_period', '')}."
    )

    # Carica serie combinata
    df_comb = portfolio_manager.load_combined_monthly_history(target_apex=_target_apex, target_convex=(1.0 - _target_apex))


    if not df_comb.empty:
        st_html(section_title("Curva Equity Combinata vs Benchmark", top="8px", bottom="8px"))
        _comb_start, _comb_end = df_comb.index.min(), df_comb.index.max()
        st.caption(f"Crescita di 100 € investiti nel portafoglio ({_target_apex*100:.0f}% Apex / {(1-_target_apex)*100:.0f}% Convex) a confronto con l'indice S&P 500 in euro ({_comb_start.year}–{_comb_end.year}).")


        selected_range = st.segmented_control(
            "Periodo", options=["6M", "1A", "3A", "Test (6A)", "Da Inizio"],
            default="Test (6A)", label_visibility="collapsed", key="comb_chart_range_ctrl"
        ) or "Test (6A)"

        last_dt = df_comb.index[-1]
        if selected_range == "6M":
            start_dt = last_dt - pd.DateOffset(months=6)
        elif selected_range == "1A":
            start_dt = last_dt - pd.DateOffset(years=1)
        elif selected_range == "3A":
            start_dt = last_dt - pd.DateOffset(years=3)
        elif selected_range in ("5A", "6A", "Test (6A)"):
            start_dt = pd.Timestamp("2020-09-30")
        else:
            start_dt = df_comb.index[0]

        _comb_plot = df_comb[df_comb.index >= start_dt].copy()
        _comb_plot["norm"] = (_comb_plot["value"] / _comb_plot["value"].iloc[0]) * 100.0

        s_spy_full = portfolio_manager.load_monthly_benchmark_spy(start_date=_comb_plot.index[0])
        common_dt = _comb_plot.index.intersection(s_spy_full.index)

        _comb_use_log = False
        if selected_range in ("3A", "5A", "Test (6A)", "Da Inizio"):
            _comb_use_log = st.toggle("Scala logaritmica", value=False, key="comb_log_scale")

        fig_comb = go.Figure()
        fig_comb.add_trace(go.Scatter(
            x=_comb_plot.index, y=_comb_plot["norm"], mode="lines",
            name=f"Apex Convex (Mix {_target_apex*100:.0f}/{(1-_target_apex)*100:.0f})",
            line=dict(color=ACCENT, width=2),
            fill=None if _comb_use_log else "tozeroy", fillcolor="rgba(201, 164, 76, 0.10)",
            hovertemplate="Base 100: %{y:.2f}<extra></extra>"
        ))
        if len(common_dt) > 0:
            _spy_aligned = s_spy_full.loc[common_dt]
            _spy_norm = (_spy_aligned / _spy_aligned.iloc[0]) * 100.0
            fig_comb.add_trace(go.Scatter(
                x=_spy_norm.index, y=_spy_norm, mode="lines", name="S&P 500 Benchmark",
                line=dict(color='#7A7266', width=1.5, dash='dot'),
                hovertemplate="S&P 500: %{y:.2f}<extra></extra>"
            ))

        # Linee verticali demarcazione Test Recente e Live
        _oos_start = pd.Timestamp("2020-09-30")
        if _comb_plot.index[0] <= _oos_start <= _comb_plot.index[-1]:
            fig_comb.add_vline(x=_oos_start, line=dict(color=MUTED, width=1, dash="dash"))
            fig_comb.add_annotation(x=_oos_start, y=1.0, yref="paper", yanchor="bottom",
                                    xanchor="left",
                                    text="Fase di test recente (2020) →", showarrow=False,
                                    font=dict(size=10, color=ACCENT))

        _live_start = pd.Timestamp("2026-09-14")
        if _comb_plot.index[0] < _live_start <= _comb_plot.index[-1]:
            fig_comb.add_vline(x=_live_start, line=dict(color="#3DDC97", width=1, dash="dash"))
            fig_comb.add_annotation(x=_live_start, y=0.88, yref="paper", yanchor="bottom",
                                    xanchor="right",
                                    text="← Inizio operatività reale (Settembre 2026)", showarrow=False,
                                    font=dict(size=10, color="#3DDC97"))

        fig_comb.update_layout(
            template="plotly_dark",
            paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
            font=dict(color=MUTED, family="Inter"),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0, font=dict(size=10)),
            margin=dict(t=30, b=10, l=10, r=10), height=280,
            xaxis=dict(range=[_comb_plot.index[0], _comb_plot.index[-1]], showgrid=False, tickfont=dict(size=10)),
            yaxis=dict(type="log") if _comb_use_log else dict(),
            yaxis_title="Base 100"
        )
        st.plotly_chart(fig_comb, use_container_width=True)

        st_html(section_title("Calo dal Massimo Storico", top="14px", bottom="6px"))
        fig_comb_dd = go.Figure()
        fig_comb_dd.add_trace(go.Scatter(
            x=_comb_plot.index, y=_comb_plot["drawdown"], fill="tozeroy", mode="lines",
            line=dict(color=NEG, width=1.2), fillcolor="rgba(236,101,123,0.15)",
            hovertemplate="%{x|%d %b %Y}<br>Calo: %{y:.2f}%<extra></extra>", name="Calo Combinato"
        ))
        if _comb_plot.index[0] <= _oos_start <= _comb_plot.index[-1]:
            fig_comb_dd.add_vline(x=_oos_start, line=dict(color=MUTED, width=1, dash="dash"))
        if _comb_plot.index[0] < _live_start <= _comb_plot.index[-1]:
            fig_comb_dd.add_vline(x=_live_start, line=dict(color="#3DDC97", width=1, dash="dash"))

        fig_comb_dd.update_layout(
            paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
            font=dict(color=MUTED, family="Inter"),
            xaxis=dict(range=[_comb_plot.index[0], _comb_plot.index[-1]], showgrid=False, tickfont=dict(size=10)),
            yaxis=dict(showgrid=True, gridcolor='rgba(255,247,237,0.05)', tickfont=dict(size=10), ticksuffix="%"),
            margin=dict(t=4, b=10, l=10, r=10), height=140, showlegend=False
        )
        st.plotly_chart(fig_comb_dd, use_container_width=True)

        st.caption("Percentuale di discesa temporanea dal valore massimo precedente, calcolata al lordo delle imposte.")

        st_html(section_title("Tabella dei Rendimenti Mese per Mese"))
        st_html(render_monthly_returns_html_table(df_comb))

    st_html(section_title("Perché Unire i Due Motori (Sinergia)"))
    st_html(f"""
    <div class="glass-card">
        <div style="font-size: 13px; color: {MUTED}; line-height: 1.6;">
            {_dual["synergy_summary"]}
        </div>
    </div>
    """)


# ==============================================================================
# TAB 3: GUIDA OPERATIVA & FISCALITÀ
# ==============================================================================
with tab_guide:
    st_html(section_title("La Routine Mensile in 3 Semplici Passi", top="0"))
    _flow_text = (
        f"Se Apex scende sotto il {(_target_apex-0.05)*100:.0f}% del capitale, il risparmio del mese va su Apex; altrimenti su Convex, senza vendere."
        if _target_apex > 0.05 else
        "Tutto il risparmio va su Convex. Oro e Bitcoin si vendono solo oltre 1,75 volte il target, a fine trimestre."
    )
    r1, r2, r3 = st.columns(3)
    with r1:
        st_html(f"""
        <div class="glass-card" style="text-align:center; height: 140px;">
            <div style="font-family:{FRAUNCES}; font-size:24px; color:{POS}; font-weight:700;">1</div>
            <div style="font-size:13.5px; font-weight:700; color:{BADGE_TEXT}; margin:6px 0;">Venerdì Sera: Apex Engine</div>
            <div style="font-size:12px; color:{MUTED}; line-height:1.4;">Controlla se la strategia attiva segnala acquisti o vendite da eseguire il lunedì successivo all'apertura dei mercati.</div>
        </div>
        """)
    with r2:
        st_html(f"""
        <div class="glass-card" style="text-align:center; height: 140px;">
            <div style="font-family:{FRAUNCES}; font-size:24px; color:{ACCENT}; font-weight:700;">2</div>
            <div style="font-size:13.5px; font-weight:700; color:{BADGE_TEXT}; margin:6px 0;">Inizio Mese: Convex Stack</div>
            <div style="font-size:12px; color:{MUTED}; line-height:1.4;">Investi il risparmio mensile (PAC) sullo strumento più indietro rispetto al target: riequilibri senza vendere.</div>
        </div>
        """)
    with r3:
        st_html(f"""
        <div class="glass-card" style="text-align:center; height: 140px;">
            <div style="font-family:{FRAUNCES}; font-size:24px; color:#8B7FC7; font-weight:700;">3</div>
            <div style="font-size:13.5px; font-weight:700; color:{BADGE_TEXT}; margin:6px 0;">Ribilanciamento Intelligente</div>
            <div style="font-size:12px; color:{MUTED}; line-height:1.4;">{_flow_text}</div>
        </div>
        """)

    st_html(section_title("I Due Motori a Confronto"))
    m_col1, m_col2 = st.columns(2)
    with m_col1:
        st_html(f"""
        <div class="glass-card" style="height: 195px;">
            <div style="font-family:{MONO}; font-size:14px; font-weight:700; color:{POS}; display:flex; align-items:center; gap:6px;">Apex Engine (Motore Attivo)</div>
            <div style="font-size:12px; color:{MUTED}; line-height:1.5; margin-top:8px;">
                Strategia dinamica: seleziona le 15 aziende dell'S&P 500 meno sensibili alle oscillazioni di mercato (basso beta) e segue i trend positivi di oro, obbligazioni e Bitcoin. Compra e vende spesso, quindi paga le tasse ogni anno.
                Quando i mercati azionari entrano in crisi prolungata, chiude le posizioni a rischio e resta in liquidità.
            </div>
        </div>
        """)
    with m_col2:
        st_html(f"""
        <div class="glass-card" style="height: 195px;">
            <div style="font-family:{MONO}; font-size:14px; font-weight:700; color:{ACCENT}; display:flex; align-items:center; gap:6px;">Convex Stack (Motore Strategico PAC)</div>
            <div style="font-size:12px; color:{MUTED}; line-height:1.5; margin-top:8px;">
                Portafoglio solido per l'accumulo a lungo termine: sfrutta fondi istituzionali efficienti senza creare debito personale.
                Combina azioni globali, piccole aziende ad alto valore, protezione attiva per le crisi, oro fisico e Bitcoin.
            </div>
        </div>
        """)


    st_html(section_title("Vantaggi Fiscali: Recupero delle Minusvalenze"))
    st_html(f"""
    <div class="glass-card">
        <div style="font-size: 13px; color: {MUTED}; line-height: 1.6;">
            <strong>Guadagni.</strong> Quelli degli ETF (NTSG, AVWS, DBMFE) pagano sempre il 26% e non si compensano. Quelli di <strong>oro ETC (PPFB)</strong> e <strong>Bitcoin ETP (WBTC)</strong> pagano il 26%, ma si compensano con le perdite passate.<br>
            <strong>Perdite.</strong> Anche quelle degli ETF entrano nello zainetto fiscale, per quattro anni, e riducono la tassa su oro, Bitcoin ETP e azioni.<br>
            <strong>Bitcoin diretto.</strong> Dal 2026 paga il 33% e le sue perdite non si compensano con gli altri titoli: per questo si usa l'ETP.<br>
            <strong>Bollo.</strong> 0,2% l'anno sul valore del portafoglio, già compreso nei rendimenti netti.
        </div>
    </div>
    """)

    st_html(f"""
    <div style="margin-top: 24px; padding: 14px; background: rgba(255,247,237,0.02); border: 1px solid {BORDER}; border-radius: 8px; font-size: 11.5px; color: {MUTED}; line-height: 1.5;">
        Questo strumento è di supporto informativo e decisionale e non costituisce consulenza finanziaria personalizzata.
        Le performance passate e le simulazioni storiche non garantiscono risultati futuri.
    </div>
    """)
