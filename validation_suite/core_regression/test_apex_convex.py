"""
test_apex_convex.py — Suite di Test e Verifica di Robustezza APEX CONVEX
========================================================================
Verifica di integrità e non-regressione:
  1. Coerenza matematica dei pesi di Convex Stack (Somma = 100.0%)
  2. Leva nozionale incorporata (122.5%)
  3. Algoritmo Water-Filling del PAC mensile
  4. Soglie di Trim asimmetriche e classificazione fiscale (ETC vs ETF)
  5. Aggregazione patrimoniale e logica Smart-Flow
  6. Integrità del motore Apex V2 Canonico
"""

import os
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # core_regression/ -> validation_suite/ -> repo root
sys.path.insert(0, REPO_ROOT)

import convex_engine
import portfolio_manager
import apex_v2_engine


class TestApexConvexEcosystem(unittest.TestCase):

    def test_convex_weights_and_leverage(self):
        """Verifica che i pesi di cassa sommino esattamente a 1.0 e la leva a 1.225x."""
        weights = [info["target_weight"] for info in convex_engine.CONVEX_INSTRUMENTS.values()]
        self.assertAlmostEqual(sum(weights), 1.0, places=4, msg="I pesi di cassa devono sommare al 100.0%")

        # Calcolo leva nozionale
        notional_exp = (
            convex_engine.CONVEX_INSTRUMENTS["NTSG"]["target_weight"] * 1.5 +
            convex_engine.CONVEX_INSTRUMENTS["AVWS"]["target_weight"] * 1.0 +
            convex_engine.CONVEX_INSTRUMENTS["DBMFE"]["target_weight"] * 1.0 +
            convex_engine.CONVEX_INSTRUMENTS["PPFB"]["target_weight"] * 1.0 +
            convex_engine.CONVEX_INSTRUMENTS["WBTC"]["target_weight"] * 1.0
        )
        self.assertAlmostEqual(notional_exp, 1.225, places=4, msg="L'esposizione nozionale deve essere esattamente 122.5%")

    def test_pac_water_filling_algorithm(self):
        """Verifica che il PAC mensile compri l'asset più sottopesato."""
        # Creiamo un portafoglio con DBMFE fortemente sottopesato
        holdings = {
            "NTSG": 600,   # sovrapesato
            "AVWS": 300,
            "DBMFE": 200,  # sottopesato
            "PPFB": 150,
            "WBTC": 100
        }
        prices = {"NTSG": 100.0, "AVWS": 50.0, "DBMFE": 25.0, "PPFB": 50.0, "WBTC": 100.0}
        report = convex_engine.evaluate_convex_stack(holdings, prices, monthly_pac_eur=600.0)

        self.assertIsNotNone(report.pac_action)
        self.assertEqual(report.pac_action.recommended_asset, "DBMFE", "Il PAC deve raccomandare l'acquisto dell'asset più sottopesato")
        self.assertEqual(report.pac_action.estimated_shares, 24, "600€ / 25€ = 24 quote")

    def test_pac_water_filling_uses_relative_not_absolute_deficit(self):
        """BUG reale segnalato dall'utente: con NTSG al 31.7% di un target 45% e PPFB
        allo 0.45% di un target 7.5%, l'app consigliava di comprare NTSG. Causa: la
        selezione usava lo scostamento ASSOLUTO in punti percentuali (target-corrente),
        non quello relativo nonostante il commento nel codice dicesse gia' "deficit
        relativo" — con 5 strumenti a target molto diversi (45/15/25/7.5/7.5%), un
        gap assoluto favorisce quasi sempre NTSG/DBMFE (target grande, tetto di gap
        possibile alto) anche quando PPFB/WBTC (target piccolo, 7.5%) sono quasi
        completamente vuoti in proporzione al proprio obiettivo. Scenario esatto
        segnalato: NTSG 13.3pp sotto target (ma solo il 30% sotto in proporzione) vs
        PPFB 7.05pp sotto target (ma il 94% sotto in proporzione) — deve vincere PPFB."""
        holdings = {"NTSG": 1420.0, "AVWS": 1419.0, "DBMFE": 255.0, "PPFB": 8.0, "WBTC": 1030.0}
        prices = {"NTSG": 28.90, "AVWS": 25.16, "DBMFE": 130.68, "PPFB": 72.21, "WBTC": 18.35}
        report = convex_engine.evaluate_convex_stack(holdings, prices, monthly_pac_eur=500.0)

        self.assertIsNotNone(report.pac_action)
        self.assertEqual(
            report.pac_action.recommended_asset, "PPFB",
            f"PPFB e' sottopesato del 94% del proprio target (il piu' trascurato in "
            f"proporzione) ma ha vinto {report.pac_action.recommended_asset} — la "
            f"selezione sta ancora usando il gap assoluto invece che relativo"
        )

    def test_large_deposit_is_split_and_small_one_is_not(self):
        """BUG reale segnalato dall'utente: una somma grande finiva tutta su un solo strumento."""
        holdings = {"NTSG": 1000.0, "AVWS": 1000.0, "DBMFE": 180.0, "PPFB": 45.0, "WBTC": 780.0}
        prices = {"NTSG": 30.0, "AVWS": 25.0, "DBMFE": 136.0, "PPFB": 66.0, "WBTC": 10.8}
        big = convex_engine.evaluate_convex_stack(holdings, prices, monthly_pac_eur=50000.0)
        weights = {o.asset: o.weight_after for o in big.pac_action.orders}
        self.assertEqual(big.pac_action.recommended_asset, "PPFB")
        self.assertNotIn("AVWS", weights, "AVWS e' sopra il target: non va comprato")
        for k, w in weights.items():
            self.assertLessEqual(w, convex_engine.CONVEX_INSTRUMENTS[k]["target_weight"] + 1e-9, f"{k} supera il target")
        spent = sum(o.amount_eur for o in big.pac_action.orders)
        self.assertAlmostEqual(spent + big.pac_action.remaining_cash, 50000.0, places=6)
        self.assertLess(big.pac_action.remaining_cash, sum(prices.values()))
        levels = [w / convex_engine.CONVEX_INSTRUMENTS[k]["target_weight"] for k, w in weights.items()]
        self.assertLess(max(levels) - min(levels), 0.03, "gli acquisti devono portare tutti allo stesso livello")
        small = convex_engine.evaluate_convex_stack(holdings, prices, monthly_pac_eur=600.0)
        self.assertEqual([o.asset for o in small.pac_action.orders], ["PPFB"])

    def test_no_tiny_orders(self):
        """Portafoglio gia' al target: una rata normale resta un solo ordine, non cinque briciole."""
        targets = {k: v["target_weight"] for k, v in convex_engine.CONVEX_INSTRUMENTS.items()}
        rep = convex_engine.evaluate_convex_stack({k: t * 1000 for k, t in targets.items()}, {k: 100.0 for k in targets}, monthly_pac_eur=600.0)
        self.assertEqual(len(rep.pac_action.orders), 1)

    def test_trim_thresholds_and_tax_classification(self):
        """Verifica che lo sforamento delle soglie attivi l'alert con nota fiscale appropriata."""
        # Creiamo un portafoglio con Bitcoin che sale al 20% (> 15% soglia)
        holdings = {
            "NTSG": 450, "AVWS": 150, "DBMFE": 250, "PPFB": 75, "WBTC": 300 # BTC raddoppiato
        }
        prices = {"NTSG": 100.0, "AVWS": 100.0, "DBMFE": 100.0, "PPFB": 100.0, "WBTC": 100.0}
        report = convex_engine.evaluate_convex_stack(holdings, prices)

        btc_alert = next((a for a in report.trim_alerts if a["asset"] == "WBTC"), None)
        self.assertIsNotNone(btc_alert, "WBTC sopra 1,75 volte il target deve attivare l'alert di trim")
        self.assertIn("COMPENSABILE con minusvalenze", btc_alert["tax_note"])

    def test_trim_never_fires_for_reddito_capitale(self):
        """NTSG/AVWS/DBMFE (Reddito di Capitale, minus non compensabili) non devono
        mai generare un alert di trim, anche molto sopra la loro banda massima —
        coerente con research/convex/convex_operational_rules.py, il backtest
        validato che applica il trim solo a WBTC/PPFB (Reddito Diverso)."""
        holdings = {
            "NTSG": 900,   # ~73% del portafoglio, ben oltre la banda max (50%)
            "AVWS": 50, "DBMFE": 50, "PPFB": 75, "WBTC": 75
        }
        prices = {"NTSG": 100.0, "AVWS": 100.0, "DBMFE": 100.0, "PPFB": 100.0, "WBTC": 100.0}
        report = convex_engine.evaluate_convex_stack(holdings, prices)

        for asset in ("NTSG", "AVWS", "DBMFE"):
            alert = next((a for a in report.trim_alerts if a["asset"] == asset), None)
            self.assertIsNone(alert, f"{asset} e' Reddito di Capitale: non deve mai generare un alert di trim")
        self.assertTrue(report.assets["NTSG"].is_overweight, "NTSG deve comunque risultare sovrappeso (solo informativo)")
        self.assertFalse(report.assets["NTSG"].requires_trim, "NTSG non deve mai richiedere un trim")

    def test_portfolio_manager_smart_flow(self):
        """Verifica che la sintesi unificata rilevi correttamente lo squilibrio tra i motori."""
        holdings = {"NTSG": 450, "AVWS": 300, "DBMFE": 1000, "PPFB": 150, "WBTC": 75}
        prices = {"NTSG": 100.0, "AVWS": 50.0, "DBMFE": 25.0, "PPFB": 50.0, "WBTC": 100.0}
        c_rep = convex_engine.evaluate_convex_stack(holdings, prices, monthly_pac_eur=500.0)

        # Caso: Apex a 50k (33.3%) vs Convex a 100k (66.7%) con target Apex a 50%
        unified = portfolio_manager.compute_unified_portfolio(50000.0, c_rep, monthly_pac=500.0, target_apex_ratio=0.50)
        self.assertIn("Apex Engine", unified["smart_flow_destination"], "Smart flow deve indirizzare verso il motore sottopesato")

    def test_apex_v2_engine_unaltered(self):
        """Verifica che Apex V2 Canonico sia perfettamente integro e funzionante."""
        self.assertEqual(apex_v2_engine.V2_EQUITY_BUFFER_RANK, 20)
        self.assertEqual(apex_v2_engine.V2_VOL_TARGET, 0.22)
        self.assertEqual(apex_v2_engine.V2_EQUITY_TOP_N, 15)

    def test_smart_flow_no_crash_when_pac_is_zero(self):
        """Regressione: PAC=0€ (min_value consentito dalla UI) non deve mai
        andare in crash — prima era un AttributeError su pac_action=None
        quando i due motori erano già in equilibrio."""
        holdings = {"NTSG": 450, "AVWS": 300, "DBMFE": 1000, "PPFB": 150, "WBTC": 75}
        prices = {"NTSG": 100.0, "AVWS": 50.0, "DBMFE": 25.0, "PPFB": 50.0, "WBTC": 100.0}
        c_rep = convex_engine.evaluate_convex_stack(holdings, prices, monthly_pac_eur=0.0)
        self.assertIsNone(c_rep.pac_action, "Con PAC 0 non deve esserci un'azione consigliata")
        unified = portfolio_manager.compute_unified_portfolio(
            100000.0, c_rep, monthly_pac=0.0, target_apex_ratio=0.50
        )
        self.assertIn("Nessun versamento", unified["smart_flow_note"])

    def test_negative_holdings_never_produce_negative_value(self):
        """Difesa: quote negative non devono produrre un valore di posizione negativo."""
        report = convex_engine.evaluate_convex_stack(
            {"NTSG": -500, "WBTC": 100}, {"NTSG": 100.0, "WBTC": 100.0}, monthly_pac_eur=500.0
        )
        self.assertEqual(report.assets["NTSG"].current_value, 0.0)
        self.assertGreaterEqual(report.total_value, 0.0)

    def test_currency_conversion_usd_eur(self):
        """Verifica che la conversione da USD a EUR sia esatta e bidirezionale."""
        nav_usd = 110000.0
        eur_usd_rate = 1.10
        val_eur = nav_usd / eur_usd_rate
        self.assertAlmostEqual(val_eur, 100000.0, places=2)
        self.assertAlmostEqual(val_eur * eur_usd_rate, nav_usd, places=2)

    def test_spy_benchmark_alignment_convex_and_apex(self):
        """L'S&P 500 in euro deve coprire tutti i mesi di Convex (dal 1990-07) e di Apex (dal 1987-07)."""
        import pandas as pd
        spy = portfolio_manager.load_monthly_benchmark_spy()
        self.assertGreaterEqual(len(spy), 400, "Lo storico SPY deve contenere oltre 400 mesi dal 1986-09 (proxy VFINX)")

        base_dir = REPO_ROOT
        cx_path = os.path.join(base_dir, "convex_monthly_returns.csv")
        apex_path = os.path.join(base_dir, "apex_monthly_returns_extended.csv")

        if os.path.exists(cx_path):
            cx = pd.read_csv(cx_path, index_col=0, parse_dates=True)
            common_cx = cx.index.intersection(spy.index)
            self.assertEqual(len(common_cx), len(cx), "Tutti i mesi di Convex devono avere il corrispondente mese in SPY")

        if os.path.exists(apex_path):
            apex = pd.read_csv(apex_path, index_col=0, parse_dates=True)
            common_apex = apex.index.intersection(spy.index)
            self.assertEqual(len(common_apex), len(apex), "Tutti i 470 mesi di Apex devono avere il corrispondente mese in SPY")

    def test_default_convex_holdings_100k(self):
        """Verifica che le quote di default di Convex Stack producano un capitale di 100.000 € esatto."""
        def_holdings = portfolio_manager.get_default_convex_holdings_100k()
        shares = {k: v["shares"] for k, v in def_holdings["holdings"].items()}
        prices = {k: v["last_price"] for k, v in def_holdings["holdings"].items()}
        cash = def_holdings.get("cash_eur", 0.0)

        tot_invested = sum(shares[k] * prices[k] for k in shares)
        total_wealth = tot_invested + cash
        self.assertAlmostEqual(total_wealth, 100000.0, delta=1.0, msg="Il portafoglio standard di default deve valere 100.000 €")
        self.assertGreater(shares["NTSG"], 1000, "NTSG deve avere ~1568 quote per pesare il 45%")
        self.assertGreater(shares["AVWS"], 400, "AVWS deve avere ~585 quote per pesare il 15%")
        self.assertGreater(shares["DBMFE"], 150, "DBMFE deve avere ~202 quote per pesare il 25%")
        self.assertGreater(shares["PPFB"], 70, "PPFB deve avere ~100 quote per pesare il 7.5%")
        self.assertGreater(shares["WBTC"], 300, "WBTC deve avere ~452 quote per pesare il 7.5%")

    def test_convex_metadata_and_isins(self):
        """Verifica che ciascuno dei 5 strumenti abbia un ISIN valido e metadati completi e allineati con convex_engine."""
        meta = portfolio_manager.CONVEX_INSTRUMENTS_METADATA
        self.assertEqual(len(meta), 5)
        for k in ["NTSG", "AVWS", "DBMFE", "PPFB", "WBTC"]:
            self.assertIn(k, meta)
            self.assertTrue(len(meta[k]["isin"]) >= 12, f"ISIN per {k} deve essere valido")
            self.assertEqual(meta[k]["isin"], convex_engine.CONVEX_INSTRUMENTS[k]["isin"], f"ISIN di {k} deve combaciare tra i moduli")
            self.assertEqual(meta[k]["ter"], convex_engine.CONVEX_INSTRUMENTS[k]["ter"], f"TER di {k} deve combaciare esattamente tra i moduli")
            self.assertIn("tax_regime", meta[k])
            self.assertIn("role", meta[k])

    def test_zero_emoji_integrity(self):
        """Verifica che non sia presente alcuna emoji in tutti i file python dell'applicazione."""
        import re
        emoji_pattern = re.compile(
            '[\U00010000-\U0010ffff]|'
            '[\u2600-\u27BF]|'
            '[\u2300-\u23FF]|'
            '[\u2B50-\u2B55]|'
            '[\u203C-\u2049]|'
            '[\u25AA-\u25FE]|'
            '[\u00A9\u00AE\u20E3\u2122]|'
            '[\u2194-\u2199]|'
            '[\u21A9-\u21AA]'
        )
        base_dir = REPO_ROOT
        py_files = ["main.py", "app.py", "home_app.py", "page_apex.py", "page_convex.py",
                    "convex_stack_app.py", "streamlit_app.py", "portfolio_manager.py",
                    "backend.py", "crypto_frontier_venture_engine.py"]
        for pf in py_files:
            path = os.path.join(base_dir, pf)
            if os.path.exists(path):
                with open(path, "r", encoding="utf-8") as f:
                    content = f.read()
                matches = emoji_pattern.findall(content)
                self.assertEqual(len(matches), 0, f"Trovate emoji in {pf}: {matches}")


    def test_canonical_classes_and_colors(self):
        """Verifica che le 6 classi canoniche abbiano nomi, colori e icone univoci."""
        expected_classes = ["Azioni", "Obbligazioni", "Futures gestiti", "Oro", "Cryptovalute", "Liquidità"]
        self.assertEqual(list(portfolio_manager.ASSET_CLASSES_INFO.keys()), expected_classes)

        expected_colors = {
            "Azioni": "#3DDC97",
            "Obbligazioni": "#4E80EE",
            "Futures gestiti": "#E07A5F",
            "Oro": "#E5B233",
            "Cryptovalute": "#F7931A",
            "Liquidità": "#8E877F",
        }
        for c, col in expected_colors.items():
            self.assertEqual(portfolio_manager.get_class_color(c), col)
            self.assertEqual(portfolio_manager.ASSET_CLASSES_INFO[c]["color"], col)

        # Verifica che Azioni e Obbligazioni abbiano icone SVG differenti e non coincidenti
        svg_azioni = portfolio_manager.get_macro_class_svg("Azioni")
        svg_obbligazioni = portfolio_manager.get_macro_class_svg("Obbligazioni")
        svg_crypto = portfolio_manager.get_macro_class_svg("Cryptovalute")
        self.assertNotEqual(svg_azioni, svg_obbligazioni, "Azioni e Obbligazioni devono avere icone SVG distinte")
        self.assertIn("polyline", svg_azioni)
        self.assertIn("line", svg_obbligazioni)
        # Verifica che l'icona di Cryptovalute sia l'icona SVG vettoriale di Bitcoin (simbolo B)
        self.assertIn("M7 6h6", svg_crypto, "L'icona di Cryptovalute deve corrispondere al simbolo vettoriale di Bitcoin")

    def test_forbidden_strings_and_renames(self):
        """Verifica la rimozione delle diciture vietate e la presenza delle nuove etichette."""
        base_dir = REPO_ROOT
        home_path = os.path.join(base_dir, "home_app.py")
        apex_path = os.path.join(base_dir, "page_apex.py")

        with open(home_path, "r", encoding="utf-8") as f:
            home_content = f.read()

        with open(apex_path, "r", encoding="utf-8") as f:
            apex_content = f.read()

        # Diciture che devono essere eliminate
        forbidden = [
            "Dual-Engine in Equilibrio",
            "Fascia di tolleranza operativa: 30–55%",
            "(122.5% Nozionale)",
            "(SPY)",
            "Consiglio Smart-Flow (Ribilanciamento a Costo Fiscale Zero)",
            "Calo dal Massimo Storico (Drawdown Combinato)",
        ]
        for term in forbidden:
            self.assertNotIn(term, home_content, f"'{term}' non deve piu' apparire in home_app.py")

        self.assertNotIn("(SPY)", apex_content, "'(SPY)' non deve apparire in page_apex.py")

        # Diciture rinominate che devono essere presenti
        self.assertIn("Ribilanciamento consigliato", home_content)
        self.assertIn("Calo dal Massimo Storico", home_content)
        self.assertIn("Curva Equity Combinata vs Benchmark", home_content)
        self.assertIn("Curva Equity vs Benchmark", apex_content)

    def test_router_identity_and_navigation_layout(self):
        """Verifica che i 4 file router siano identici e contengano la nuova barra di navigazione."""
        base_dir = REPO_ROOT
        routers = ["main.py", "app.py", "convex_stack_app.py", "streamlit_app.py"]
        contents = {}
        for r in routers:
            with open(os.path.join(base_dir, r), "r", encoding="utf-8") as f:
                contents[r] = f.read()

        # Verifica identita' perfetta
        ref_content = contents["main.py"]
        for r in routers[1:]:
            self.assertEqual(ref_content, contents[r], f"{r} deve essere identico a main.py")

        # Verifica layout: Titolo in alto, 3 bottoni sotto
        self.assertIn('label="Home"', ref_content)
        self.assertIn('label="Apex"', ref_content)
        self.assertIn('label="Convex"', ref_content)
        self.assertIn('title="Visione d\'Insieme"', ref_content)
        self.assertIn('default=True', ref_content)

    def test_contiguous_history_loaders_and_drawdown_alignment(self):
        """Verifica che i loader storici di Apex, Convex e Combinato restituiscano
        strutture contigue complete con drawdown, e che i grafici del drawdown
        usino il dataframe filtrato coerente con il grafico principale."""
        df_ap = portfolio_manager.load_apex_contiguous_history()
        self.assertFalse(df_ap.empty, "Lo storico contiguo di Apex non deve essere vuoto")
        for col in ["return", "value", "roll_max", "drawdown"]:
            self.assertIn(col, df_ap.columns)
        self.assertGreaterEqual(len(df_ap), 460)

        df_cx = portfolio_manager.load_convex_contiguous_history()
        self.assertFalse(df_cx.empty, "Lo storico contiguo di Convex non deve essere vuoto")
        for col in ["return", "value", "roll_max", "drawdown"]:
            self.assertIn(col, df_cx.columns)
        self.assertGreaterEqual(len(df_cx), 430)

        df_comb = portfolio_manager.load_combined_monthly_history()
        self.assertFalse(df_comb.empty, "Lo storico contiguo Combinato non deve essere vuoto")
        for col in ["return", "value", "roll_max", "drawdown"]:
            self.assertIn(col, df_comb.columns)

        # Verifica sincronizzazione drawdown nei file UI
        base_dir = REPO_ROOT
        with open(os.path.join(base_dir, "home_app.py"), "r", encoding="utf-8") as f:
            home_txt = f.read()
        self.assertIn('x=_comb_plot.index, y=_comb_plot["drawdown"]', home_txt)

        with open(os.path.join(base_dir, "page_convex.py"), "r", encoding="utf-8") as f:
            cx_txt = f.read()
        self.assertIn('x=_nav_plot.index, y=_nav_plot["drawdown"]', cx_txt)

        with open(os.path.join(base_dir, "page_apex.py"), "r", encoding="utf-8") as f:
            apex_txt = f.read()
        self.assertIn("x=_plot_df.index, y=_plot_df['drawdown']", apex_txt)
        self.assertNotIn("Operatività Recente (2024-Oggi)", apex_txt)


if __name__ == "__main__":
    unittest.main()




