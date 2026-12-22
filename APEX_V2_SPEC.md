# Apex v2.5 — Specifica Operativa

Documento di riferimento non ambiguo per il motore Apex, sostituto del waterfall
macro + selezione momentum Top-20 descritto in `README.md` (v1). Sostituisce quella
logica sulla base dei risultati in `research/` e dell'audit indipendente del
2026-08-27 (vedi report "Apex Audit" e "Apex Allocation").

**Versioning — v2 → v2.5:** questo stesso documento copre sia v2 (timing multi-asset
+ basket azionario a bassa volatilità, in produzione dal deploy iniziale) sia v2.5
(stessa architettura, criterio di selezione del basket passato a **basso beta vs
SPY** — §8.29, deciso dopo 5+ giri di verifica indipendenti). Non è stato creato un
documento separato per evitare di duplicare le sezioni 1-3/5-7 identiche tra le due
versioni — §4 e §8.29 riflettono lo stato attuale (v2.5, in produzione); §8.1-8.28
restano il registro storico delle decisioni che hanno portato a v2, incluse quelle poi
superate da v2.5 dove esplicitamente indicato. Nomi di file/modulo (`apex_v2_engine.py`,
`APEX_V2_SPEC.md`) restano invariati per non rompere i riferimenti incrociati nel
codice — il numero di versione è un'etichetta, non un namespace.

**Perché questa versione esiste:** un audit statistico rigoroso (test a ingresso
casuale, Deflated Sharpe Ratio, Probability of Backtest Overfitting via CSCV) ha
dimostrato che la selezione di singoli titoli per momentum del motore v1 ha
**expectancy negativa e statisticamente significativa** su universo point-in-time
corretto (E(R) = -0.063R, IC 95% [-0.081,-0.044]). Il motore v2 descritto qui **non
seleziona titoli per generare alpha di selezione** — usa titoli individuali solo come
veicolo fiscalmente efficiente per un'esposizione azionaria (a bassa volatilità in
v2, a basso beta vs SPY in v2.5 — §8.29; in entrambi i casi non per generare alpha
di stock-picking, solo per il carattere fiscale "redditi diversi").
L'alpha reale del sistema viene dal *timing* tra classi di attivo (trend-following
multi-asset), verificato con regressione CAPM: alpha annualizzato 10.6-11.1%,
p<0.001, confermato anche su split temporale in-sample/out-of-sample.

---

## 1. Universo e strumenti

| Ruolo | Strumento/i | Note |
|---|---|---|
| Segnale di timing azionario | SPY | Solo per il segnale — non è la posizione detenuta |
| Posizione azionaria reale | Basket di 15 titoli individuali | Selezionati per basso beta (vs SPY, §8.29) tra i membri storici (point-in-time) dell'S&P 500 |
| Obbligazionario | IEF (ETF Treasury 7-10y) | Sia segnale sia posizione |
| Oro | GLD (ETF oro fisico) | Sia segnale sia posizione |
| Crypto | BTC-USD tramite ETP. **Dal 22/12/2026 la rotazione altcoin e' tolta (§26.3)**; quanto segue e' storico | Sia segnale (BTC-USD, regime dual bull/bear) sia posizione. **Aggiornamento**: la rotazione verso altcoin, testata e respinta nella v2 originale (peggiorava Sharpe/Calmar — vedi nota sotto), è stata reintrodotta in produzione con un disegno diverso (breakout Donchian + gate di ampiezza "altseason", non selezione per momentum) — vedi `CRYPTO_VENTURE_SPEC.md` per la spec completa e §8.32 sotto |
| Porto sicuro / cash-equivalent | Cash residuo (non investito) | Nella versione di ricerca era SHY; in produzione, se SHY non è tradabile facilmente, tenere cash puro — l'impatto misurato è marginale |

**Perché titoli individuali e non un ETF azionario:** un ETF UCITS genera "redditi di
capitale" in Italia (imponibili, non compensabili con minusvalenze). Titoli
individuali generano "redditi diversi" (compensabili, riporto 4 anni) — la stessa
logica già presente in `Apex_Test_Plan.md` §6-8 per l'integrazione fiscale con Convex.
**Verificare con un commercialista prima di operare** — non è un parere fiscale.

---

## 2. Segnale di timing (per ciascuna delle 4 classi, indipendente)

Calcolato a **fine mese** (ultima barra settimanale del mese), su barre **settimanali**.

```
MA(classe)        = media mobile semplice a 40 settimane del prezzo del proxy di segnale
distanza(classe)  = prezzo_oggi / MA(classe) - 1
```

**Isteresi (elimina i falsi segnali):**
```
se la classe era GIA' attiva:   resta attiva se distanza > -2%
se la classe era GIA' inattiva: diventa attiva se distanza > +2%
```
Lo stato (attiva/inattiva) di ciascuna classe si porta avanti da un mese al successivo.
Non esiste una soglia neutra unica: la banda -2%/+2% è intenzionale (isteresi).

**Peso di base:** ciascuna classe attiva riceve 1/4 del capitale nozionale (25%);
ciascuna classe inattiva riceve 0% (quel 25% va a cash/porto sicuro).

---

## 3. Vol-targeting di portafoglio (scala l'esposizione totale)

Dopo aver calcolato i pesi di base (§2), si scala l'intera esposizione per centrare
una volatilità di portafoglio dichiarata — **mai a leva**, solo riducendo verso cash.

```
vol(classe, 12w)  = deviazione standard dei rendimenti settimanali delle ultime 12
                    settimane del proxy di segnale, annualizzata (× sqrt(52))
vol_portafoglio   = somma pesata: Σ peso_base(classe) × vol(classe, 12w)
                    (stima grezza, non usa la matrice di covarianza — se erra, erra
                    per eccesso di cautela, non per difetto)

fattore_scala     = min(1.0, target_vol / vol_portafoglio)     [target_vol = 13%]

peso_finale(classe) = peso_base(classe) × fattore_scala
peso_cash            = 1 - Σ peso_finale(classe)
```

**Perché 13%:** centro del plateau 12-15% testato (Sharpe 1.37-1.42, Calmar 0.91-0.98
su questo intervallo). Non è il valore che massimizza un singolo backtest — è stato
scelto perché qualunque valore nell'intervallo 8-25% batte nettamente la versione
senza vol-targeting, e 12-15% è vicino alla convenzione istituzionale comune (10-15%)
per questo tipo di overlay.

**Perché funziona (e quando NON funziona):** il beneficio viene specificamente dal
contenere i picchi di volatilità di BTC quando occupa il suo slot. Sullo stesso
disegno senza crypto (2004-2026), il vol-targeting è stato testato e **non aiuta**
(Calmar 0.40-0.55 contro 0.55 senza) — è un risultato atteso e coerente, non un
difetto: se avesse aiutato ugualmente anche senza la fonte di volatilità che dovrebbe
contenere, sarebbe stato un segnale di overfitting, non di robustezza.

---

## 4. Selezione del basket azionario (quando la classe Equity è attiva)

**Universo ammissibile:** titoli storicamente membri dell'S&P 500 alla data (non la
composizione odierna applicata retroattivamente — vedi audit, finding critico #1).

**Criterio di selezione:** **Trend-Filtered Low-Beta** (BAB + Prezzo > SMA40 — vedi §8.31).
Tra i titoli con prezzo superiore alla media mobile a 40 settimane (esclusione preventiva di value traps
e titoli difensivi in declino secolare), si selezionano i titoli a beta a 26 settimane rispetto a SPY
**crescente** (si preferiscono i titoli a bassa sensibilità sistematica al mercato — inclusi beta
negativi, ordinamento per valore crescente non per valore assoluto). Validato su 638 titoli point-in-time
(2012-2026): il filtro di trend innalza il CAGR netto da 16.95% a 18.70% (+1.76pp), lo Sharpe da 1.14 a 1.25
e il Calmar da 1.03 a 1.14. Implementato in `apex_v2_engine.select_low_beta_basket` con costante
`V2_EQUITY_TREND_MA_WEEKS = 40` e fallback difensivo di saturazione.

**Numero di posizioni:** 15, equal-weight all'interno dello slot azionario — valore
confermato ottimo anche per il criterio low-beta (griglia {10,12,15,18,20,25}, PBO-CSCV
18,6%, nessun segnale di overfitting — vedi §8.29).

**Frequenza di rotazione della composizione:** trimestrale (fine marzo, giugno,
settembre, dicembre). Nei mesi intermedi il paniere resta invariato nella
composizione — solo la taglia complessiva dello slot si aggiorna mensilmente (§3).

**Buffer di isteresi sulla permanenza (rank < `buffer_rank`, aggiunto dopo il finding
di turnover del backtest storico — vedi §8.3):** un titolo già in basket resta se la
sua posizione in classifica (di beta, dal passaggio §8.29) resta entro il rank
`V2_EQUITY_BUFFER_RANK = 20` (valore corretto dopo il bug di calendario del backtest
descritto in §8.3, non più 100), anche se è scesa fuori dal top-15 esatto. I nuovi
ingressi restano sempre selezionati solo tra i migliori in assoluto — il buffer
allenta solo l'uscita, mai l'entrata. Implementato in `_select_basket_by_metric`
(helper condiviso tra `select_low_beta_basket` e `select_low_vol_basket`, la logica di
permanenza/settore è indipendente dalla metrica di ranking).

**Nessuno stop-loss per singola posizione — ora testato, non solo assunto.**
L'uscita da una posizione avviene solo (a) quando esce dal paniere alla rotazione
trimestrale, o (b) quando l'intera classe Equity si disattiva (§2). Aggiungere un
trailing stop settimanale per posizione (HH(12w) - k×ATR(12w), k testato tra 2.0 e
3.5 sul segnale campione SPY/IEF/GLD/BTC-USD) è stato verificato esplicitamente e
**peggiora sia l'edge sia l'alpha CAPM** su ogni valore di k testato:

| | CAGR | Sharpe | Sortino | Calmar | Alpha CAPM |
|---|---|---|---|---|---|
| Nessuno stop (disegno validato) | 14.9% | **1.39** | **2.29** | **0.94** | **10.6%** (p=0.0002) |
| Stop 2.5x ATR (il migliore dei 4 testati) | 12.8% | 1.30 | 2.14 | 0.92 | 9.4% (p=0.0005) |

Il vol-targeting mensile (§3) già assorbe il controllo del rischio a livello di
portafoglio; uno stop settimanale per posizione taglia fuori posizioni durante
normali ritracciamenti che il ribilanciamento di fine mese avrebbe comunque gestito
— genera whipsaw, non protezione aggiuntiva. La non-presenza di uno stop per
posizione è quindi una scelta misurata, non solo un'omissione.

---

## 5. Gamba crypto, obbligazionaria, oro

- **BTC-USD + rotazione altcoin**: peso = peso finale della classe Crypto (§3),
  gestito internamente dal motore Crypto Frontier Venture (regime dual BTC Core /
  Altseason Satellite, fino a 7 slot altcoin) — vedi `CRYPTO_VENTURE_SPEC.md` e
  §8.32. Aggiornamento rispetto alla frase originale di questa sezione ("nessuna
  rotazione verso altcoin"), scritta quando la rotazione per momentum della v1 era
  stata testata e respinta: il disegno attuale non è quello, vedi §8.32.
- **IEF**: nessuna selezione, peso = peso finale della classe Bonds (§3).
- **GLD**: nessuna selezione, peso = peso finale della classe Gold (§3).

---

## 6. Calendario operativo

| Quando | Cosa |
|---|---|
| Ultima barra settimanale di ogni mese | Calcolo segnali (§2), vol-target (§3); se fine trimestre, ricalcolo basket azionario (§4) |
| Settimana successiva (T+1) | Esecuzione degli ordini per portare il portafoglio ai pesi target |
| Ogni esecuzione del motore (giornaliera, per monitoraggio) | Nessuna azione salvo alla data di decisione/esecuzione — questo motore non richiede interventi infrasettimanali |

Compatibile con l'esplicito requisito di intervento "solo settimanale o mensile,
niente daily".

---

## 7. Modello fiscale (Italia) — due scenari, da validare con un commercialista

| Categoria | Strumenti | Trattamento assunto |
|---|---|---|
| Redditi diversi (compensabili, riporto 4 anni) | I 15 titoli individuali, BTC-USD | Plus e minus si compensano nello stesso "calderone" |
| Redditi di capitale (non compensabili) | IEF, GLD (ETF UCITS) | Il guadagno è tassato; la perdita non compensa nulla, si perde |

Costo basis: **prezzo medio ponderato (PMC)** per strumento, prassi italiana standard
per titoli fungibili dello stesso ISIN — non FIFO.

**Turnover atteso:** ~109 eventi tassabili l'anno (dominato dai ribilanciamenti
mensili di taglia sui 15 titoli, non dalla rotazione trimestrale della composizione
— un ETF costerebbe ~23 eventi/anno per lo stesso segnale, un solo ordine invece di
fino a 15 per ogni ricalibrazione).

---

## 8. Cosa NON è stato ancora validato (limiti dichiarati)

- Nessun test di falsificazione tipo "ingresso casuale" applicato a questo segnale di
  timing specifico (fatto invece sul motore di selezione titoli v1).
- Un solo proxy di segnale per classe (SPY, IEF, GLD, BTC-USD) — testato un segnale
  multi-proxy in alternativa (§8.2, test 4): **peggiora** i risultati, quindi il
  proxy singolo resta la scelta migliore trovata finora, non solo la più semplice.
- Il vantaggio fiscale della gamba azionaria non è stato verificato da un
  commercialista.
- Costi di transazione stimati (8bps ETF, 10bps titoli/crypto) — stress-testati fino
  a 5x (§8.2, test 3): l'edge regge, ma restano stime, non i costi reali del broker
  in uso.
- Nessuna interazione modellata con Convex o con eventuali flussi PAC.
- **La maggior parte dell'alpha misurato (10.64%/anno) viene dal campione breve
  2014-2026 con BTC incluso, durante un periodo di bull secolare per BTC stesso — vedi
  §8.2 test 2: su un campione più lungo e duro (2004-2026, senza crypto, GFC inclusa)
  l'alpha strutturale è più realisticamente ~2.9%/anno.** Non è un limite nel senso di
  "non testato", ma un ridimensionamento dell'aspettativa di rendimento da tenere
  esplicito.

### 8.1 Registro dei test aggiuntivi respinti (dopo il deploy)

In conformità allo stesso principio anti-overfitting di `BRIEF_AGENTE.md` (§3.7:
"si riportano tutti i test eseguiti, inclusi quelli negativi"), oltre ai sei
tentativi di miglioramento già respinti prima del deploy (titoli individuali con
rotazione mensile, diversificazione a 9 mercati, rotazione altcoin, pesatura per
forza del trend, doppia conferma trend+momentum, stop-loss per posizione — vedi
Apex Allocation §7/§7-bis e la sezione stop sopra), sono stati testati altri due
candidati dopo il deploy, entrambi respinti:

- **Banda di non-negoziazione** (non ribilanciare se il peso target cambia di poco):
  riduce il turnover (23→11-18 eventi/anno a seconda dell'ampiezza) ma peggiora
  Sharpe e Calmar a ogni ampiezza testata (1-5 punti percentuali) — perché impedisce
  al vol-targeting di essere preciso, che è il meccanismo che rende il disegno
  valido. Scartata.
- **Kill-switch di portafoglio su drawdown** (riduce l'esposizione se il DD supera
  una soglia): alle soglie 20-25% non scatta mai in 12 anni (il vol-targeting tiene
  già il MaxDD sotto soglia); alla soglia 15% scatta ma non migliora nulla — segnale
  reattivo, arriva quando il danno è già fatto. Scartata.
- **Trend-following simmetrico via ETF inversi** (SH/TBF/DGZ al posto della cash
  quando Equity/Bond/Gold sono "inattivi", stesso vol-target; crypto esclusa per
  storico dati insufficiente su BITI): migliora Calmar (0.94→1.06) e MaxDD
  (15.9%→11.7%) e risolve il punto debole del 2022 (-7.9%→+0.5%), ma **CAGR netto
  di tasse peggiora di 2.4-2.8 punti percentuali l'anno** (Scenario A: 12.61%→10.16%;
  Scenario B: 12.42%→9.62%, quest'ultimo dopo aver corretto la classificazione
  fiscale di SH/TBF/DGZ come "redditi di capitale" non compensabili, stesso
  involucro ETF di SPY/IEF/GLD) — su $100k in 12 anni, ~$94.300 di ricchezza netta
  finale in meno (Scenario A). Il gap di alpha CAPM isolato è invece piccolo
  (10.64%→9.57%, -1.07pp, entrambi p<0.05) — l'alpha da solo sottostima il vero
  costo, che si vede sul CAGR netto per via del turnover più alto (23.4→30.1
  eventi/anno). Scartata: il trade-off (drawdown più contenuto) non compensa il
  costo fiscale/di rendimento composto rispetto agli obiettivi dichiarati
  (alpha + efficienza fiscale).

- **Segnale multi-proxy per classe** (media di più ticker invece di un singolo
  proxy: SPY+QQQ+IWM per Equity, IEF+TLT per Bond, BTC+ETH per Crypto): peggiora
  Sharpe (1.39→1.29), Calmar (0.94→0.77) e MaxDD (15.9%→17.9%) — diluire il segnale
  con proxy meno puri aggiunge rumore/ritardo invece di ridurlo. Scartato.
- **Pesatura inverse-vol nel basket azionario** (invece di equal-weight, sul
  basket isolato — vedi §8.3 per la nota metodologica sull'isolamento): CAGR
  10.14%→9.01%, Sharpe 0.75→0.65, Calmar 0.38→0.35 — peggiora su ogni metrica,
  probabilmente perché sovrappesa proprio i nomi con volatilità misurata più
  bassa, i più esposti al rumore di stima. Scartata.
- **Espansione dell'universo crypto oltre BTC-USD** (due varianti, script
  `trend_ts_short_and_crypto_variants.py`): (a) mix statico 70/30 BTC/ETH senza
  rotazione, (b) basket a bassa volatilità (top-2 di 5: BTC/ETH/SOL/ADA/XRP,
  rotazione trimestrale, stessa logica del basket azionario). Entrambe
  peggiorano ogni metrica rispetto a BTC-only: Sharpe 1.39→1.36/1.26, Calmar
  0.94→0.85/0.90, alpha CAPM 10.64%→9.35%/10.02% (entrambi comunque
  significativi), eventi tassabili/anno 23.4→27.9/26.3. Nessun compenso nei
  regimi difficili (Bear 2022: -7.9% baseline vs -8.4%/-8.7% con più crypto).
  BTC-only domina su tutta la linea. Scartate entrambe.
- **Risk parity tra classi** (peso base inversamente proporzionale alla
  volatilità di ciascuna classe — Equity/Bonds/Gold/Crypto — invece di peso
  uguale tra le classi attive, prima dell'overlay di vol-target di portafoglio;
  script `class_risk_parity_test.py`): motivata dall'osservazione che BTC
  (18% su una sola posizione) e i singoli titoli del basket (1,2% ciascuno)
  hanno taglie molto diverse. Risultato negativo su ogni fronte: CAGR
  14,92%→9,15%, Sharpe 1,39→1,02, Calmar 0,94→0,40, **MaxDD peggiora**
  (15,9%→22,8%, il contrario di quanto la risk parity dovrebbe fare), alpha
  10,64%→4,90% (resta significativo ma molto più debole). Causa: la risk
  parity ha spostato il peso medio di IEF dal 12,3% al 36,4% proprio perché le
  obbligazioni avevano bassa volatilità storica — subito prima del 2022, dove
  il rialzo dei tassi le ha colpite duramente (Bear 2022: -17,9% vs il -7,9%
  del disegno deployato). Fallimento classico della risk parity ingenua: pesa
  per la calma recente, non per il rischio futuro. Scartata — l'asimmetria di
  taglia tra posizioni (classi a peso uguale, poi diversificazione solo dentro
  lo slot Equity) è per costruzione, non un problema da correggere.

- **Scalare il numero di posizioni invece della loro taglia nello slot
  azionario** (su domanda esplicita dell'utente: oggi il vol-targeting
  scala proporzionalmente la taglia di tutte e 15 le posizioni del basket
  quando lo slot Equities scende sotto il 25% base — script
  `equity_position_count_scaling_test.py`): variante testata, tenere meno
  posizioni (le `n_held` a volatilità più bassa nel basket corrente, `n_held
  = round(15 × peso_slot / 0.25)`) ciascuna quasi a taglia piena (~1/15 del
  25% base) invece di tutte e 15 a taglia ridotta proporzionalmente. CAGR
  15,01%→14,75%, netA 12,67%→12,43%, netB 12,49%→12,25%, Sharpe 1,41→1,38,
  Calmar 1,13→0,97, MaxDD 13,3%→15,3%, alpha CAPM 11,31%→11,06% (entrambi
  p=0,0001). Unico vantaggio: -19% di eventi tassabili/anno (108,0→87,0),
  non sufficiente a compensare il peggioramento di rischio. Scartata: stesso
  meccanismo di rottura già visto con la "banda di non-negoziazione" sopra —
  concentrare in meno posizioni più grandi aumenta il rischio idiosincratico
  per singolo titolo proprio quando il vol-targeting ha già segnalato
  conviction ridotta (volatilità di classe più alta), l'opposto dello scopo
  del vol-targeting stesso.

- **Ampiezza del basket scalata al contrario, con la volatilità realizzata
  invece che con lo slot** (su domanda esplicita dell'utente: l'opposto del
  test precedente — più posizioni quando la volatilità è alta, meno quando è
  bassa, mantenendo l'esposizione totale in $ allo slot Equities identica a
  oggi — script `equity_breadth_vol_scaling_test.py`): `n_names` mappato
  (via interpolazione) sui percentili storici della volatilità realizzata a
  12 settimane di SPY (p10→pavimento, p50→15 = valore deployato,
  p90→soffitto), verificato su 3 calibrazioni pavimento/soffitto diverse
  (10-20, 8-25, 12-18) per escludere un punto isolato fortunato. Risultato
  **neutro-leggermente peggiore su tutte e 3 le calibrazioni**: CAGR/alpha/
  Sharpe indistinguibili dal rumore statistico rispetto al disegno
  deployato, ma Calmar e MaxDD costantemente un poco peggiori (stessa
  direzione in tutte e 3 le calibrazioni, non un caso isolato) e il
  risparmio di eventi tassabili è marginale (2-3%, non il ~19% visto nella
  variante precedente). Scartata: la volatilità di SPY (segnale di classe) è
  un proxy debole e in ritardo per il rischio di concentrazione che conta
  davvero dentro il basket — variare l'ampiezza in base ad essa aggiunge
  complessità senza un beneficio reale in-sample.

**Nota metodologica:** dopo 16 tentativi di miglioramento testati sullo stesso
campione di 12 anni, tutti respinti o neutri, ulteriori tentativi vanno pesati
contro il rischio di data-snooping crescente (lo stesso principio che ha già
smascherato il motore di selezione titoli v1). Il disegno deployato resta quello
raccomandato finché non emerge un'ipotesi con una giustificazione a priori più
forte di "vediamo se funziona".

### 8.2 Test di robustezza (non cercano nuovo alpha, verificano quello già trovato)

A differenza di §8.1 (nuove logiche, testate e respinte), questi quattro test non
modificano il disegno: verificano se i parametri già scelti sono un plateau solido
o un picco isolato, e se l'alpha misurato regge su un campione più severo.

1. **Griglia MA (30-50 settimane) × isteresi (1-5%), 20 combinazioni, tutte con
   vol-target 13%:** Sharpe varia da 1.24 a 1.47, il punto deployato (40w/2%,
   Sharpe 1.39) è nella parte alta del range senza esserne il massimo (1.47 a
   35w/5%) e nessuna combinazione crolla. Non è un picco da overfitting: è un
   plateau.
2. **Stress-test dei costi di transazione** (8→16→24→40bps, cioè fino a 5x
   l'assunzione attuale): Sharpe scende solo da 1.39 a 1.30, CAGR da 14.92% a
   13.86%. L'edge non è fragile ai costi.
3. **Segnale multi-proxy per classe:** vedi §8.1 — testato e respinto, il proxy
   singolo resta superiore.
4. **Campione lungo senza crypto (2004-2026, 22 anni, GFC inclusa) vs campione
   deployato (2014-2026, 12 anni, con BTC):** l'alpha CAPM scende da 10.64%/anno
   (t=3.75, p=0.0002) a **2.93%/anno** (t=2.52, p=0.012) — resta statisticamente
   significativo, quindi la logica di fondo (trend + isteresi + vol-target su
   azioni/obbligazioni/oro) è reale e non un artefatto del campione breve. Ma la
   maggior parte del rendimento spettacolare misurato sul campione deployato
   (CAGR 14.92%, Sharpe 1.39) viene dall'aver incluso BTC durante un periodo in
   cui BTC stesso era in un bull secolare, non dalla bontà del meccanismo di
   timing in sé. Il vero motore strutturale, isolato da quell'effetto, vale più
   realisticamente ~3 punti di alpha/anno. **Non cambia la decisione di tenere
   BTC nell'universo** (è legittimo, e il segnale lo gestisce con la stessa
   logica delle altre classi), ma ridimensiona l'aspettativa di rendimento da
   comunicare: il 10%+ di alpha annuo storico non va trattato come "normale".

### 8.3 Costruzione del basket azionario: turnover storico e correzione applicata

Backtest storico reale (non un solo punto nel tempo) della selezione per bassa
volatilità sull'universo S&P 500 point-in-time, 2014-2026, 49 trimestri, verificato
sui ~600 titoli con dati sufficienti in cache.

**Bug trovato e corretto durante questa stessa sessione di test — dichiarato per
trasparenza:** la prima versione di questo paragrafo riportava un turnover del
~93% (1,4/15 titoli sopravvissuti a trimestre) e raccomandava `buffer_rank = 100`,
già implementato in produzione. Costruendo il test di validazione end-to-end
(sotto) è emerso un bug nel calendario dei prezzi: `pd.DataFrame` su 600+ titoli
con calendari di trading leggermente disallineati (fonte dati gratuita) produce
l'*unione* di tutte le date viste, non un calendario settimanale pulito —
verificato che 26 righe indietro nell'indice corrispondevano a soli 59 giorni
reali invece dei ~182 attesi per 26 settimane. La finestra di volatilità usata per
selezionare il basket era quindi ~3 volte più corta del dichiarato. Corretto
riallineando ogni titolo sul calendario canonico di SPY (reindex + ffill) in
`basket_construction_tests.build_universe_frame`. Tutti i numeri sotto sono
ricalcolati con il fix.

**Scoperta confermata (ridimensionata dal fix, ma reale) — turnover del basket più
alto dell'assunto:** in media 5,8 titoli su 15 sopravvivono da un trimestre al
successivo (~61% di rinnovo, non ~93% come nella prima misura errata).
Verificato non essere un artefatto di dati scadenti (le composizioni storiche
sono titoli liquidi e noti — MCD, PG, IBM, DUK, AON, ecc.) ma un effetto
strutturale: centinaia di titoli hanno volatilità realizzata simile vicino alla
soglia dei 15, e il rumore di stima settimana-per-settimana rimescola la
classifica esatta. **Nessun backtest precedente in questo documento — inclusa la
decisione originale di deploy — aveva mai simulato questo turnover**: tutti usano
SPY come proxy della gamba azionaria a livello di segnale macro.

**Correzione applicata — buffer di isteresi sulla rank (stessa idea dell'isteresi
già validata sul segnale macro, e della buffer rule usata dagli indici MSCI
Minimum Volatility per lo stesso problema), numeri corretti:**

| Buffer di permanenza | CAGR | Sharpe | Calmar | MaxDD | Turnover/trimestre |
|---|---|---|---|---|---|
| Nessuno | 9.30% | 0.75 | 0.40 | 23.5% | 121.0% |
| top-16 | 9.44% | 0.76 | 0.40 | 23.5% | 117.1% |
| top-18 | 9.47% | 0.78 | 0.44 | 21.6% | 112.6% |
| **top-20 (adottato)** | **9.52%** | **0.79** | **0.44** | **21.6%** | 107.4% |
| top-22 → top-150 | 7.81% – 9.01% | 0.65 – 0.77 | 0.33 – 0.43 | 20.3% – 23.7% | 96.5% → 19.0% |
| Illimitato (mai esce se non per rimozione da S&P 500) | 13.15% | 0.97 | 0.62 | 21.1% | 2.1% |

*(Nota: questi Sharpe/Calmar sono del basket azionario isolato, sempre investito
al 100%, senza l'overlay di timing/vol-target di portafoglio — non sono
confrontabili con lo Sharpe della strategia intera. Vedi il test end-to-end sotto
per il confronto valido.)*

**Adottato: buffer_rank = 20**, non 100. La zona 22-150 è **rumorosa e non
monotona** (Sharpe oscilla tra 0.65 e 0.77 senza un pattern chiaro) — prendere
alla lettera il singolo punto migliore in quella zona sarebbe stato lo stesso
errore di data-snooping che questo documento cerca di evitare altrove. La zona
16-20 invece è consistentemente migliore del nessun-buffer su ogni metrica, con
un allentamento piccolo e facilmente giustificabile (poco oltre il top-15
esatto). Scelto il punto migliore di quella zona stretta e coerente, non il
singolo massimo assoluto del grid intero.

**Scartato: buffer illimitato**, pur avendo ancora i numeri migliori in tabella
dopo la correzione. Senza soglia di uscita per volatilità, il basket smette di
fare sorveglianza continua e degenera in "compra i titoli selezionati nel 2014 e
non toccarli più" — il risultato rischia di riflettere che quella selezione
iniziale si è rivelata buona col senno di poi, non un edge sistematico di
rotazione per bassa volatilità.

**Validazione end-to-end (il test più importante di questa sessione):** tutti i
backtest precedenti in questo documento — inclusa la decisione di deploy —
usavano SPY come proxy della gamba azionaria nel segnale di timing. Con il fix
del calendario, è stato simulato per la prima volta il sistema VERO (segnale
macro + basket azionario reale con rotazione trimestrale e buffer-20), script
`full_strategy_backtest.py`:

| | CAGR | netA | Sharpe | Calmar | MaxDD | Alpha CAPM |
|---|---|---|---|---|---|---|
| **Sistema reale (basket top-15, buffer-20)** | 15.01% | 12.63% | 1.41 | **1.13** | **13.3%** | **11.31%** (t=3.96, p=0.0001) |
| Proxy SPY (usato in tutti i test precedenti) | 14.92% | 12.61% | 1.39 | 0.94 | 15.9% | 10.64% (t=3.75, p=0.0002) |

Il sistema reale **eguaglia o supera** l'approssimazione SPY su ogni metrica —
Calmar e MaxDD sono nettamente migliori, l'alpha è leggermente più alto e più
significativo. Il turnover reale del basket (che aveva sollevato il dubbio)
**non fa un buco nel rendimento netto**: la decisione di deploy, presa sul proxy
SPY, resta valida. Confrontati anche basket top-10 (CAGR 14.64%, Calmar 1.06) e
top-20 (CAGR 14.87%, Calmar 1.11): il top-15 deployato resta il migliore o
sostanzialmente alla pari — nessuna ragione per cambiare dimensione del basket.

### 8.4 To-do — decisioni aperte e miglioramenti non ancora testati

**Risolti in questo giro di test (vedi dettagli sopra):**
- ~~Dimensione del basket in combinazione con l'overlay completo~~ — fatto
  (§8.3, test end-to-end): top-15 resta il migliore o alla pari con top-10/20,
  nessuna ragione per cambiare.
- ~~Walk-forward vero~~ — fatto (script `walk_forward_test.py`): parametri scelti
  massimizzando lo Sharpe SOLO sulla prima metà campione (2014-2020) vs la
  scelta a-priori (40w/2%), confrontati fuori campione sulla seconda metà
  (2020-2026). Risultato: **sostanzialmente pari** (Sharpe 1.35 vs 1.35, CAGR
  14.66% vs 14.08%) — l'ottimizzazione cieca non batte in modo significativo la
  scelta teorica, nessun segno del classico decadimento da overfitting.
  Conferma che i parametri deployati non lasciano edge sul tavolo.
- ~~Costi di transazione reali del broker~~ — verificato con dati reali del
  conto IBKR collegato (205 trade azionari, gennaio-agosto 2026): commissione
  media ponderata per valore **~1,18 bps**, molto sotto l'8-10bps assunto in
  ogni backtest di questo documento. Le stime usate finora sono quindi
  **conservative** (sovrastimano il costo reale), non ottimistiche. Non
  verificato: costi su crypto/obbligazioni (nessun trade di quel tipo nel
  campione), e lo spread bid-ask/slippage non è visibile nel dato di
  commissione puro — la cifra reale copre solo la commissione del broker, non
  il costo di esecuzione totale.

**Risolto (vedi §8.7):**
- ~~Concentrazione settoriale nel basket~~ — confermata reale con dati Yahoo su
  tutto l'universo point-in-time (fino all'80% in un solo settore in alcuni
  trimestri), e collegata direttamente alla perdita di significatività
  dell'alpha nella finestra Feb 2024-oggi (§8.6/8.7). Vincolo max 2/settore
  adottato e implementato in produzione.

**Decise (non adottate, con motivazione):**
- **Decisione di ribilanciamento trimestrale invece di mensile** (§8.2 extra,
  script `quarterly_decision_test.py`): taglia gli eventi tassabili del segnale
  macro del 65% (23.4→8.2/anno) e migliora leggermente il CAGR netto (12.61%→
  13.36% Scenario A), ma MaxDD peggiora (15.9%→20.8%) e Calmar peggiora
  (0.94→0.75) per reazione più lenta nei mercati "in stillicidio" tipo 2022
  (-7.9%→-13.0%). **Non adottata**: il meccanismo che rompe è lo stesso già
  respinto con la "banda di non-negoziazione" (§8.1) — ridurre la frequenza
  della decisione impedisce al vol-targeting di essere preciso, che è il motivo
  per cui il disegno funziona. La cadenza mensile già rispetta ampiamente il
  vincolo "mai infragiornaliero/daily"; il guadagno fiscale marginale (+0.7pp
  di CAGR netto) non giustifica accettare un controllo del rischio
  sistematicamente peggiore.
- **Sleeve Commodity aggiuntiva (DBC)** (script `reit_commodity_sleeve_test.py`):
  sul campione deployato (12 anni) migliora tutto (Sharpe 1.39→1.46, Calmar
  0.94→1.35, MaxDD 15.9%→10.9%, alpha invariato) e risolve il 2022. Ma sul
  campione lungo 2006-2026 (GFC inclusa) è sostanzialmente neutro o peggiore
  (Sharpe 0.97→0.92, alpha 2.93%→2.68%, GFC MaxDD 8.0%→12.1%) perché le
  commodity sono crollate insieme alle azioni nel 2008 — protegge da uno shock
  da rialzo tassi (2022-style) ma non da uno shock di domanda (2008-style), anzi
  peggiora quest'ultimo. **Non adottata**: stesso principio che ha già
  respinto il "buffer illimitato" (§8.3) e la diversificazione a 9 mercati
  (§8.1) — un miglioramento che appare forte solo sul campione breve e
  regredisce (o peggiora) sul campione lungo e severo non è un edge robusto,
  è un artefatto del periodo testato. Aggiungerebbe anche complessità e
  turnover (ev/yr 23.4→26.9) senza un beneficio che regga fuori campione.

### 8.5 Bug di produzione trovato e corretto — il NAV non era composto

Il giorno stesso della prima esecuzione live dopo il deploy (27→28 agosto 2026,
migrazione v1→v2 forzata via `workflow_dispatch`), il grafico equity della
dashboard ha mostrato un crollo del NAV da $243.770 a $160.436 (-34%) in un solo
giorno — nessun evento di mercato reale lo giustificava.

**Causa:** `update_equity_curve` ricalcolava ogni notte il NAV da zero come
"capitale iniziale ($100k) + somma di tutto il P&L storico, con ogni trade
dimensionato come `$100k × peso`" — questa base di capitale FISSA ignora
completamente la crescita composta: dopo che il NAV reale è cresciuto ben oltre
i $100k iniziali, ogni posizione avrebbe dovuto essere dimensionata come
`NAV_corrente × peso`, non `$100k × peso`. Il giorno della migrazione, che ha
chiuso ~24 posizioni v1 in blocco (facendole passare da "P&L aperto" a "P&L
storico" nella stessa formula), ha reso visibile di colpo questo
sottodimensionamento cronico, causando il crollo.

**Correzione:** nuova funzione `mark_to_market_and_compound_nav` — il NAV è ora
un valore persistito (`portfolio.json["nav_usd"]`) che si compone giorno per
giorno (`nav_oggi = nav_ieri × (1 + rendimento pesato del giorno)`), esattamente
come in tutti gli script di backtest di questo progetto. `update_equity_curve`
si limita ora a registrarlo, senza più ricalcolarlo da zero. Aggiunta anche, per
coerenza con i backtest (mai modellata prima nel tracking live), una deduzione
del costo di transazione dal NAV ad ogni ribilanciamento (8bps ETF, 10bps
titoli/crypto — stessa convenzione di `APEX_V2_SPEC.md` §8.2 test 2). Test in
`test_backend.py` (4/4 passano).

**Correzione del dato live:** usando lo snapshot del portafoglio v1 salvato
poco prima della migrazione (prezzi "di ieri" per ciascuna posizione), è stato
ricostruito il vero rendimento pesato del giorno (+2,20%) e applicato al NAV
di chiusura del giorno prima ($243.770,52) invece di lasciare il valore
corrotto o inventarne uno arbitrario: **NAV corretto = $249.125,46**, in
continuità piena con la curva storica precedente. Nessun altro punto della
curva storica risultava affetto (il bug si manifesta solo quando la base di
capitale fissa diverge abbastanza dal NAV reale, cosa emersa con evidenza solo
nel giorno di migrazione).

### 8.6 Sostituzione del track record — da simulazione v1 a simulazione v2

Su richiesta esplicita dell'utente, l'intero "backtest out-of-sample" mostrato in
dashboard (storico operazioni chiuse + curva equity, finestra Feb 2024 - oggi,
etichettato in app.py come "SIMULAZIONE QUANTITATIVA & TRACK RECORD") è stato
rigenerato usando il motore v2 al posto del v1 — non più solo una migrazione
delle posizioni, ma un'unica simulazione continua e coerente dall'inizio della
finestra a oggi.

**Metodo:** replay mese per mese (script `generate_v2_track_record.py`) della
stessa identica logica di `backend.py.update_portfolio` — stesso segnale macro
(isteresi + vol-target), stessa selezione basket (top-15, buffer-rank 20, **poi
aggiornato con il vincolo max 2/settore — vedi §8.7**), stessi costi (8bps ETF,
10bps titoli/crypto) — usando dati di mercato reali sull'intera finestra Feb
2024-oggi. Risultato finale (dopo §8.7): 363 eventi di chiusura (tutti con
motivazioni v2 reali, nessuna traccia del motore v1), NAV finale $122.761,10
(da $100.000 iniziali), 14 posizioni aperte finali (12 titoli del basket + IEF
+ BTC, diversificati su 8 settori diversi) diventate il portafoglio "live"
attuale — l'ultima decisione della simulazione stessa, non più una migrazione
ad-hoc.

**Cosa NON cambia:** la struttura del file (`open_positions`, `trade_history`,
`nav_usd`, `equity.json`) resta identica; il forward-tracking notturno
(`backend.py`) continua a comporre il NAV da questo punto in poi esattamente
come già descritto in §8.5.

**Limite dichiarato:** questa simulazione, come ogni backtest in questo
documento, resta soggetta agli stessi limiti di §8 (nessuna verifica dei costi
reali del broker su questa specifica finestra breve, nessun test di
falsificazione dedicato) — è una ri-esecuzione a regole fisse su dati storici,
non un track record di trading realmente eseguito con il motore v2 (quello
comincia da oggi in avanti).

### 8.7 Vincolo di concentrazione settoriale — adottato (max 2 titoli/settore)

Innescato da un caso reale: la prima versione del track record v2 (§8.6) ha
mostrato un rendimento di +23,9% sulla finestra Feb 2024-oggi contro +52,8% di
SPY nello stesso periodo, con **alpha CAPM non significativo** (1,70%/anno,
t=0,34, p=0,73 — indistinguibile da zero, contro il 10,64%/p=0,0002 del
campione pieno di 12 anni). Causa identificata: il basket finale era
concentrato al 77% in soli due settori (Utilities 46%, Real Estate 31%) —
esattamente i settori che soffrono di più in un bull market guidato da
tech/AI con tassi elevati, il regime di questi due anni e mezzo.

**Test del vincolo (script `sector_cap_test.py` isolato, poi
`sector_cap_full_test.py` con overlay macro completo, dati settore reali via
Yahoo Finance su tutto l'universo point-in-time):**

| | Isolato (solo basket, 12 anni) | Con overlay macro completo (12 anni) |
|---|---|---|
| Nessun vincolo | CAGR 9,52% Sharpe 0,79 Calmar 0,44, concentrazione peggiore 80% | CAGR 15,01% Sharpe 1,41 Calmar 1,13 alpha 11,31% (p=0,0001) |
| Max 2/settore | CAGR 10,95% Sharpe 0,84 Calmar 0,53, concentrazione peggiore 13,3% | CAGR 14,65% Sharpe 1,39 Calmar 1,03 alpha 10,92% (p=0,0001) |

**Risultato non pulito, deciso comunque:** isolato sul solo basket il vincolo è
un miglioramento netto; con l'overlay macro completo (il sistema vero) è un
piccolo costo medio sui 12 anni (Sharpe -0,02, Calmar -0,10) — la
concentrazione naturale in settori difensivi tende a complementare bene il
vol-targeting nella media storica, inclusi periodi come il 2022 dove quei
settori hanno retto meglio. **Adottato comunque** (`V2_MAX_PER_SECTOR = 2` in
`apex_v2_engine.py`) su richiesta esplicita dell'utente ("voglio alpha rispetto
al benchmark"): il costo medio storico è piccolo e l'alpha sui 12 anni resta
fortemente significativo con o senza vincolo, mentre la concentrazione
protegge proprio contro il tipo di rischio che ha appena eroso la
significatività dell'alpha nella finestra recente — un rischio asimmetrico che
una media di 12 anni non rappresenta bene.

**Implementazione:** `select_low_vol_basket` (in `apex_v2_engine.py`) accetta
ora `sector_of`/`max_per_sector`; il vincolo allenta solo la *composizione*
(quali titoli, a parità di rank, entrano), mai l'ammissione di un titolo
scarso — un titolo senza settore noto non viene mai bloccato (fail-open). I
settori sono recuperati da `backend.py.fetch_sector_map` (endpoint Yahoo
quoteSummary/assetProfile, stesso stile HTTP diretto di `fetch_yahoo_history`,
nessuna nuova dipendenza) solo alla rotazione trimestrale del basket. 4 nuovi
test in `test_apex_v2_engine.py` (14/14 test totali passano). Il track record
Feb 2024-oggi (§8.6) è stato rigenerato con il vincolo attivo per coerenza
piena.

### 8.8 Bug di produzione trovato e corretto — ribilanciamento senza trim parziale

Innescato da una domanda diretta dell'utente sul perché le posizioni in
portafoglio mostrassero sempre "0 giorni" di detenzione, nonostante il track
record fosse presentato come continuo dal 2024. La causa era un bug reale, non
solo un problema di visualizzazione.

**Causa:** `update_portfolio` chiudeva e riapriva l'INTERA posizione ad ogni
cambio di peso target — anche un titolo detenuto ininterrottamente per mesi,
al primo ritocco del vol-targeting mensile (che cambia quasi ogni mese),
veniva formalmente "venduto" per intero e "ricomprato" per intero alla nuova
taglia. Due conseguenze reali, non solo estetiche:
- **Costi di transazione sovrastimati**: il costo veniva applicato sull'intera
  posizione chiusa PIÙ sull'intera posizione riaperta, invece che solo sulla
  differenza (delta) effettivamente negoziata — per un ritocco minimo del peso
  (es. 1,67%→1,22%) il costo veniva calcolato su ~2,89% di NAV invece che sullo
  0,45% realmente scambiato.
- **Tassazione anticipata rispetto al necessario**: chiudere per intero
  realizza la plusvalenza sull'intera posizione ogni mese, invece di
  realizzarla solo sulla quota effettivamente venduta in un trim parziale,
  lasciando il resto con costo e data di acquisto originali (rinvio della
  tassazione, il cuore dell'efficienza fiscale che questo intero documento
  persegue). **Era esattamente l'opposto dell'obiettivo dichiarato del
  progetto.**

Importante per la fiducia nei test precedenti: gli script di validazione
(`full_strategy_backtest.py` e derivati, usati per tutte le decisioni di
questa sessione — buffer, vincolo settoriale, dimensione basket) calcolavano
il costo correttamente **solo sul delta**, quindi le metriche di CAGR/Sharpe/
alpha già riportate in questo documento restano valide. Il bug era isolato al
codice di produzione (`backend.py.update_portfolio`) e allo script che
replica la stessa logica per il track record (`generate_v2_track_record.py`)
— cioè proprio nel codice che determina cosa succede ai tuoi soldi, non nei
test che hanno guidato le decisioni.

**Correzione:** il ribilanciamento ora negozia solo il delta tra peso attuale
e peso target:
- **Incremento di peso**: compra solo la quota aggiuntiva; il costo medio
  della posizione si aggiorna con la media ponderata classica (PMC) tra le
  azioni già detenute e quelle nuove — nessun evento tassabile (non è una
  vendita). `entry_date` resta quella originale.
- **Riduzione di peso**: vende solo la quota in eccesso; la plusvalenza si
  realizza SOLO su quella quota (`weight` nello storico = la parte venduta,
  non l'intera posizione); il resto mantiene costo e data d'ingresso
  originali — la tassazione sulla parte non venduta viene rinviata, non
  anticipata.
- **Uscita totale** (il titolo esce dal basket o la classe si disattiva):
  invariato, chiusura piena corretta perché è una vera liquidazione totale.

Verificato con un esempio a mano nei test (`test_backend.py`, 4 nuovi test,
18/18 totali passano): 500 azioni a costo $100 + acquisto di altre 250 a $120
→ costo medio corretto $106,67 (matematicamente identico al calcolo per
azioni reali).

**Effetto sul track record** (rigenerato una terza volta per coerenza):
eventi tassabili scesi da 363 a 229 nella finestra Feb 2024-oggi; NAV lordo
finale $122.761 → **$125.308**; le date di ingresso ora riflettono la
detenzione reale (es. IEF detenuto ininterrottamente dal 2024-08-05, non più
resettato ogni mese). L'alpha CAPM sulla stessa finestra breve resta non
significativo (2,07% vs 1,27% prima, p=0,67) — la correzione ha migliorato
l'efficienza fiscale e la precisione dei costi, non il problema strutturale
di beta basso in un bull market discusso in §8.7.

### 8.9 Giro di ottimizzazione "santo graal" — 6 test, 2 adottati

Su richiesta esplicita dell'utente ("ottimizza per alpha, NAV, CAGR, expectancy
a un rischio inferiore al benchmark, al netto della tassazione italiana"), un
brainstorm strutturato per categoria (n° posizioni, size, logiche, stop,
rotazioni, tempi, indicatori) seguito da 6 test validati con l'overlay macro
completo. Le categorie già coperte da test precedenti (n° posizioni, size,
stop, rotazioni) non sono state ripetute — vedi §8.1-8.8.

**Adottati:**

1. **Banda di isteresi adattiva alla volatilità** (`V2_HYSTERESIS_K = 0.5`,
   sostituisce il 2% fisso uguale per tutte le classi): BTC-USD e IEF hanno
   volatilità settimanale profondamente diverse — una banda unica scattava
   troppo spesso per IEF e troppo raramente per BTC. Banda = `k × volatilità
   settimanale realizzata (12w)` dell'asset, clippata tra 0,5% e 15%. Grid
   test su k da 0,15 a 2,0: plateau stabile da k=0,5 a k=2,0 (non un picco
   isolato). A k=0,5: Sharpe 1,39→1,45, Calmar 0,94→1,10, MaxDD 15,9%→14,0%,
   alpha CAPM 10,64%→11,17% (p=0,0001), meglio anche nel Bear 2022 (-5,6% vs
   -7,9%).
2. **Conferma multi-timeframe** (`V2_SHORT_MA_WEEKS = 20`): oltre alla MA 40
   settimane (isteresi), richiede che il prezzo sia anche sopra una MA più
   corta (20 settimane) — diverso dalla "doppia conferma trend+momentum" già
   respinta (quella univa due segnali diversi; qui sono due orizzonti dello
   stesso trend). Plateau reale tra 12 e 24 settimane, degrada oltre le 28
   quando le due medie convergono (comportamento sensato). A 20w: Sharpe
   1,39→1,49, Calmar 0,94→1,31, MaxDD 15,9%→12,3%, CAGR 14,92%→16,04%, e
   **meno** eventi/anno (23,4→21,4).

**Bug trovato durante l'implementazione:** la banda adattiva produceva un
`np.float64` invece di un float Python, con lo stato di isteresi che diventava
`np.bool_` — non un problema funzionale, ma avrebbe rotto la serializzazione
JSON dello stato in produzione (`json.dump` non serializza tipi numpy).
Corretto con cast espliciti; il bug è stato scoperto dai test automatici
(2 test falliti su un controllo di identità `is True`), non in produzione.

**Non adottati (con motivazione):**

3. **Tax-loss harvesting a fine dicembre**: vendita e riacquisto immediato dei
   titoli del basket in perdita non realizzata, per compensare l'anno fiscale
   corrente. Effetto nullo, verificato **sia prima che dopo** la correzione
   del riporto minusvalenze a 4 anni (§8.9-bis sotto): netA 12,34%→12,33%,
   differenza di $16 su $109k di tasse pagate. Il turnover naturale della
   strategia (108-114 eventi/anno sul basket) è già così alto che le
   minusvalenze si realizzano quasi sempre entro l'anno fiscale corrente —
   non c'è quasi nulla da "raccogliere" in più forzando la vendita a
   dicembre. Confermato con un controllo diretto: **zero minusvalenze sono
   mai scadute inutilizzate** sui 12 anni testati (né sul segnale macro né
   sul basket completo) — il limite dei 4 anni (art. 68 TUIR) non è mai
   vincolante per questo disegno, quindi non ha senso nemmeno ridurre
   ulteriormente il turnover per "rientrare" in quella finestra: è già
   ampiamente rispettata.
4. **Fattore Qualità** (filtro ROE minimo sopra la selezione per bassa
   volatilità): segnale positivo ma modesto con l'overlay completo (CAGR
   15,01%→15,19%, netA 12,67%→12,88%, Sharpe 1,41→1,44) — molto più
   contenuto del test isolato (CAGR 9,52%→11,14%). **Limite dichiarato non
   risolto**: usa il ROE ATTUALE applicato retroattivamente alle date
   storiche di selezione (nessuna fonte gratuita di fondamentali
   point-in-time in questo repository) — bias di look-ahead, il risultato è
   un limite superiore ottimistico, non una stima realistica. Non adottato:
   il segnale non è abbastanza forte da giustificare l'uso di dati che non
   erano disponibili alle date storiche.
5. **Momentum cross-sectional** (26 settimane, con lo stesso buffer-rank e
   vincolo settoriale del disegno deployato — un'implementazione più moderna
   di quanto l'audit originale v1 avesse mai testato): isolato mostra un
   drawdown quasi doppio (39,9% contro 21-27% del basket low-vol) — il
   classico "momentum crash" della letteratura. Con l'overlay macro completo
   il vol-targeting doma parte del rischio (MaxDD scende a 16,2%), e l'alpha
   non è più nullo come nell'audit v1 (11,04%, p=0,0002, comparabile
   all'11,31% del disegno deployato) — ma Calmar resta peggiore (0,95 vs
   1,13) e MaxDD resta peggiore (16,2% vs 13,3%). Non adottato: va contro il
   vincolo esplicito dell'utente di volatilità inferiore al benchmark; un
   rendimento netto marginalmente migliore (+0,41pp) non compensa un profilo
   di rischio peggiore quando il rischio più basso è un requisito, non solo
   una preferenza.

**Bug fiscale trovato e corretto (§8.9-bis):** durante la verifica del punto
3, un dubbio dell'utente sul limite dei 4-5 anni ha fatto emergere che il
`TaxLedger` (usato in *tutti* gli script di backtest di questo progetto)
resettava il pool minusvalenze a zero ogni fine anno **indipendentemente dal
segno** — scartando per sempre le perdite non compensate nello stesso anno,
invece di riportarle fino a 4 anni come previsto dall'art. 68 TUIR. Era una
semplificazione dichiarata nel codice ("compensabili nello stesso anno", non
un bug nascosto), ma **sottostimava** il rendimento netto (non lo
sovrastimava): l'utente aveva più occasioni reali di compensare di quante il
modello gliene concedesse. Corretto con una coda FIFO che scade dopo 4 anni
(`multi_asset_lab.TaxLedger`, 3 nuovi test in `tests/test_tax_carryforward.py`,
tutti passano). Effetto sul disegno deployato: netA 12,61%→12,64% (piccolo,
la strategia macro ha poche annate in perdita netta).

Track record Feb 2024-oggi (§8.6) rigenerato una quarta volta con entrambi i
miglioramenti adottati attivi, per coerenza piena: NAV finale $125.308 →
**$127.112**, eventi tassabili 229 → **193**.

### 8.10 Bug di produzione trovato e corretto — il peso non seguiva la deriva di prezzo

Innescato da una domanda diretta dell'utente ("questi ribilanciamenti non
tagliano la coda grassa dei guadagni?"). Risposta in due parti, una
rassicurante e una no.

**Parte rassicurante:** il meccanismo di trim confronta il nuovo peso target
con il vecchio peso target — non con il vero peso attuale — quindi un titolo
che sale non viene tagliato per pura rivalutazione di prezzo tra un
ribilanciamento e l'altro. La "coda grassa" non viene sistematicamente
recisa.

**Parte non rassicurante, un bug reale:** `pos["weight"]` restava congelato
al valore impostato all'ultimo ribilanciamento, **mai aggiornato per
riflettere la deriva di prezzo** nel frattempo. Due conseguenze concrete:
1. Il compounding del NAV (`mark_to_market_and_compound_nav`) pesava OGNI
   posizione al suo peso congelato per l'intero periodo fino al ribilanciamento
   successivo, invece che al suo peso vero (crescente per un vincitore,
   calante per un perdente) — sottostimava sistematicamente il contributo dei
   vincitori al NAV composto, l'esatto contrario della paura dell'utente ma
   comunque un errore reale. Verificato a mano: due posizioni al 50%, una
   guadagna il 10% per 2 giorni consecutivi, l'altra piatta → NAV vero
   $110,50, NAV con il bug $110,25.
2. Il "Peso (%)" mostrato in dashboard era il target dell'ultimo
   ribilanciamento, non il peso vero attuale — poteva discostarsi in modo
   crescente dalla realtà quanto più tempo passava dall'ultimo
   ribilanciamento.

**Correzione:** `mark_to_market_and_compound_nav` ora aggiorna `weight` insieme
al NAV, con la stessa formula usata per il NAV stesso (nuovo peso = vecchio
peso × rendimento della posizione / rendimento del portafoglio) —
matematicamente equivalente al tracking per azioni reali (verificato nei
test), senza bisogno di introdurre un nuovo campo "shares". Come effetto
collaterale, questo rende anche `update_portfolio` (che legge `weight` per
decidere trim/incrementi) piu' preciso, perche' ora confronta il target nuovo
con il peso VERO attuale, non con un target congelato. 2 nuovi test in
`test_backend.py` (21/21 totali passano). Track record (§8.6) rigenerato una
quinta volta: NAV $127.112 → **$127.479**.

### 8.11 Gap di chiarezza operativa in dashboard — corretto

Prima parte della stessa domanda dell'utente: non era chiaro in dashboard
come gestire i ribilanciamenti mensili. Verificato: il messaggio Telegram
aveva gia' una sezione " Ordini da eseguire oggi" con il dettaglio delle
operazioni, ma quella lista non veniva mai salvata su disco — se l'utente
perdeva la notifica, non c'era modo di recuperarla dalla dashboard senza
scorrere l'intero storico operazioni. Corretto: `backend.py` ora persiste
`last_action_log`/`last_action_date` in `portfolio.json` ad ogni decisione,
e `app.py` mostra un riquadro dedicato in cima al Tab Portafoglio ("Ultimo
ribilanciamento — operazioni da replicare sul tuo broker") quando presente.

### 8.12 Redesign notifica Telegram — due formati invece di uno

Su richiesta esplicita dell'utente ("deve essere tutto lean, frictionless,
basso carico mentale, perfetto connubio tra professionalità istituzionale e
consumer retail"), `backend.py::send_telegram_alert` è stato riscritto.

**Prima:** un solo formato inviato ogni venerdì (`is_friday` è vero ogni
venerdì, non solo nei venerdì di decisione), sempre con: header con emoji
decorative (////), l'intero elenco `open_positions` ripetuto per
intero (già lungo con 16 posizioni, destinato a crescere), e un footer
statico identico ogni volta a prescindere dal contenuto.

**Dopo:** due formati distinti a seconda che ci sia qualcosa da fare o meno:
- **Venerdì silenzioso** (nessun ordine, nessun cambio di regime — la
  maggioranza dei venerdì): un messaggio breve con il P&L aggregato
  ponderato sulle posizioni aperte e il numero di posizioni, invece
  dell'elenco completo.
- **Venerdì con azione** (ordini da eseguire e/o cambio di regime): elenco
  ordini e/o alert macro, senza più il riepilogo completo del portafoglio
  (già ridondante con l'elenco ordini) e con un rimando esplicito alla
  dashboard per il dettaglio completo.

Entrambi i formati chiudono con una riga di stato sintetico per classe
(/ per Azioni/Bitcoin/Oro/Obbligazioni).

**Bug di semantica colore corretto nello stesso intervento:** la versione
precedente usava  per "classe in pausa" (`alloc.get(classe,0)==0`) —
esattamente la stessa violazione della regola "il rosso è riservato al P&L
negativo, mai allo stato attivo/inattivo" già trovata e corretta nella
dashboard in questa stessa sessione (una classe in pausa è spesso una
postura difensiva corretta, non una cattiva notizia). Sostituito con ,
coerente con `app.py`.

Nessun cambio, in questo intervento, al contenuto salvato in
`action_log`/`portfolio.json` (la stringa con le emoji originali resta
quella mostrata nella dashboard — solo la versione inviata a Telegram viene
ripulita localmente prima dell'invio). La logica di trigger dell'invio
(`is_friday or macro_events or has_orders` a quel momento) è stata invece
corretta subito dopo — vedi §8.13, dove si è scoperto un bug reale proprio
in quel trigger.

### 8.13 Bug di produzione trovato e corretto — decisione mensile e alert Telegram ancorati al giorno sbagliato

Innescato da una domanda diretta dell'utente ("stanotte l'app si è
aggiornata ed è stato mandato il messaggio telegram?"). Verificato via API
GitHub (workflow riuscito, commit pushato con successo) che l'esecuzione
notturna era andata a buon fine, ma **nessun messaggio Telegram era stato
inviato** quella notte.

**Causa, in due parti collegate:** `is_rebalancing_schedule()` calcola
`is_friday` dal giorno della settimana **al momento reale dell'esecuzione**,
non dallo slot di cron che l'ha innescata. I workflow schedulati di GitHub
Actions possono slittare di ore rispetto all'orario dichiarato (`0 23 * *
1-5`, verificato con i timestamp reali delle ultime esecuzioni: run pensate
per le 23:00 UTC di un giorno feriale partite invece a notte fonda, in un
caso oltre mezzanotte). L'esecuzione pensata per l'ultimo venerdì di agosto
2026 (28 agosto) è partita alle 03:58 UTC di **sabato 29 agosto** —
`is_friday` è quindi risultato falso quella notte, e con esso sia il
trigger dell'alert settimanale sia (potenzialmente, in un mese con
slittamento peggiore) la stessa decisione mensile di ribilanciamento
(`is_rotation`, che richiede `is_friday`).

**Verificato l'impatto reale prima di correggere (per lo standing
instruction di controllare sempre le conseguenze di un bug):** confrontando
`apex_data.json` storico via l'API commit di GitHub, la decisione mensile
di fine agosto **era comunque scattata** — non su questa esecuzione, ma su
quella precedente (pensata per giovedì 27, slittata anch'essa fino alle
06:27 UTC di **venerdì** 28 per puro caso di tempistica, quindi `is_friday`
è risultato vero lì per coincidenza). Nessun ribilanciamento è stato perso
questo mese, ma **solo per fortuna della direzione dello slittamento** — un
mese in cui lo slittamento fosse stato anche di un solo giorno in più
avrebbe potuto saltare la decisione mensile per l'intero mese, senza alcun
segnale d'errore (il workflow risulta comunque "success"). L'alert
Telegram settimanale, invece, è stato effettivamente saltato quella notte:
nessun ordine, nessun cambio di regime, e nessun venerdì rilevato — le tre
condizioni del trigger erano tutte false.

**Correzione, in `backend.py`:** entrambi i controlli non dipendono più dal
giorno della settimana al momento esatto dell'esecuzione:
- `compute_should_decide(now_dt, prev_state, just_migrating)`: finestra
  negli ultimi 5 giorni del mese + un flag persistito
  (`v2_state["last_decision_month"]`) che ricorda l'ultimo mese già
  deciso. La prima esecuzione giornaliera che cade in quella finestra
  cattura la decisione, una sola volta per mese, indipendentemente da quale
  giorno esatto della settimana sia quando parte davvero.
- `compute_weekly_due(today_str, last_alert_str)`: l'heartbeat settimanale
  ora dipende dai giorni trascorsi dall'ultimo alert Telegram **inviato con
  successo** (persistito in `portfolio.json["last_telegram_alert_date"]`,
  aggiornato solo se `send_telegram_alert` ritorna `True` — la funzione ora
  restituisce lo stato di invio invece di limitarsi a stampare un log),
  soglia di 6 giorni invece di richiedere che sia letteralmente venerdì.

Entrambe le funzioni sono isolate e testabili (non richiedono più
`datetime.now()` impliciti): 4 nuovi test in `test_backend.py` (26/26
totali passano), inclusa la riproduzione esatta dello scenario di
slittamento del 28-29 agosto 2026.

**Bug collegato trovato durante la stessa verifica, anch'esso corretto:**
`sync_github.py::FILES_TO_SYNC` includeva `apex_data.json`, `portfolio.json`
ed `equity.json` — file di dati live scritti ogni notte dal workflow
"Aggiorna Dati Apex". Un deploy di codice lanciato da questa sessione con
una copia locale non aggiornata di questi tre file li avrebbe sovrascritti
con dati vecchi (posizioni, NAV composto, storico equity) al prossimo push.
Verificato retroattivamente (confronto byte-per-byte tra i commit prima/dopo
ogni push di questa sessione via l'API GitHub) che **non è mai successo
finora** — le copie locali erano per puro caso già allineate ad ogni push
—, ma è un rischio strutturale reale, non solo teorico, per i push futuri.
Corretto rimuovendo i tre file dalla lista: `sync_github.py` ora sincronizza
solo codice/documentazione, mai dati di trading live, che restano di
proprietà esclusiva del workflow schedulato.

### 8.14 Bug di produzione trovato e corretto — decisione ed esecuzione nella stessa barra di prezzo

Innescato da una domanda diretta dell'utente: "il motore ed i test devono
considerare i segnali del venerdì ed eseguirli il lunedì (sia acquisto che
vendita), è corretto?".

**Verificato nel codice dei backtest validati** (`full_strategy_backtest.py`
riga 83, `generate_v2_track_record.py` riga 104 — quelli su cui si basano
tutti i numeri di CAGR/Sharpe/Calmar/alpha di questo documento): entrambi
usano `exec_map = {min(i + 1, n - 1): w for i, w in zip(me_idx, w_vt)}` su
una serie **ricampionata a barre settimanali** (`quantlab_core/data.py`:
`interval="1wk"`/`"1week"`) — cioè un ritardo di **un'intera settimana**
(prossimo venerdì) tra decisione ed esecuzione, non di un giorno lavorativo,
applicato uniformemente a tutti gli asset compreso BTC-USD (nessun
trattamento speciale per la crypto nel backtest, è solo un'altra colonna
sulla stessa griglia settimanale del venerdì).

**Verificato nel codice live** (`backend.py`, prima di questa correzione):
nessun ritardo esplicito. Il segnale si calcolava sull'ultima chiusura
settimanale disponibile, ma l'esecuzione (`update_portfolio`) avveniva
subito, nella stessa esecuzione, usando l'ultimo prezzo di chiusura
**giornaliero** disponibile — che, se l'esecuzione cadeva di venerdì (il
caso comune prima del fix di scheduling in §8.13), coincideva esattamente
con la stessa chiusura di venerdì usata per decidere: **ritardo zero**, mai
testato né validato in nessun backtest di questo documento, e operativamente
irrealistico (un investitore reale non può eseguire un ordine al prezzo di
chiusura di venerdì sera).

**Test di validazione** (script `execution_lag_test.py` in
`/home/davide/Scaricati/trading`, dati giornalieri reali yfinance su
SPY/IEF/GLD/BTC-USD/SHY, segnale invariato — solo la convenzione di
esecuzione cambia):

| | CAGR | netA | netB | Sharpe | Calmar | MaxDD | ev/yr | alpha CAPM |
|---|---|---|---|---|---|---|---|---|
| Baseline (validato, prossimo venerdì, ~7gg) | 13,82% | 12,03% | 11,61% | 1,35 | 0,74 | 18,7% | 18,5 | 9,71% (p=0,0004) |
| A — lunedì per tutti, BTC incluso | 13,98% | 12,14% | 11,77% | 1,37 | 0,87 | 16,1% | 18,6 | 10,01% (p=0,0003) |
| B — lunedì per azioni/ETF, sabato per BTC | 14,24% | 12,39% | 12,03% | 1,38 | 0,82 | 17,3% | 18,8 | 10,24% (p=0,0002) |

**Cautela dichiarata:** la riproduzione della baseline in questo test
(CAGR 13,82%) non coincide esattamente con la cifra già registrata in
questo documento per il proxy SPY (14,92%, §8.3) — probabilmente per una
differenza tra dati giornalieri ricampionati a settimanale in questo test
e dati nativamente settimanali (Twelve Data/yfinance `1wk`) usati nei test
precedenti, non un errore di logica (il codice del segnale è invariato,
preso identico da `trend_ts_refined`/`multi_asset_lab`). Le tre righe
restano confrontabili tra loro (stesso harness, stessa fonte dati), ma non
sostituiscono le cifre assolute già registrate altrove nel documento.

**Verdetto: esecuzione di lunedì adottata (variante A), uniforme per tutti
gli asset inclusa BTC.** Eguaglia o supera la baseline validata su ogni
metrica (Sharpe, Calmar, MaxDD, alpha tutti migliori) — coerente con
l'attesa: meno ritardo tra segnale ed esecuzione aiuta un disegno
trend-following, non lo danneggia. Nessuna necessità di validazione
aggiuntiva prima di adottarlo: è un miglioramento netto rispetto a quanto
già documentato, non una nuova variante divergente.

**BTC: nessun trattamento speciale (variante B scartata).** B vs A è
sostanzialmente rumore (145 decisioni su ~12 anni): CAGR/alpha
leggermente migliori, Calmar/MaxDD leggermente peggiori, nessun vantaggio
consistente in una direzione. La complessità operativa di due giorni di
esecuzione diversi nello stesso evento di ribilanciamento (un investitore
retail che deve eseguire manualmente su due giorni invece di uno) non è
giustificata da una differenza di questa entità. BTC può negoziare nel
weekend, ma questo disegno non ne trae beneficio: eseguito il lunedì
insieme a tutto il resto.

**Correzione implementata in `backend.py`:** introdotto un vero stato a due
fasi, `v2_state["pending_decision"]`, che separa la DECISIONE (segnale +
eventuale rotazione trimestrale del basket, calcolati e persistiti ma non
ancora eseguiti) dall'ESECUZIONE (ordini reali, prezzi reali, alert
Telegram, `action_log`):
- `compute_should_decide` (§8.13) segnala che serve una nuova decisione;
  se non ce n'è già una in attesa, il segnale/basket vengono calcolati e
  salvati in `pending_decision` (con la data di decisione), ma **non**
  eseguiti in questa stessa esecuzione — `output["allocations"]` e
  `output["top20"]` restano quelli attivi precedenti, dashboard e Telegram
  non cambiano ancora nulla.
- `compute_executing_pending(prev_pending, ultima_data_di_mercato_SPY)`
  (nuova funzione, testata isolatamente): vero solo quando l'ultima barra
  di mercato realmente disponibile è successiva al giorno della decisione
  — non basta che sia passato un giorno di calendario, altrimenti
  un'esecuzione ritardata nel weekend (nessun nuovo giorno di borsa)
  eseguirebbe comunque alla stessa chiusura di venerdì, con ritardo zero
  reale nonostante il ritardo di calendario apparente. Con lo scheduling
  feriale attuale, per una decisione di venerdì questo diventa vero alla
  prima esecuzione di lunedì.
- Solo quando `executing_pending` è vero: `update_portfolio` viene
  chiamato con i prezzi REALI del giorno di esecuzione, `action_log` e
  l'alert Telegram vengono generati, `pending_decision` viene svuotato.

4 nuovi test in `test_backend.py` (27/27 totali passano), inclusa la
riproduzione esatta dello scenario "decisione di venerdì, barra di mercato
ancora di venerdì il sabato successivo → resta in attesa; barra di lunedì
→ esegue".

### 8.15 Ri-verifica sistematica di tutte le decisioni precedenti dopo il fix del ritardo (§8.14)

Innescata da una domanda diretta e legittima dell'utente dopo il fix di
§8.14: se il ritardo tra segnale ed esecuzione era sbagliato in tutti i
test precedenti (validati con un ritardo di una settimana, mai di un
giorno), quei test restano validi? Potrebbero cambiare risultato?

**Principio guida:** ogni confronto precedente (variante vs disegno
deployato) usava la STESSA convenzione di ritardo su entrambi i lati, quindi
i confronti relativi restavano validi come confronti — il problema era solo
che il codice **live** non replicava nessuna delle convenzioni testate
(ritardo zero, mai validato). Restava però una domanda aperta: un ritardo
diverso (lunedì invece di una settimana) applicato a TUTTE le varianti
avrebbe potuto cambiare quale vince, specialmente per le decisioni con
margini stretti (dello stesso ordine di grandezza dell'effetto del cambio
di convenzione, ~0,15-0,2 Sharpe / ~2pp Calmar-MaxDD).

**Metodo:** identificate le decisioni con margine largo (scarto di
performance molto più grande dell'effetto atteso del cambio di convenzione,
o scartate/adottate per ragioni meccaniche/metodologiche non numeriche) come
robuste per costruzione, senza bisogno di ri-test. Ri-testate esplicitamente
tutte le decisioni con margine stretto, sotto la convenzione corretta
(esecuzione di lunedì), usando lo stesso harness del basket reale
point-in-time (non semplificazioni a livello di solo proxy SPY, tranne dove
esplicitamente indicato).

**Robuste per costruzione (non ri-testate, margine troppo largo per essere
ribaltato):** banda di non-negoziazione, ETF inversi simmetrici, risk
parity (crollo, non un margine), ribilanciamento trimestrale, kill-switch,
tax-loss harvesting, fattore qualità (scartati per ragioni meccaniche/di
dati, non di margine), sleeve commodity (scartata per instabilità tra
campioni, non per margine corto).

**Ri-testate, verdetto CONFERMATO (nessun ribaltamento):**

| Decisione | Margine originale (settimana) | Margine ri-testato (lunedì) |
|---|---|---|
| Segnale multi-proxy | Sharpe 1,39→1,29 | Sharpe 1,12→0,88 (proxy), 1,14 vs 0,88 dopo correzione — stessa direzione, alpha perde di nuovo significatività in entrambi i casi |
| Mix statico 70/30 BTC/ETH | Sharpe 1,39→1,32 | Sharpe 1,37=1,37 (pari), Calmar e alpha restano peggiori |
| Dimensione basket (10/15/20) | Top-15 vince su ogni metrica | Top-15 vince ancora su ogni metrica |
| Scalare per numero di posizioni invece che per taglia | Calmar 1,13→0,97, MaxDD 13,3%→15,3% | **Margini identici** (stesso Calmar, stesso MaxDD, stesso risparmio fiscale del 19%) |
| Momentum cross-sectional | Calmar 0,95, MaxDD 16,2% vs 1,13/13,3% | **Margini quasi identici** |
| Ampiezza basket scalata per volatilità SPY | Neutro-leggermente peggiore su 3 calibrazioni | Confermato neutro-leggermente peggiore, stessa direzione su Calmar/MaxDD in tutte e 3 |
| Pesatura inverse-vol nel basket azionario | Mai testata con l'overlay completo (solo isolata: Sharpe 0,75→0,65) | **Testata per la prima volta con l'overlay completo**: quasi equivalente (CAGR -0,10pp, Sharpe -0,01, Calmar -0,02) — il divario isolato spariva quasi del tutto sotto l'overlay, ma resta comunque leggermente peggiore. Chiude un buco di verifica aperto dall'inizio del progetto. |

**Ri-testato, risultato NUOVO/RIBALTATO — candidato genuino:**

Basket crypto a bassa volatilità (BTC/ETH/SOL/ADA/XRP, top-2 di 5,
rotazione trimestrale, stessa logica del basket azionario). Originariamente
scartato (Sharpe 1,39→1,26, Calmar 0,94→0,90). Sotto l'esecuzione corretta
di lunedì, **ribaltamento parziale, non una bocciatura pulita**:

| | CAGR | netA | Sharpe | Calmar | MaxDD | alpha CAPM |
|---|---|---|---|---|---|---|
| Solo BTC-USD (deployato) | 15,27% | 13,18% | 1,48 | 0,97 | 15,7% | 11,04% (p=0,0001) |
| Basket 5 monete, top-2 | 15,60% | 13,48% | 1,43 | **1,02** | **15,3%** | 11,05% (p=0,0001) |

Batte "solo BTC" su CAGR, rendimento netto, Calmar e drawdown massimo;
perde solo un po' su Sharpe; alpha praticamente identico. Testato anche un
bacino allargato a 12 monete su 23 candidate mid-cap (su richiesta
dell'utente, verificando prima la qualità/lunghezza dello storico di
ciascuna candidata — escluse UNI-USD e MATIC-USD, delistate/rinominate su
Yahoo prima della fine del campione): **peggiora nettamente** (Sharpe 1,31,
Calmar 0,91 — sotto anche "solo BTC" —, MaxDD 17,7%, eventi tassabili/anno
54,6 contro 21,6 del basket piccolo) — allargare oltre 5 monete scambia
rischio ed efficienza fiscale per rendimento grezzo, direzione opposta a
quanto cercato.

**Verifica a griglia (richiesta esplicitamente prima di adottare qualunque
cosa, stesso standard di isteresi adattiva/multi-timeframe/buffer-rank —
§8.3/§8.9): risultato negativo, top-2 NON è un plateau.** Testate tutte le
taglie da 1 a 5 sullo stesso bacino di 5 monete
(`execution_lag_altcoin_gridsize_test.py`):

| Taglia basket | CAGR | Sharpe | Calmar | MaxDD | alpha CAPM |
|---|---|---|---|---|---|
| Solo BTC-USD fisso (deployato) | 15,27% | 1,48 | 0,97 | 15,7% | 11,04% |
| top-1 di 5 | 16,43% | 1,48 | 1,05 | 15,7% | 12,03% |
| **top-2 di 5 (candidato originale)** | 15,60% | **1,43** | **1,02** | 15,3% | 11,05% |
| top-3 di 5 | 17,79% | 1,52 | 1,09 | 16,3% | 12,92% |
| top-4 di 5 | 18,81% | 1,55 | 1,16 | 16,3% | 13,64% |
| top-5 di 5 (equal-weight) | 18,39% | 1,52 | 1,06 | 17,3% | 13,24% |

Il punto candidato (top-2) è il **peggiore del gruppo** su ogni metrica
tranne il drawdown massimo — l'andamento sale-scende-sale invece di un
plateau liscio è il segnale classico che, con solo 5 candidate, il
risultato riflette il comportamento idiosincratico di 1-2 monete
specifiche, non un vero effetto di diversificazione. **Non è il caso
isolato fortunato temuto in negativo (un punto anomalo che sembrava buono),
è l'opposto: il punto già pubblicato era anomalo in negativo** — ma la
conclusione pratica è la stessa: non ci si può fidare di nessun punto
preciso su un bacino di sole 5 monete.

Su segnalazione dell'utente ("così poche monete da considerare?"), la
griglia è stata ripetuta sul bacino più ampio di ~23 mid-cap già usato per
il test "12 di 23" (sopra), da top-2 a top-15
(`execution_lag_altcoin_wide_gridsize_test.py`):

| Taglia (nominale) | CAGR | Sharpe | Calmar | MaxDD | alpha CAPM | taglia media effettiva |
|---|---|---|---|---|---|---|
| Solo BTC-USD fisso (deployato) | 15,27% | 1,48 | 0,97 | 15,7% | 11,04% | — |
| top-2 di 23 | 17,53% | 1,37 | 1,03 | 17,0% | 12,90% | 1,3 |
| **top-4 di 23** | 17,48% | **1,46** | **1,08** | **16,2%** | 12,72% | 2,2 |
| top-6 di 23 | 17,05% | 1,40 | 1,00 | 17,0% | 12,36% | 3,2 |
| top-8 di 23 | 16,73% | 1,39 | 0,99 | 16,9% | 12,00% | 4,1 |
| top-10 di 23 | 16,72% | 1,37 | 0,93 | 18,0% | 12,01% | 5,1 |
| top-12 di 23 | 16,08% | 1,31 | 0,91 | 17,7% | 11,39% | 6,0 |
| top-15 di 23 | 16,37% | 1,32 | 0,92 | 17,9% | 11,63% | 7,4 |

Questa volta la forma è tutt'altro che rumorosa: sale da top-2, tocca un
picco netto e pulito a top-4 (il migliore Sharpe/Calmar/MaxDD dell'intera
griglia), poi degrada in modo monotono fino a top-15 su ogni metrica di
rischio — esattamente la forma che un vero effetto di diversificazione
dovrebbe avere (beneficio che satura e poi si inverte quando i nomi
marginali aggiungono correlazione senza guadagno), non un artefatto di
rumore come nel bacino a 5 monete.

**Ma un limite serio impedisce di considerarlo pronto per la produzione:**
la "taglia effettiva media" è molto sotto il target nominale per ogni
riga — top-4 detiene in media solo 2,2 monete reali, non 4. Causa: la
maggior parte delle 22 altcoin candidate non aveva storico/liquidità
sufficiente prima del 2017-2020, quindi il basket si allarga gradualmente
solo nella seconda metà del campione — le righe a taglia nominale più alta
(top-10/12/15) sono particolarmente diluite da questo effetto e non vanno
sovra-interpretate. In pratica "top-4" per buona parte dei 12 anni si
comporta più come un top-2 su un bacino ristretto — la stessa taglia
effettiva già trovata inaffidabile nel test sul bacino a 5 monete, solo
composta da monete diverse (il bacino più ampio include anche mid-cap più
mature come LTC/XMR, non solo ETH/SOL/ADA/XRP) — un indizio che il
risultato dipenda più da QUALI monete specifiche finiscono nel basket che
da un vero effetto strutturale di ampiezza N.

**Verifica walk-forward dedicata (script
`execution_lag_altcoin_walkforward_test.py`, stessa metodologia esatta di
`walk_forward_test.py`, §8.4 — split a metà campione per numero di
decisioni mensili, `split_point = len(me_idx)//2`): TRAIN 2014-09-29 →
2020-08-31 (72 decisioni), TEST 2020-09-28 → 2026-08-24 (72 decisioni, mai
viste durante la selezione).**

Scelta la taglia in-sample (solo TRAIN, massimizzando lo Sharpe, senza
guardare il TEST): top-4 vince con Sharpe 1,68 in-sample (contro 1,60 di
solo-BTC nello stesso periodo).

Applicata quella stessa taglia (fissa, non re-ottimizzata) fuori campione:

| | CAGR | Sharpe | Calmar | MaxDD | ev/anno | alpha CAPM |
|---|---|---|---|---|---|---|
| top-4 (scelto su TRAIN) | 13,57% | 1,22 | 0,84 | 16,2% | 30,4 | 8,23% (p=0,047) |
| Solo BTC-USD | 13,83% | **1,36** | **0,88** | **15,7%** | **16,4** | 8,91% (p=0,019) |

**Verdetto definitivo: il vantaggio NON regge fuori campione — decade e si
inverte, la firma classica dell'overfitting.** Il decadimento dello Sharpe
tra TRAIN e TEST per il basket scelto è +0,46 (1,68→1,22) — molto più
grande del decadimento quasi nullo che `walk_forward_test.py` aveva
trovato per i parametri del motore azionario (Sharpe 1,35 sia in-sample sia
fuori campione, il riferimento dichiarato per "nessun overfitting" in
questo documento). Fuori campione, solo BTC-USD batte il basket scelto su
ogni singola metrica — Sharpe, Calmar, CAGR, MaxDD, alpha più forte e più
significativo — con circa la metà degli eventi tassabili/anno (16,4 contro
30,4). Il risultato promettente di questa stessa sezione sopra (basket
migliore di solo-BTC sull'intero campione) dipendeva da QUALE metà del
campione si guarda — non si generalizza.

**Conclusione definitiva per la produzione: nessuna diversificazione
crypto viene adottata. Solo BTC-USD resta il disegno corretto, confermato
walk-forward**, per la classe Crypto.

**Nota metodologica:** oltre 14 test di ri-verifica completati in questa
sessione sopra i 16 già registrati in §8.1/§8.9 — nessuno dei margini
larghi si è mosso; l'unico candidato che sembrava promettente (basket
crypto diversificato) non ha retto alla verifica walk-forward, l'unico
standard di validazione che conta davvero per un parametro mai visto prima
in questo documento. Buon esito del processo: il metodo anti-overfitting
di questo progetto ha funzionato esattamente come previsto, scartando
un'idea che sembrava vincente guardando l'intero campione.

### 8.16 Numero di riferimento definitivo — configurazione reale di produzione sotto esecuzione di lunedì

Tutta la ri-verifica di §8.15 ha usato, per isolare l'effetto del solo
ritardo di esecuzione, un motore semplificato (isteresi fissa al 2%,
nessuna conferma multi-timeframe, nessun vincolo settoriale) — non la
configurazione ESATTA oggi in produzione. Chiuso questo buco chiamando
direttamente le funzioni vere di `apex_v2_engine.py`
(`compute_v2_macro_signal`, `select_low_vol_basket`, con le costanti reali
`V2_HYSTERESIS_K=0.5`, `V2_SHORT_MA_WEEKS=20`, `V2_MAX_PER_SECTOR=2`)
invece di una reimplementazione di ricerca, eliminando ogni rischio di
scostamento tra "cosa testiamo" e "cosa gira" (script
`execution_lag_production_config_test.py`, verificato con un controllo di
sanità che riproduce esattamente il riferimento semplificato usato finora
prima di aggiungere le raffinature).

| | CAGR | netA | netB | Sharpe | Calmar | MaxDD | ev/anno | alpha CAPM |
|---|---|---|---|---|---|---|---|---|
| Riferimento semplificato (usato in §8.15) | 14,92% | 11,80% | 11,64% | 1,41 | 1,13 | 13,3% | 108,1 | 11,23% (p=0,0001) |
| **Configurazione reale di produzione** | **16,23%** | **13,08%** | **12,91%** | **1,53** | **1,85** | **8,8%** | 101,3 | **12,62%** (p=0,0000) |

**La configurazione vera è nettamente migliore del riferimento usato per
tutta la ri-verifica** — specialmente su Calmar (+0,72) e MaxDD (13,3%→8,8%,
oltre un terzo più basso). Questo numero sostituisce ogni "riferimento
Monday-lag" citato in §8.15 come base di paragone corretta d'ora in poi.

**Effetto su tutte le bocciature di §8.15: nessuna cambia, anzi si
rafforzano.** Ogni variante scartata in quella sezione (dimensione basket,
scalare per numero di posizioni, ampiezza per volatilità, pesatura
inverse-vol, segnale multi-proxy, momentum cross-sectional) è stata
confrontata contro un riferimento più DEBOLE di quello vero — la barra da
superare per giustificare un cambiamento di produzione è in realtà più alta
di quanto usato in quei confronti, quindi le bocciature restano valide a
maggior ragione, non c'è alcun rischio che il numero più alto le ribalti.

### 8.17 Cap di peso per classe — perché il 25% non è arbitrario, e un bug di leva nascosta trovato durante la verifica

Su richiesta esplicita dell'utente ("come è stato scelto questo cap? Il cap
massimo dovrebbe esistere?"), 4 approcci evidence-based testati per
decidere se il 25% base per classe attiva (§2) sia il valore giusto.

**Risultato che sembrava positivo, poi smascherato come artefatto di leva
non dichiarata:** un cap uniforme più alto (35% invece di 25%), scelto su
metà campione (TRAIN) e confermato sull'altra metà (TEST) con un
miglioramento enorme su ogni metrica (CAGR 15,46%→23,64%, alpha
11,49%→18,70%). Verifica avversariale immediata (per lo stesso motivo per
cui il basket crypto era sembrato buono prima del walk-forward — un
risultato così grande merita sospetto, non fiducia): **la formula di
vol-targeting reale (`apex_v2_engine.py`) non impone mai esplicitamente
`somma dei pesi finali ≤ 100%`** — quel vincolo vale solo per coincidenza
algebrica quando il cap è esattamente 25% e ci sono 4 classi (25%×4 =
100% esatto, mai di più). Con un cap al 35%, se 3 classi sono attive
insieme in un mese in cui il vol-targeting non è vincolante (`scale=1`,
successo nel 45,8% dei mesi TEST verificati empiricamente), l'esposizione
totale sale a 105% — leva non dichiarata, verificata su dati reali (non
solo sospettata), che viola direttamente la regola "mai a leva" di questo
progetto. La griglia estesa oltre 35% lo conferma senza ambiguità: al
cap 100% il CAGR sale a un innaturale 102%/anno con MaxDD di appena il
10,8% — impossibile per un disegno reale a 4 asset, è leva che si compone,
non edge.

**Scoperta positiva e utile, però: il 25% non era affatto un default
arbitrario mai testato.** È matematicamente **l'unico valore che garantisce
zero leva con 4 classi** (100%/4 = 25% esatto) — un vincolo strutturale
necessario, non un parametro libero da ottimizzare. Qualunque cap uniforme
sopra 1/N richiede un limite esplicito sull'esposizione aggregata (es. un
clip/rinormalizzazione post-scala che impedisca alla somma di superare il
100%) prima che i suoi risultati abbiano un senso — senza quel limite,
qualunque "miglioramento" trovato alzando il cap è sospetto per
costruzione, non solo per questo caso specifico.

**Cap differenziati per classe (Risk-tiered, Equity-tilted):** entrambe le
combinazioni testate a priori (prima di vedere qualunque risultato,
motivate da volatilità/affidabilità del segnale — Crypto più basso,
Equities più alto) **peggiorano** rispetto al 25% uniforme su quasi ogni
metrica sulla finestra TEST. Nessun beneficio dal dare più spazio solo alle
azioni a scapito delle altre classi.

**Cap da budget di rischio analitico:** derivazione basata sulla
volatilità media di ciascuna classe presa isolatamente, senza considerare
l'esposizione aggregata nel caso peggiore (più classi attive insieme) —
stesso tipo di problema del cap uniforme sopra, numeri fuori scala (CAGR
39%) coerentemente scartati come artefatto.

**Verdetto finale: il 25% attuale resta il valore corretto e va mantenuto
— non per pigrizia, ma perché è l'unico che garantisce strutturalmente
nessuna leva con 4 classi.** Un cap uniforme diverso potrebbe in teoria
valere la pena esplorare, ma SOLO aggiungendo prima un limite esplicito
sull'esposizione aggregata al test — altrimenti qualunque numero trovato è
inaffidabile per lo stesso motivo appena dimostrato. Considerare questo un
prerequisito, non un dettaglio, per qualunque test futuro su questo
parametro.

**Ri-test con il limite anti-leva aggiunto (script
`class_cap_clipped_test.py`): confermato, l'effetto vero è piccolo e misto,
non trasformativo.** Aggiunta una rinormalizzazione proporzionale quando la
somma dei pesi supererebbe il 100% (verificato: l'esposizione massima non
supera mai 100,00% con nessun cap testato, a differenza del 105% osservato
senza il limite). Con il limite attivo, la griglia TRAIN è quasi piatta
(Sharpe 0,88→0,89 da 25% a 100%, altro che la salita continua vista prima)
— esattamente il comportamento atteso da un vero compromesso rischio/
rendimento, non da un artefatto. Il cap vincente su TRAIN (75%) applicato
su TEST dà: CAGR 15,46%→17,25%, Calmar 1,76→1,83, alpha 11,49%→13,24%, ma
Sharpe 1,56→1,48 e MaxDD 8,8%→9,4%, entrambi leggermente peggiori. **Un
guadagno reale ma marginale, con un piccolo costo reale di concentrazione
— non un cambiamento da adottare in produzione senza un motivo più forte
di "leggermente meglio su alcune metriche, leggermente peggio su altre".**
Il 25% attuale resta la scelta raccomandata.

### 8.18 Universo azionario europeo aggiuntivo — testato e scartato

Punto 2 del to-do (§10): basket azionario europeo a bassa volatilità
(proxy segnale FEZ/EuroStoxx 50, universo di 42 blue-chip liquide
DAX/CAC40/AEX/SMI/IBEX/FTSE-MIB, top-8/buffer-15), affiancato al basket USA
esistente, slot Equities condiviso 50/50 quando entrambi i segnali sono
attivi. Validato con lo stesso split walk-forward di tutto questo
documento (TRAIN 2014-2020, TEST 2020-2026).

**Risultato: nessun beneficio, bocciatura netta su entrambe le finestre,
non solo marginale.** CAGR, rendimento netto, Calmar e alpha
flat-o-peggio sia su TRAIN sia su TEST rispetto al solo basket USA; Sharpe
pari sul TEST. L'unico effetto chiaro e coerente è un aumento consistente
degli eventi tassabili/anno (+23% TRAIN, +40% TEST), dal gestire due
rotazioni regionali indipendenti invece di una sola. Conferma l'aspettativa
già scritta in questo documento (miglioramento modesto, non
trasformativo) — anzi il risultato è più negativo di quanto atteso, un
costo netto senza alcun guadagno compensativo. **Limite dichiarato
dell'esperimento stesso:** l'universo azionario europeo usato NON è
point-in-time (blue-chip di oggi applicate retroattivamente), a differenza
dell'universo USA — un rischio di look-ahead reale, lo stesso tipo di
problema che l'audit originale aveva trovato critico in v1. Scartato anche
a prescindere da questo limite, data la bocciatura già netta.

### 8.19 Target di vol-targeting più alto — confermato: il 13% attuale è già vicino all'ottimo

Punto 11a del to-do (§10): esplorare, esplicitamente come leva di rischio
onesta (non un guadagno di efficienza gratuito), se alzare
`V2_VOL_TARGET` (oggi 13%) dentro/oltre il plateau già validato (8-25%)
migliori CAGR/alpha mantenendo un compromesso di rischio accettabile.
Verificato prima di tutto che il vincolo "mai a leva" resti strutturalmente
intatto per costruzione (`scale = min(1.0, target/port_vol)` non può mai
superare 1.0 qualunque sia il target) — a differenza del bug sui cap di
§8.17, qui non c'è alcun canale di leva nascosta, confermato empiricamente
(esposizione aggregata massima osservata 93,1%, mai sopra 100%).

**Griglia TRAIN (10/13/15/18/22/27/35%), selezione per Sharpe massimo:**
il valore migliore è **10%**, non più alto del 13% attuale — lo Sharpe
scende in modo monotono man mano che il target sale (1,51→1,50→...→1,27),
mentre CAGR sale (13,64%→21,95%) e MaxDD peggiora (6,4%→20,3%). Applicato
su TEST: 10% e 13% risultano sostanzialmente equivalenti (Sharpe 1,61 vs
1,59, Calmar 1,71 vs 1,80, CAGR 13,29% vs 15,82%) — nessun vincitore netto,
il 13% attuale è già vicino all'ottimo.

**Griglia TEST completa (diagnostica): una vera curva rischio/rendimento
limitata, non un artefatto.** CAGR sale con il target fino a un plateau
attorno al 22-27%, e — punto chiave — **Calmar mostra un picco interno
reale a 22% (2,02) e poi scende**: esattamente il comportamento atteso da
un compromesso di rischio genuino (a differenza della salita illimitata
vista nel bug di leva sui cap in §8.17, qui la curva si inverte davvero).

**Verdetto: nessun artefatto, il dial funziona esattamente come un dial di
rischio dovrebbe.** Il 13% attuale resta la scelta raccomandata per il
profilo di rischio dichiarato. Alzarlo verso 22-27% è un'opzione
legittima e ben educata se si vuole esplicitamente più CAGR grezzo in
cambio di un Sharpe/Calmar peggiore e un drawdown massimo molto più alto
(fino al 16-20%) — una decisione di rischio che spetta all'utente, non un
miglioramento da adottare automaticamente.

### 8.20 Bug trovato nei test di questa sessione — la finestra TRAIN "congelava" il portafoglio invece di fermarsi

Innescata da un confronto con uno script esterno (vedi §8.21) che riportava
numeri di TRAIN sensibilmente diversi dai nostri per la stessa
configurazione — invece di ignorare la discrepanza, verificata a fondo,
trovando un bug reale nei nostri stessi test.

**Causa:** in `class_cap_test.py` e `eu_basket_test.py`, la funzione di
simulazione riceve un sottoinsieme di date (`me_idx`, es. solo il periodo
TRAIN 2014-2020) ma il ciclo interno itera fino a `n = len(idx)` — la
lunghezza dell'INTERA serie storica, non del sottoinsieme passato. Il
ribilanciamento si ferma correttamente a fine TRAIN (nessuna nuova
decisione dopo quella data), ma il mark-to-market continua fino al 2026,
trascinando il portafoglio CONGELATO (pesi mai più aggiornati) attraverso
il bear market 2022 senza alcuna protezione — esattamente ciò che produce
un crollo fittizio (Sharpe 0,88, MaxDD 44,7% invece del vero 1,50/7,9%,
confermato da `vol_target_walkforward_test.py`, che usa correttamente una
simulazione continua su tutto il campione e poi estrae le statistiche per
sotto-periodo, e dal riferimento definitivo sull'intero campione in §8.16).

**Impatto sulle conclusioni già scritte:**
- **§8.19 (target vol-targeting): non toccato.** Usa il metodo corretto
  (simulazione continua, poi taglio in sotto-periodi).
- **§8.17 (cap per classe): il verdetto finale resta valido, ma il valore
  specifico "75% vince su TRAIN" no.** Il confronto finale (25% vs 75% su
  TEST) non è toccato dal bug (la finestra TEST arriva già alla fine vera
  del campione, niente su cui "congelarsi"), quindi la conclusione
  qualitativa (guadagno piccolo e misto, non trasformativo) regge. Ma la
  selezione del 75% come "vincitore su TRAIN" si basa su una misura rotta
  — quel numero specifico andrebbe riverificato con l'harness corretto
  prima di essere citato con sicurezza.
- **§8.18 (basket europeo): verdetto probabilmente ancora valido.** Stesso
  bug presente, ma essendo condiviso da entrambe le varianti confrontate
  (USA-solo e USA+EU), il confronto relativo su TRAIN è meno distorto del
  caso del cap (un solo punto di riferimento rotto). La bocciatura netta
  citata come base del verdetto viene dalla finestra TEST, non toccata dal
  bug.

Nessun impatto su codice di produzione (bug isolato negli script di
ricerca, mai in `apex_v2_engine.py`/`backend.py`). Verificato anche il
test in corso su vol-target+cap combinati per lo stesso bug, riusando
codice degli script coinvolti — trovato e corretto anche lì (vedi §8.21).

### 8.21 Vol-target e cap combinati — il 13%/25% deployato resta lo Sharpe-ottimo, ma esiste una frontiera rischio/rendimento non ancora validata fuori campione

Punto richiesto dall'utente dopo §8.17 e §8.19 (mai testati insieme).
Stesso bug di §8.20 trovato indipendentemente e corretto in questo script
prima di riportare risultati (confermato: dopo il fix, il punto
25%/13% dà Sharpe 1,49/MaxDD 7,9%, combacia col riferimento noto).

**Griglia TRAIN completa (16 celle, cap 25/35/50/75% × vol-target
13/15/18/22%), selezione per Sharpe massimo:**

| cap\vt | 13% | 15% | 18% | 22% |
|---|---|---|---|---|
| 25% (deployato) | **1,49** | 1,48 | 1,46 | 1,41 |
| 35% | 1,47 | 1,46 | 1,45 | 1,45 |
| 50% | 1,43 | 1,44 | 1,44 | 1,44 |
| 75% | 1,41 | 1,43 | 1,43 | 1,44 |

**Vincitore: 25%/13%, esattamente il disegno deployato.** Nessuna
combinazione testata batte il suo Sharpe. Confermato anche su TEST: la
combinazione scelta su TRAIN coincide col baseline (CAGR 15,46%, Sharpe
1,56, Calmar 1,76, MaxDD 8,8%) — non batte né i lever singoli testati
separatamente (solo-cap 75%/13%: Sharpe 1,48; solo-vt 25%/22%: Sharpe
1,50), è semplicemente ridondante quando l'obiettivo è lo Sharpe puro.
Vincolo anti-leva confermato: esposizione aggregata mai sopra 100,00% in
nessuna cella.

**Scoperta collaterale, NON validata fuori campione:** sulla griglia TRAIN,
il punto cap=35%/vol-target=22% mostra CAGR 25,96% (contro 16,84% del
baseline) con un costo di Sharpe minimo (1,45 contro 1,49) e Calmar quasi
pari (1,97 contro 2,14) — una spinta sostanziale di rendimento a un costo
di rischio apparentemente modesto. **Non è stato propagato al confronto
TEST** (la selezione per Sharpe massimo ha scelto il baseline, non questo
punto) — resta un candidato interessante ma non confermato, richiede un
giro dedicato prima di essere preso sul serio, con lo stesso standard
walk-forward di tutto questo documento.

Script: `/home/davide/Scaricati/trading/combined_cap_voltarget_test.py`.

### 8.22 Quality Momentum come filtro aggiuntivo — nessun effetto rilevabile, né positivo né negativo

Punto 2 della coda "spingere CAGR/alpha" (dopo l'analisi critica del testo
esterno "Alpha-Max", che proponeva Quality Momentum come SOSTITUTO della
bassa volatilità — qui invece testato come filtro AGGIUNTIVO, più
prudente: un titolo deve superare sia il ranking per bassa volatilità sia
un punteggio di quality-momentum positivo (pendenza × R² di una
regressione lineare sul prezzo, finestra 90 e 120 giorni testate
entrambe)).

**Il filtro non è cosmetico**: esclude in media il 35,6% (90gg) / 36,3%
(120gg) del pool di candidate altrimenti eleggibili per bassa volatilità
ad ogni rotazione trimestrale — cambia davvero l'universo selezionabile
la maggior parte dei trimestri, non è un vincolo che non scatta quasi mai.

**TRAIN (coerenza tra le due finestre):** 90gg e 120gg tracciano il
baseline quasi esattamente, nella stessa direzione (Sharpe 1,48/1,49
baseline vs 1,49/1,46 con filtro) — nessun rischio di "finestra fortunata
isolata", ma anche nessun segnale di effetto reale in nessuna delle due.

**TEST:** stesso quadro — CAGR, Sharpe, Calmar, MaxDD, alpha CAPM si
muovono tutti di quantità (≤0,03 Sharpe, ≤0,2pp CAGR) che si leggono come
rumore, non segnale, nonostante il filtro escluda davvero oltre un terzo
delle candidate ogni trimestre (esclude "il rumore non scatta mai" come
spiegazione del risultato nullo).

**Verdetto: nessun effetto rilevabile, in nessuna direzione.** Dato il
precedente negativo forte contro la selezione per momentum in questo
progetto (fallimento v1, bocciatura del momentum cross-sectional in v2),
un risultato nullo pulito è l'esito meno allarmante possibile: il Quality
Momentum non aiuta, ma nella forma additiva testata non ha nemmeno
rovinato il disegno validato, cosa che una sostituzione completa avrebbe
potuto fare. **Nessun cambiamento di produzione — non vale la pena
proseguire in questa forma additiva.**

Script: `/home/davide/Scaricati/trading/quality_momentum_filter_test.py`.

### 8.23 Analisi del documento esterno "APEX Quantitative Trilogy" — stesso difetto fondativo di v1, due idee salvate e validate sui nostri dati

Un secondo documento esterno proponeva tre varianti ("Elegant", "Alpha-Max",
"Fusion") con numeri di CAGR/Sharpe/MaxDD molto allettanti. Trovati e letti
gli script sorgente (`research/test_elegant_stocks.py`,
`test_hybrid_fusion.py` e correlati, nella cartella `research/` di questo
stesso repository). **Verificato per ispezione diretta del dataset
condiviso (`research/market_data_20y.pkl`, 504 titoli): l'universo
azionario è la composizione ATTUALE (2026) dell'S&P 500 applicata
retroattivamente a tutto il backtest** — include titoli come PLTR (quotata
dal 2020) e SOLV (spin-off del 2024), che non esistevano per buona parte
della finestra 2014-2020. È esattamente lo stesso difetto ("finding
critico #1") che l'audit originale aveva usato per bocciare v1 — bias di
sopravvivenza che falsa sistematicamente ogni cifra calcolata su questo
dataset, per tutti e tre i modelli. Conferma indipendente: il documento
riporta MaxDD quasi identico tra selezione low-vol e momentum (-14,37% vs
-14,39%), mentre il nostro test walk-forward reale (§8.9/§8.15) mostra un
divario netto (Calmar 1,13 vs 0,95, MaxDD 13,3% vs 16,2%) — un bias di
sopravvivenza appiattisce esattamente questo tipo di differenza. **Numeri
del documento scartati in blocco.**

Le due idee ARCHITETTURALI dietro "Elegant" (non i numeri) sono state però
isolate e testate correttamente sul nostro universo point-in-time reale,
con le funzioni vere di `apex_v2_engine.py` — vedi risultati incorporati
in §8.21/8.24 (cap dinamico, già confermato un miglioramento pulito) e
qui sotto (matrice di covarianza, scartata).

**Matrice di covarianza per il vol-targeting** (invece della stima grezza
per somma di volatilità individuali oggi in uso): testata isolata sul
nostro universo reale — CAGR e alpha salgono, ma Sharpe, Calmar e MaxDD
peggiorano tutti rispetto al baseline (Calmar 1,72 contro 1,76, MaxDD 9,4%
contro 8,8%). La matrice di covarianza vera lascia passare più rischio
aggregato di quanto faccia la stima grezza attuale — non è una
migliore stima "gratis", è semplicemente meno conservativa. **Scartata.**

### 8.24 Cap dinamico attivazione-consapevole — confermato un miglioramento pulito, senza costo

Idea nata dall'analisi di §8.23 ("Elegant"): invece del 25% fisso per
classe attiva, `cap = min(33,33%, 100% / numero_classi_attive)` — con 4
classi attive equivale esattamente a oggi (100%/4 = 25% < 33,33%), ma con
meno di 4 attive usa il capitale che altrimenti resterebbe fermo in cash,
invece di lasciarlo inerte. Diverso dal cap uniforme fisso già testato in
§8.17/8.21 (quel cap vale sempre lo stesso valore, indipendentemente da
quante classi sono attive).

Testato sul nostro universo point-in-time reale, funzioni vere di
`apex_v2_engine.py`, Monday-lag, walk-forward TRAIN/TEST:

| | CAGR | netA | Sharpe | Calmar | MaxDD | alpha CAPM |
|---|---|---|---|---|---|---|
| Baseline (25% fisso) | 15,46% | 12,40% | 1,56 | 1,76 | 8,8% | 11,49% (p=0,0022) |
| **Cap dinamico 33,3%** | **16,59%** | **13,26%** | 1,56 | **1,93** | **8,6%** | **12,46%** (p=0,0019) |

**Ogni metrica pareggia o migliora — nessun costo in nessuna direzione.**
Sharpe identico, Calmar/MaxDD/CAGR/alpha tutti migliori. Vincolo anti-leva
confermato (esposizione aggregata mai sopra 100%). **Candidato genuino per
l'adozione in produzione**, il primo trovato in tutta questa sessione
senza alcun compromesso di rischio.

### 8.25 Cap 35%/vol-target 22% — confermato un plateau vero fuori campione, non un artefatto

Punto di §8.21 (to-do §10.12), mai propagato al confronto TEST perché non
vincente su TRAIN per Sharpe puro. Applicato fisso (non riottimizzato)
sulla finestra TEST 2020-2026:

| | CAGR | netA | Sharpe | Calmar | MaxDD | alpha CAPM |
|---|---|---|---|---|---|---|
| Baseline (25%/13%) | 15,46% | 12,40% | 1,56 | 1,76 | 8,8% | 11,49% (p=0,0022) |
| **Cap 35% / vol-target 22%** | **22,89%** | **18,73%** | 1,50 | **1,99** | 11,5% | **17,38%** (p=0,0026) |

**Regge fuori campione, non decade.** CAGR/netto/alpha salgono in modo
sostanziale, Calmar migliora, costo reale ma modesto (Sharpe -0,06, MaxDD
+2,7pp). Verificato anche che non sia un punto isolato fortunato:
mappato il vicinato (cap 30-50% × vol-target 18-27%) — **il Calmar
migliora rispetto al baseline in OGNI punto testato** (1,96-2,15 contro
1,76), Sharpe resta in banda stretta (1,46-1,56), nessun salto brusco.
Il punto migliore del vicinato è in realtà cap50%/vt22% (Calmar 2,15,
il più alto della zona), non il cap35%/vt22% originale. **Plateau
genuino, confermato — non un artefatto.** Costo reale (MaxDD più alto):
è una scelta di rischio esplicita, non un miglioramento gratuito come
il cap dinamico di §8.24.

### 8.26 Le due idee non si compongono — competono, non un'unica "Apex v2.5" da adottare

Tentativo di unire §8.24 (cap dinamico, senza costo) e §8.25 (cap
piatto+vol-target più alto, vero compromesso) in un'unica formula: `cap =
min(ceiling, 100%/n_attive)` con ceiling alzato oltre 33,3% (fino a 50%) e
vol-target alzato fino al 22%. Griglia TRAIN 3×3: la selezione per Sharpe
massimo sceglie sempre ceiling=33,3%/vt=13% — **esattamente §8.24 da
solo**, nessuna fusione reale emerge dalla selezione.

**Causa meccanica identificata:** il cap attivazione-consapevole
(`min(ceiling, 1/n_attive)`) frena l'esposizione ogni volta che più
classi sono attive contemporaneamente — proprio la situazione in cui un
vol-target più alto dovrebbe garantire più esposizione. Il freno di §8.24
e la spinta di §8.25 si annullano parzialmente a vicenda invece di
sommarsi. Il cap piatto incondizionato di §8.25 resta il meccanismo
migliore per estrarre più CAGR/Calmar quando si accetta il compromesso di
rischio — non perché §8.24 sia sbagliato, ma perché la sua stessa natura
"mai sprecare capitale" è in tensione con "prendere sempre più rischio".

**Raccomandazione per un'eventuale "Apex v2.5": non una fusione, una
scelta esplicita tra due percorsi indipendenti:**
- **Percorso A (consigliato come base, nessun compromesso):** adottare
  solo il cap dinamico attivazione-consapevole di §8.24. Guadagno netto
  su ogni metrica, costo zero.
- **Percorso B (opzionale, se si accetta più rischio):** in aggiunta o in
  alternativa al percorso A, cap piatto 50%/vol-target 22% (§8.25) per chi
  vuole esplicitamente più CAGR/Calmar in cambio di un drawdown massimo
  più alto (11,3% contro 8,6-8,8%).

Una fusione più sofisticata (es. un ceiling che scala dinamicamente col
vol-target invece di restare fisso) potrebbe in teoria catturare il
meglio di entrambi, ma richiede un disegno diverso da quello testato qui
— non ancora esplorato.

Script: `/home/davide/Scaricati/trading/apex_v2_alt_macro_test.py`,
`cap_voltarget_plateau_check.py`, `apex_v25_ceiling_grid_test.py`.
Nessun file di produzione toccato — nessuna delle due idee è stata
ancora implementata in `apex_v2_engine.py`.

### 8.27 Terzo protocollo di test esterno — tre ipotesi, tutte verificate sui nostri dati reali

Un terzo documento esterno proponeva un "protocollo di test" con tre
ipotesi esplicite da falsificare. A differenza dei due documenti
precedenti (§8.23, entrambi con difetti strutturali reali), questo
adottava già lo stesso spirito di falsificazione di questo progetto —
testate tutte e tre direttamente sui nostri dati point-in-time reali,
funzioni vere di `apex_v2_engine.py`, walk-forward TRAIN/TEST.

**1. Vol-target al 16% — CONFERMATA, nessun rischio nascosto.**
Script `vol_target_16_falsification_test.py`. Su TEST: CAGR 15,82%→18,21%,
Calmar **migliora** (1,80→1,87, non "invariato" come ipotizzato — in
meglio), MaxDD 8,8%→9,8%. Stress test sui tre episodi storici isolati
(selloff dic 2018, crash COVID 2020, bear 2022): il peggioramento del
drawdown è distribuito in modo proporzionato su ogni episodio, nessun
episodio crolla in modo sproporzionato — **nessuna coda grassa
nascosta**. Coerente con §8.19 (il vero picco di Calmar arriva più avanti,
al 22%). Una scelta di rischio esplicita legittima.

**2. Basket a 20 titoli (buffer-rank 25) — RESPINTA su entrambi i fronti.**
Script `basket_size20_buffer25_test.py`. Su TEST: Calmar peggiora
(1,76→1,71), MaxDD peggiora (8,8%→9,0%) — l'opposto della premessa — e
gli eventi tassabili/anno salgono del 26% (92,3→116,7, stesse rotazioni
di composizione ma 5 posizioni in più che generano ciascuna i propri
eventi). Conferma e rafforza §8.3/§8.15 (15 titoli vince), anche con
l'abbinamento buffer-rank=25 mai testato prima.

**3. Vol-target dinamico per regime di ampiezza + acceleratore del cap —
RESPINTA, complessità non ripagata.** Script
`apex_v25_breadth_accelerator_test.py`, costruito sopra il cap dinamico
già validato (§8.24). Regola 1 (16%/12% a seconda che l'ampiezza di
mercato — quota di titoli sopra la propria MA40 settimane — superi il
60%): effetto piccolo e coerente tra TRAIN e TEST (CAGR +~2pp, Sharpe
-0,03), ma **è solo una versione complicata del semplice dial di
vol-target piatto già caratterizzato in §8,19/8,25** — la diagnostica sui
cambi di regime richiesta esplicitamente dal protocollo mostra 30 cambi
in 11,9 anni, di cui **8 su 30 (27%) si sono rivelati instabili/rientrati
entro 2 decisioni** — un costo di ritardo/falso segnale reale, non
nullo, che la complessità aggiuntiva (calcolo dell'ampiezza, soglia 60%)
non ripaga rispetto al dial semplice già esistente. Regola 2
(acceleratore al 40% quando Azionario+Oro sono entrambi in forte
uptrend): **nullo pulito** — scatta nel 33-46% delle decisioni ma non
sposta nessuna metrica in modo rilevabile, stesso schema del test
Quality Momentum (§8.22).

**Verdetto complessivo:** solo l'ipotesi #1 (vol-target 16%) regge, ed è
già coperta dal dial più semplice caratterizzato in §8,19/8,25 — non
serve un regime dinamico per ottenerla. Le ipotesi #2 e #3 sono respinte.
Nessun cambiamento di produzione da questo giro; nessuna nuova evidenza
oltre a quanto già raccomandato in §10 punto 13 (Percorso A/B).

### 8.28 Percorso B adottato in produzione — cap 50% / vol-target 22%

Decisione esplicita dell'utente su §10 punto 13: dato l'obiettivo
dichiarato di Apex come generatore di alpha, adottato il Percorso B
(§8.25) invece del Percorso A (§8.24, nessun costo ma guadagno più
piccolo). `apex_v2_engine.py`: `base_weight` alzato da 0,25 a 0,50,
`V2_VOL_TARGET` alzato da 0,13 a 0,22.

**Perché B e non A, in una frase:** il Calmar (rendimento aggiustato per
il drawdown) migliora con B — non è solo "più rischio per più
rendimento", è un profilo di efficienza rischio/drawdown migliore, al
costo di un drawdown massimo assoluto più alto (11,3% contro 8,6-8,8%
del disegno precedente) e di uno Sharpe leggermente inferiore (che
misura il rendimento per unità di volatilità, non di drawdown).

**Bug trovato e corretto PRIMA del deploy, non dopo:** con `base_weight`
a 0,50 e 4 classi, la somma dei pesi non è più garantita ≤100% per
costruzione algebrica come lo era con 0,25 (25%×4 = 100% esatto, mai di
più) — con più classi attive e volatilità realizzata moderata, il
fattore di scala del vol-targeting può non ridurre abbastanza da tenere
la somma sotto 100%, introducendo leva non dichiarata. Esattamente lo
stesso bug trovato e confermato negli script di ricerca (§8.17) prima di
essere qui prevenuto in produzione fin dall'inizio: aggiunta una
rinormalizzazione proporzionale esplicita in `compute_v2_macro_signal`
quando la somma dei pesi grezzi supera 100%, che rende il vincolo "mai a
leva" strutturale per qualunque valore di `base_weight`/`V2_VOL_TARGET`,
non solo per la combinazione 25%/13% originale. Nuovo test dedicato in
`test_apex_v2_engine.py` (uno scenario con tutte e 4 le classi attive e
volatilità moderata, che senza il limite supererebbe 100%) — 28/28 test
totali passano.

---

### 8.29 Basket azionario: da bassa volatilità a basso beta (vs SPY) — adottato in produzione dopo 5+ giri di verifica indipendenti

**Decisione esplicita dell'utente**, dopo un'indagine estesa in
`validation_suite/` (dettaglio completo, inclusi tutti i numeri, in
`validation_suite/README.md`): il criterio di selezione del basket
azionario passa da **volatilità realizzata assoluta minima**
(`select_low_vol_basket`) a **beta minimo rispetto a SPY**
(`select_low_beta_basket`, principio "Betting Against Beta",
Frazzini-Pedersen 2014) — un titolo può essere molto volatile in
assoluto ma muoversi poco IN SINTONIA col mercato (beta basso), o
viceversa; sono criteri concettualmente distinti, non la stessa cosa
misurata due volte.

**Percorso di verifica (non un singolo backtest — 5+ giri indipendenti
prima dell'adozione):**
1. Test iniziale: basket low-beta vs low-vol a parità di lookback (26
   settimane, lo stesso valore già in uso per la volatilità) — CAGR
   17,71% contro 16,50%, Sharpe 1,14 contro 1,08, MaxDD sostanzialmente
   invariato.
2. Sensibilità al lookback (griglia fine 16-39 settimane): vantaggio
   positivo e consistente su tutta la banda 22-33 settimane (non un
   singolo punto fortunato), tre punti della griglia escludono lo zero
   al 90% di confidenza.
3. **Walk-forward SENZA look-ahead nella selezione del lookback**: la
   selezione adattiva del lookback (usando solo dati passati) converge
   stabilmente su 22-24 settimane, confermando che la banda non è un
   artefatto del guardare tutto il campione insieme — ma un lookback
   FISSO a 26 settimane batte leggermente la selezione adattiva.
   **Implicazione diretta per l'implementazione: `V2_EQUITY_BETA_LOOKBACK`
   deve restare un valore fisso, mai ri-selezionato dinamicamente.**
4. Turnover/composizione: quasi identico a low-vol (60% contro 57% dei
   titoli sostituiti a trimestre), stessa concentrazione settoriale, ma
   sovrapposizione titoli effettivi tra i due criteri solo ~6,9% — la
   meccanica di selezione è sostanzialmente diversa, non un
   aggiustamento marginale dello stesso basket.
5. Comportamento nei crash specifici: **non è "protezione dai crash" in
   generale.** Nel crollo COVID 2020 (panico acuto, le correlazioni
   vanno tutte a 1) low-beta è stato leggermente PEGGIORE di low-vol
   (-30,16% contro -29,21%). Nel bear market 2022 (ribasso lento e
   strutturale da rialzo tassi) low-beta ha fatto MOLTO meglio (-7,10%
   contro -13,56%, +6,46pp) — l'edge è specifico ai ribassi lenti, non
   ai panici improvvisi.
6. Interazione col segnale di timing: il basket low-beta è realmente
   meno correlato a SPY (0,708 contro 0,775) — un disallineamento reale
   ma modesto col segnale di timing macro, che usa SPY come riferimento.
7. Criterio di uscita: uno switching automatico low-vol/low-beta basato
   su Sharpe rolling **peggiora** rispetto a una scelta fissa (MaxDD
   peggiore di entrambe le alternative statiche) — se si adotta
   low-beta, va tenuto permanente, senza interruttore automatico
   reattivo.
8. Numero di titoli: la griglia {10,12,15,18,20,25} conferma **15**
   (il valore attuale) già ottimo per il criterio low-beta, PBO-CSCV
   18,6% (nessun segnale di overfitting sulla taglia).

**Verdetto onesto, non trionfalistico:** l'effetto (~+1pp/anno di CAGR,
Sharpe migliore) non ha mai invertito segno in nessuno dei 5+ disegni di
verifica — un pattern più informativo di un singolo p-value — ma la sua
magnitudine si colloca al limite di risoluzione statistica di un
campione di ~11 anni: non tutte le configurazioni escludono lo zero al
90% di confidenza contro il preciso baseline di produzione. Trattarlo
come un miglioramento di **convinzione moderata**, confermato da
robustezza incrociata più che da significatività statistica netta, non
come un cambio a piena confidenza.

**Implementazione**: `apex_v2_engine.select_low_beta_basket` (nuova
funzione, richiede anche la serie prezzi di SPY come riferimento di
mercato, non necessaria per la volatilità assoluta) sostituisce
`select_low_vol_basket` come chiamata di produzione in `backend.py`.
`select_low_vol_basket` resta nel modulo, non rimossa, per compatibilità
storica e per i test di regressione esistenti. Nuova costante
`V2_EQUITY_BETA_LOOKBACK = 26` (indipendente da `V2_EQUITY_VOL_LOOKBACK`,
stesso valore numerico ma concettualmente distinta). Logica di buffer
di rank e vincolo settoriale condivisa tra i due criteri tramite un
helper comune (`_select_basket_by_metric`), indipendente dalla metrica
di ranking.

**Non ancora testato** (gap dichiarato, vedi `validation_suite/README.md`):
un campione azionario indipendente (es. un altro mercato) per confermare
che l'effetto non sia specifico allo storico S&P 500 2015-2026 usato per
tutta questa indagine. **Aggiornamento**: testato con un campione
indipendente non-US (15 ETF Paese sviluppati, §8.30 non applicabile
direttamente — vedi `validation_suite/README.md`, "Campione indipendente
non-US per BAB") — a livello di PAESE l'anomalia non si replica (anzi si
inverte), ma questo non invalida il risultato qui sopra: il meccanismo
BAB è specificamente sul rischio idiosincratico di singoli TITOLI
(investitori vincolati dalla leva), non un principio universale
applicabile a qualunque unità di analisi. Nessuna modifica a questa
sezione.

### 8.30 Pesatura Kelly frazionaria delle classi macro attive — adottato in produzione dopo 2 giri di verifica + valutazione della configurazione fissa

**Decisione esplicita dell'utente**, dopo un'indagine dedicata in
`validation_suite/` (dettaglio completo in `validation_suite/README.md`,
sezioni "Kelly sulle classi macro di Apex" e successive): il peso
nominale di ciascuna classe macro GIA' attiva per trend (§2-3) non è più
`base_weight_per_class` fisso e UGUALE per tutte (50%, §8.25), ma
`max(0, f*_classe) * kelly_fraction`, con `f* = Σ⁻¹ μ` (Kelly
frazionario, problema di Merton a utilità logaritmica) stimato su
rendimenti settimanali trailing delle 4 classi.

**Perché non è la stessa cosa di risk-parity/beta-weighting (entrambi già
falliti in questa indagine)**: risk-parity e class-weight beta-pesato
pesano PURAMENTE per l'inverso del rischio (1/vol, 1/beta) — qualunque
asset a rischio quasi nullo (Bonds) ottiene un peso enorme a prescindere
dal rendimento atteso. Kelly pesa per RENDIMENTO diviso RISCHIO AL
QUADRATO (`μ/σ²` nel caso diagonale) — un asset a basso rischio ottiene
un peso grande solo se il rendimento atteso lo giustifica. Empiricamente
non sovrappesa Bonds in modo patologico: riduce invece il peso medio di
Crypto (la sua volatilità enorme pesa più del suo μ elevato), un
meccanismo diverso, non lo stesso fallimento con un altro nome.

**Percorso di verifica (2 giri + valutazione diretta della configurazione
fissa, non un singolo backtest):**
1. Primo giro (`apex_kelly_class_weight_test.py`): finestra μ/Σ fissa a
   156 settimane, griglia di frazione [0, 0.25, 0.5, 1.0]. Full-sample:
   Sharpe 1,09-1,10 contro 1,01, MaxDD quasi dimezzato (-13,6/13,8%
   contro -21,53%). Walk-forward (3 ere): per la prima volta in questa
   indagine il meccanismo si discosta davvero dal controllo (mai
   frazione=0 selezionata dopo l'era 1). OOS Sharpe 1,05 contro 0,98,
   MaxDD -13,77% contro -21,53%. **Ma** CI 90% sulla differenza
   [-6,97;+7,26] enorme, PBO-CSCV 48,6% — al livello del rumore.
   Verdetto: non falsificato, non ancora provato.
2. Secondo giro (`apex_kelly_class_weight_second_round_test.py`): stress
   su griglia finestra [104,156,208] settimane × frazione, walk-forward
   esteso a 5 ere. Il beneficio NON è uniforme: a 104 settimane (2 anni)
   sparisce del tutto (errore di stima su μ troppo alto — limite noto di
   Kelly con campioni corti, non un artefatto ad hoc); a 156 e 208
   settimane si conferma pienamente. PBO-CSCV crolla da 48,6% a **7,1%**
   sulle 12 combinazioni — cambio di categoria statistica. OOS (5 ere,
   335 settimane): Sharpe 1,14 contro 1,00, MaxDD -15,10% contro
   -21,53%. CI 90% [-4,10;+7,84] include ancora lo zero.
3. Valutazione diretta della configurazione FISSA pre-registrata
   (`apex_kelly_class_weight_preregistered_eval.py`, finestra=208,
   frazione=0,25 — scelte PRIMA di guardare questo risultato specifico,
   non ottimizzate a posteriori): isolata la singola regola fissa (non il
   walk-forward a combinazione variabile) e valutata SOLO sul periodo
   mai usato per sceglierla (335 settimane, 2020-04-17 -> 2026-09-11).
   Risultato leggermente più forte del walk-forward: OOS Sharpe **1,19**
   contro 1,00, MaxDD **-15,10%** contro -21,53%, Calmar 1,11 contro
   0,65. CI 90% sulla differenza pareggiata [-3,60;+8,18]pp/anno include
   ancora lo zero, settimane migliori solo 49% — il beneficio viene dalla
   riduzione del drawdown nelle code, non da un vantaggio settimana per
   settimana.

**Verdetto onesto, non trionfalistico**: a differenza di §8.29 (dove
nessuna singola configurazione ha mai invertito segno su 5+ disegni), qui
il CI sulla differenza pareggiata **non esclude mai lo zero** in nessuno
dei 3 controlli. Il PBO basso (7,1%) e il meccanismo economicamente
sensato (non un pattern casuale nei dati) spostano la confidenza da "al
livello del rumore" a "moderata" — ma questo resta un cambio adottato
come **scommessa a favore di probabilità con margine di sicurezza**
(Apex resta comunque long-only, mai a leva — il downside è contenuto
anche se l'edge si rivelasse rumore), non un edge statisticamente provato
in senso stretto.

**Implementazione**: `apex_v2_engine._kelly_class_weights` (nuovo helper,
f*=Σ⁻¹μ su rendimenti trailing delle 4 classi) e due nuovi parametri di
`compute_v2_macro_signal` — `kelly_fraction` (default
`V2_KELLY_FRACTION=0.25`) e `kelly_window` (default
`V2_KELLY_MU_SIGMA_WINDOW=208` settimane). **Fallback silenzioso e
completo** al peso nominale fisso (`base_weight_per_class`, comportamento
pre-Kelly, invariato) se `kelly_fraction=0.0`, o se lo storico disponibile
è insufficiente per una qualunque classe (es. Crypto nei primi ~4 anni
dopo il lancio), o se Σ è singolare — mai un risultato instabile o
parziale. `backend.py` estende il fetch storico dei 4 ticker macro (+
EUR/USD) da 2 a 5 anni (`period='5y'`, margine oltre le 208 settimane
richieste) per supportare la finestra di stima; nessun'altra chiamata di
fetch tocca questo cambio (basket azionario/sector-map restano a 2 anni,
non serve loro più storico).

**Non ancora testato** (gap dichiarato): un campione con vera
significatività statistica richiederebbe più decenni di storico
indipendente per le 4 classi (in particolare Crypto, che limita
strutturalmente ogni finestra comune a dal 2014 in poi) — non disponibile
### 8.31 Trend-Filtered Low-Beta (Filtro SMA40 sulla selezione BAB) — adottato in produzione

**Decisione esplicita dell'utente**, dopo audit empirico di falsificazione su 10 varianti di selezione titoli condotto sull'intero dataset S&P 500 point-in-time (2012-2026, 638 titoli storici reali, script `research/test_apex_equity_selection_alternatives.py`).

**Razionale quantitativo**:
Il limite noto del Betting-Against-Beta puro (§8.29) è che tende ad acquistare anche titoli difensivi o utilities in declino secolare (*value traps* o aziende strutturalmente compromesse che hanno beta basso solo perché stagnanti).
Applicando un filtro di trend assoluto prima dell'ordinamento per beta (`Price > SMA(40)`), si mantengono intatti la bassa correlazione, il basso beta e la bassa volatilità di BAB, ma si depura il paniere dai titoli ribassisti.

**Risultati dell'audit comparativo (2012-2026, portafoglio completo netto di tasse italiane 26% e costi)**:
- **CAGR Netto Portafoglio**: da 16.95% a **18.70% (+1.76 pp)**
- **Sharpe Ratio Netto**: da 1.14 a **1.25**
- **Max Drawdown Netto**: da -16.53% a **-16.42%**
- **Calmar Ratio**: da 1.03 a **1.14**
- **Sleeve Azionaria Standalone CAGR**: da 6.63% a **13.80% (+7.17 pp)**
- **Sleeve Standalone Sharpe**: da 0.47 a **0.93**
- **Sleeve Standalone MaxDD**: da -36.21% a **-29.42%**

**Falsificazione dello stop-loss individuale su azioni**:
Testato esplicitamente sia su Momentum sia su Trend Low-Beta. A differenza delle Altcoin (dove la forte asimmetria positiva rende vitale tagliare le perdite a 2.5x ATR), sulle azioni S&P 500 lo stop loss individuale genera *whipsaw* su correzioni fisiologiche, riducendo il CAGR da 18.68% a 18.40% (stop ATR) e 17.64% (uscita sotto SMA40). In Apex il rischio sistemico azionario è già controllato dal segnale macro su SPY; nessuno stop loss micro è applicato alle singole posizioni.

**Implementazione**:
- Costante `V2_EQUITY_TREND_MA_WEEKS = 40` in `apex_v2_engine.py`.
- Parametro opzionale `trend_ma_weeks: Optional[int] = V2_EQUITY_TREND_MA_WEEKS` in `select_low_beta_basket`.
- **Fallback difensivo di saturazione**: se meno di 15 titoli soddisfano il filtro di trend (es. in mercati orso ampi), il paniere viene automaticamente completato attingendo dai migliori titoli a beta più basso del pool generale, garantendo la cardinalità del basket a 15 posizioni.

### 8.32 Crypto Frontier Venture — rotazione altcoin reintrodotta in produzione (nota di audit indipendente, non decisione di questa sessione)

**Nota di allineamento documentale**: una rotazione verso altcoin per la classe Crypto
è stata reintrodotta in produzione da lavoro esterno a questa sessione, con un disegno
**diverso** da quello testato e respinto in v1/v2 (§1/§5 sopra, decisione originale
basata su selezione per momentum): il motore attuale, "Crypto Frontier Venture", usa
un regime dual Bitcoin Core / Altseason Satellite — breakout Donchian 30gg con gate di
ampiezza/forza relativa per abilitare la rotazione, fino a 7 slot altcoin, stop ATR
2.5x/circuit breaker -50%/time-stop 21gg/free-ride +125%. Spec completa in
`CRYPTO_VENTURE_SPEC.md`, motore in `crypto_frontier_venture_engine.py`, integrato
nella pipeline giornaliera di `backend.py`. §1/§5 sopra sono stati aggiornati di
conseguenza; restavano disallineati (ancora "nessuna rotazione verso altcoin") fino a
questo audit.

**Bug trovati e corretti durante l'audit indipendente di questa sessione** (non presenti
nella versione originale con cui il motore è stato introdotto): cost-basis calcolato
male dopo una vendita parziale Free-Ride (trasformava perdite reali successive in falsi
guadagni tassabili), esecuzione same-bar (lookahead) sulla rotazione Bitcoin Core,
default fail-open su dati BTC mancanti nel valutatore giornaliero live, oltre a 4 bug di
gestione dati mancanti (NaN) che potevano produrre drawdown fantasma, ordini di stop
persi silenziosamente, o disattivare selettivamente il circuit breaker di emergenza —
vedi storia git di `crypto_frontier_venture_engine.py` per il dettaglio completo di
ciascun fix e il relativo test di regressione. Impatto netto-tasse italiane del fix
sul cost-basis, verificato su dati di mercato reali (Yahoo Finance, 2018-2026, non
sintetici, stesso dataset pre/post-fix): CAGR netto **+4.3pp**, Sharpe netto **+0.10**
rispetto al codice con il bug (`validation_suite/comparative_studies/
crypto_engine_verification_run.py`).

**Non ancora verificabile in modo indipendente da questo repository**: le cifre
headline di `CRYPTO_VENTURE_SPEC.md` (CAGR/Sharpe/MaxDD lordi e netti sull'intero
storico dichiarato 2018-2026, claim di "eliminazione totale survivorship bias crypto
su 118 asset") si basano su una cache OHLCV giornaliera
(`research/crypto_ohlcv_extended_cache/`) che non è presente nel repository — né in
working tree né nella storia git — in violazione della regola di persistere sempre i
dati riutilizzabili. La metodologia dichiarata (universo punto-nel-tempo via snapshot
trimestrali CMC, uscite meccaniche invece di un proxy di delisting per i token che
falliscono) è solida sulla carta, e ogni dato di mercato effettivamente presente e
verificabile nel repository (prezzo BTC, oro, tasso T-bill USA) ha superato controlli
puntuali di plausibilità storica — ma senza quella cache le cifre headline restano
**non riproducibili**, non solo non ancora riprodotte.

---

## 9. Differenze dal motore v1 (cosa cambia per l'utente)

| Aspetto | v1 (attuale) | v2 (questo documento) |
|---|---|---|
| Segnale macro | RSP/SPY/BTC/GC=F/IEF vs MA40w, cascata fissa | SPY/IEF/GLD/BTC-USD vs MA40w, isteresi ±2%, indipendenti per classe |
| Scala esposizione | Nessuna — 100% del peso allocato se il segnale è positivo | Vol-targeting di portafoglio al 13% — riduce l'esposizione quando il rischio realizzato sale |
| Selezione azionaria | Top-20 per momentum (ROC/ATR), Darvas-style | Top-15 per **basso beta (vs SPY)**, tra titoli point-in-time eligible — §8.29 |
| Rotazione azionaria | Mensile, intera composizione | Trimestrale la composizione, mensile solo la taglia |
| Stop-loss per posizione | Trailing ATR × 3, aggiornato ogni venerdì | Nessuno — uscita solo per rotazione o disattivazione classe |
| Crypto | BTC + fino a 2 altcoin (Top-3 per momentum) | Solo BTC-USD, nessuna rotazione |
| Cap per asset class | Percentuali fisse (70/15/10/resto) | Nessun cap fisso — il peso è determinato dal segnale + vol-target |

**Migrazione dal portafoglio attuale:** le 23 posizioni aperte e i pesi del motore v1
non sono compatibili one-to-one con il disegno v2 (basket diverso, nessuno
stop-loss). Serve una decisione esplicita su come gestire la transizione — non
implicita nel codice.

---

## 10. TODO — proposte UI/UX e ricerca strategia

Aggiornato 2026-08-28. Tutti i punti "[UX]" e la correzione "[Correttezza]"
sono stati **implementati** nella stessa sessione in cui erano stati
proposti (vedi §11 per il dettaglio delle modifiche). Resta aperto solo il
punto di ricerca strategica.

1. ~~**[Correttezza] Etichetta "Rendimento Netto" fuorviante.**~~ **FATTO** —
   vedi §11.
2. ~~**[Ricerca strategia] Universo azionario europeo aggiuntivo.**~~
   **FATTO E SCARTATO** — vedi §8.18: nessun beneficio, bocciatura netta
   su TRAIN e TEST, più eventi tassabili, universo non point-in-time.
   Testo originale della proposta, per riferimento:
   Testare se un basket low-vol europeo (stesso disegno di quello USA,
   rotazione trimestrale) migliora Sharpe/alpha. L'ipotesi è che il
   beneficio non stia tanto nella diversificazione di stock-picking (basket
   low-vol EU/USA storicamente correlati ~0.8+) quanto nella possibilità che
   il **segnale di timing per regione diverga** (es. EU "spenta" mentre USA
   è "accesa" o viceversa — 2022 crisi energetica EU, 2011 crisi debito
   sovrano EU). Fiscalmente neutro (azioni EU singole restano "redditi
   diversi" come quelle USA). Costo: raddoppia il sourcing dati
   (fondamentali/settori EU più difficili da reperire gratis via Yahoo) e
   consuma un altro test del "budget di prove" anti-overfitting.
   Aspettativa realistica: miglioramento modesto, non trasformativo, perché
   la decorrelazione principale la fa già l'overlay multi-asset
   (SPY/IEF/GLD/BTC). Da validare con un backtest dedicato prima di
   decidere se implementare.
3. ~~**[UX] Callout azioni fuori dalle tab.**~~ **FATTO** — vedi §11.
4. ~~**[UX] Capitale/valuta non persistenti.**~~ **FATTO** — vedi §11.
5. ~~**[UX] Radar isolato in tab separata.**~~ **FATTO** — vedi §11.
6. ~~**[UX] Tabelle Azioni/Crypto troppo dense.**~~ **FATTO** — vedi §11.
7. ~~**[UX] Card macro-engine ridondanti.**~~ **FATTO** — vedi §11.
8. ~~**[UX] Copia ordini manuale.**~~ **FATTO** — vedi §11.
9. ~~**[Nice-to-have] CAGR mancante.**~~ **FATTO** — vedi §11.
10. ~~**[Ricerca strategia] Cap di peso per classe, evidence-based.**~~
    **FATTO — 25% confermato come valore corretto.** Vedi §8.17: il 25%
    non è un default arbitrario ma l'unico valore che garantisce
    strutturalmente zero leva con 4 classi (100%/4). Un cap uniforme più
    alto (35%) inizialmente sembrava migliore anche dopo walk-forward, ma
    la verifica avversariale ha trovato e confermato empiricamente una
    leva non dichiarata (fino al 105% di esposizione aggregata) — lo
    stesso tipo di artefatto già visto col basket crypto, stavolta dovuto
    a un limite mancante sull'esposizione aggregata, non a overfitting sul
    campione. I cap differenziati per classe (a priori) e quello da
    budget di rischio analitico peggiorano entrambi. Nessun cambiamento
    di produzione — resta il 25% attuale.
11. **[Ricerca strategia — APERTO] Spingere CAGR/alpha tenendo il rischio
    sotto controllo — due direzioni, non ancora testate.** Discusso con
    l'utente dopo il test di falsificazione a ingresso casuale (§8.16-bis
    se aggiunto, altrimenti vedi la sezione più recente su questo test):
    dato che il meccanismo di timing specifico non ha ancora un vantaggio
    statisticamente certo sopra un'alternativa casuale, spingere più forte
    sul segnale attuale (es. pesare le posizioni per "convinzione" del
    segnale) rischia di amplificare rumore, non edge. Due strade
    alternative, da validare separatamente con lo stesso standard
    walk-forward di tutto questo documento prima di considerare
    l'adozione:
    - ~~**Target di vol-targeting più alto.**~~ **FATTO — 13% confermato
      già vicino all'ottimo.** Vedi §8.19: walk-forward su 10-35%, nessun
      artefatto di leva (verificato), curva rischio/rendimento genuina con
      un vero picco di Calmar a 22% poi in calo. 13% resta la scelta
      raccomandata; salire verso 22-27% è un'opzione legittima ma è una
      scelta di rischio esplicita dell'utente (più CAGR, Sharpe/Calmar
      peggiori, MaxDD fino al 16-20%), non un miglioramento automatico.
    - **Fonte di segnale genuinamente nuova e non correlata** (non
      un'altra variante di trend-following su un altro asset — commodity,
      REIT, crypto allargata sono già state provate e scartate in questo
      documento): un fattore di tipo diverso (carry, mean-reversion,
      qualità) da combinare in ensemble col trend attuale. Percorso più
      promettente per più alpha senza solo più rischio, ma un progetto di
      ricerca serio, non un ritocco di parametro — nessuna analisi ancora
      iniziata.
12. ~~**[Ricerca strategia] Validare fuori campione il punto
    cap=35%/vol-target=22%.**~~ **FATTO — confermato, plateau genuino.**
    Vedi §8.25: regge su TEST (CAGR 22,89% contro 15,46%, Calmar migliora
    a 1,99 contro 1,76, costo reale ma modesto: Sharpe -0,06, MaxDD
    +2,7pp), e confermato non essere un punto isolato fortunato (l'intero
    vicinato cap 30-50%/vol-target 18-27% migliora il Calmar rispetto al
    baseline).
13. ~~**[Decisione dell'utente] Scegliere tra Percorso A e Percorso B per
    un'eventuale "Apex v2.5".**~~ **DECISO E IMPLEMENTATO — Percorso B.**
    Vedi §8.28: dato l'obiettivo dichiarato di Apex come generatore di
    alpha, adottato il cap piatto 50%/vol-target 22% (più CAGR/Calmar,
    drawdown massimo più alto) invece del Percorso A (nessun costo ma
    guadagno più piccolo). Trovato e corretto un bug di leva potenziale
    prima del deploy (limite di rinormalizzazione ora strutturale in
    `compute_v2_macro_signal` per qualunque valore di base_weight/vol-
    target, non solo 25%/13%). Percorso A resta documentato come
    alternativa a costo zero, non implementata, se in futuro si volesse
    un profilo più conservativo.

## 11. Implementazione revisione UI/UX (2026-08-28)

Implementati tutti gli 8 punti UI/UX di §10 in `app.py` (il punto 2, ricerca
di strategia, resta escluso di proposito — non è una modifica UI):

- **Etichetta corretta**: la card KPI in Tab Metriche ora si chiama
  "Rendimento Lordo" e riporta in sottotitolo una stima netto-teorica
  (26% solo sulla quota di guadagno, se realizzato oggi — stima
  semplificata, non modella il riporto perdite a 4 anni di §8.9).
- **Callout ribilanciamento** spostato sopra le tab (visibile sempre) e reso
  copiabile con `st.code(...)` (icona copia nativa Streamlit, nessun
  componente custom).
- **Capitale/valuta persistenti** via `st.query_params` — sopravvivono al
  reload della pagina (URL bookmarkabile).
- **Radar** non è più una tab separata: è un expander collassato in fondo
  al Tab Portafoglio (" Radar Rotazione — basket in arrivo"). Le tab sono
  ora 3 (Portafoglio, Metriche, Guida) invece di 4.
- **Tabelle Azioni/Crypto**: vista compatta di default (Titolo, Peso %,
  Rendimento %, Valore) con toggle " Mostra dettagli esecuzione" per le
  colonne di dettaglio (Quote, Data Ingresso, prezzi ingresso/uscita) —
  nessuna colonna è stata eliminata, solo nascosta dietro un controllo.
- **Card macro-engine**: le 5 card bordate sostituite da una "pill bar"
  compatta; l'informazione "attiva dal ..." è stata spostata nel tooltip
  (`title=`) di ogni pill. **Rivisto in §12: un tooltip via `title=` non è
  raggiungibile su dispositivi touch (niente hover) — per chi usa la
  dashboard da mobile l'informazione è di fatto persa, non solo
  nascosta.** Correzione proposta in §12.1.
- **CAGR annualizzato** aggiunto come nuova card KPI in Tab Metriche,
  accanto al rendimento cumulato (non lo sostituisce).

**Verifica**: sintassi validata (`py_compile`), rendering testato via
`streamlit.testing.v1.AppTest` in bare mode con `urllib.request.urlopen`
mockato per forzare il fallback ai file JSON locali (stesso pattern usato
nel resto della sessione) — nessuna eccezione su run pulito, 3 tab
rilevate, toggle/expander presenti, `st.code` presente quando
`last_action_log` è popolato (verificato iniettando temporaneamente il
campo in una copia di `portfolio.json`, poi ripristinato il file originale
intatto). La logica di filtro colonne compatta/estesa è stata verificata
anche fuori da Streamlit, direttamente su pandas con le 16 posizioni reali
di `portfolio.json`, per entrambi i rami (compatto ed esteso) — nessun
`KeyError`.

## 12. TODO — seconda ondata (IMPLEMENTATO, vedi §14)

Dalla discussione su come mostrare le 5 classi di asset (Monetario,
Obbligazioni, Azionario, Bitcoin, Oro) dopo la rimozione del basket crypto
multi-asset (v2 usa solo BTC-USD, nessuna rotazione). Ordine di importanza:

1. **[Correzione — regressione] Data "attiva dal" invisibile su mobile.**
   La pill bar di §11 mette la data del segnale (`title=` HTML) in un
   tooltip raggiungibile solo con l'hover del mouse — su touch/mobile non
   esiste hover, quindi l'informazione non è "nascosta ma recuperabile", è
   di fatto irraggiungibile per chi apre la dashboard da telefono. Da
   correggere mostrando la data in modo sempre visibile (es. testo
   compatto dentro la pill, non più solo nel tooltip) invece di affidarsi a
   un'interazione hover-only.
2. **Bitcoin da tabella a card.** La sezione "Crypto in Portafoglio" è oggi
   una tabella con una riga sola (residuo del vecchio basket multi-crypto
   v1) — va convertita in una card come Oro/Obbligazioni/Monetario, dato
   che BTC non ruota mai (nessuna vera "lista" da tabellare).
3. **Parità informativa nelle card asset singoli.** Le card di
   Oro/Obbligazioni/Bitcoin oggi mostrano solo importo e rendimento %/$.
   Vanno arricchite con Peso % esplicito, Data Ingresso (gg) e Prezzo
   Ingresso → Attuale — le stesse informazioni già disponibili per le
   azioni in tabella, così nessuna asset class perde dettaglio rispetto
   alle altre.
4. **Radar: solo Azionario, niente Bitcoin.** Il Radar esiste per mostrare
   candidati di rotazione trimestrale — per Bitcoin non esiste candidacy
   (asset singolo, mai sostituito, solo on/off per segnale macro, già
   coperto da pill bar + card portafoglio). Va tolto dal Radar, che resta
   solo la tabella Azionario (in portafoglio / candidati) — stessa
   tabella oggi duplicata, stesso principio "tabella solo per basket con
   vera rotazione" applicato in modo coerente sia a Portafoglio sia a
   Radar.
5. **Treemap come visual primario in Tab Portafoglio.** `go.Treemap`
   (Plotly, già in uso in app.py — nessuna nuova dipendenza): blocco
   esterno = classe di asset, dimensione = peso, colore = rendimento
   (verde/rosso); il blocco Azionario si apre mostrando i singoli titoli
   del basket con la stessa logica dimensione/colore. Preferito a un
   grafico a torta perché mostra allocazione E performance insieme (la
   torta mostra solo l'allocazione statica). Da posizionare in cima al Tab
   Portafoglio come vista d'insieme, con card/tabella sotto per il
   dettaglio numerico esatto.
6. **Cockpit: anello di progresso + durata segnale.** Ogni pill della
   macro-engine status bar guadagna un anello di progresso attorno
   all'icona (riempimento = peso % della classe, colore = stato); la data
   "attivo dal ..." diventa testo sempre visibile (non più solo tooltip,
   corregge il punto 1). Opzionale: una barra di durata sottile sotto la
   pill (scala 0-26 settimane) per un colpo d'occhio su "flip fresco vs
   stato consolidato".
7. **Metriche: grafico underwater (drawdown nel tempo).** Il Max Drawdown
   oggi è solo un numero in una card KPI — aggiungere un'area rossa sotto
   la curva equity principale che mostra lo scostamento % dal massimo
   storico nel tempo (standard nei tearsheet istituzionali): quando è
   successo, quanto in profondità, quanto per recuperare. Opzionale/da
   valutare: sostituire le candele giapponesi settimanali della curva
   equity con un'area/linea (più convenzionale per un NAV multi-asset
   ribilanciato, le candele sono più adatte a uno strumento tradabile con
   OHLC reale).

## 13. Direzione visiva istituzionale ("Instrument Panel") — proposta (IMPLEMENTATA, vedi §14)

Valutazione richiesta esplicitamente dall'utente: la UI attuale, per quanto
già rivista per leanness (§10-§12), ha ancora una "veste grafica" da app
fintech consumer, non da terminale istituzionale. Cinque problemi concreti,
individuabili nel codice attuale di `app.py`:

1. **Emoji come iconografia funzionale.** Icone informali compaiono
   ovunque — su ogni card, ogni intestazione, ogni badge. È il singolo
   segnale più forte che allontana il prodotto da un terminale
   istituzionale (Bloomberg, FactSet, Addepar, strumenti interni hedge
   fund non usano MAI emoji come iconografia): comunicano "app consumer
   amichevole", non "strumento professionale".
2. **Colore usato per decorare, non per significare.** Ogni asset class ha
   oggi un proprio colore identitario fisso (Azioni verde/rosso per stato,
   Obbligazioni viola, Oro ambra, Monetario blu) — il colore identifica la
   *categoria* invece di essere riservato al *significato* (positivo/
   negativo, attivo/attenzione). Un terminale istituzionale usa quasi
   sempre una palette neutra (grafite/carbone) con un solo accento di
   marca, e riserva verde/rosso esclusivamente al segno del P&L.
3. **Chrome eccessivo — box dentro box.** Praticamente ogni elemento (pill
   macro, card asset, card KPI, mini-stat, box disclaimer) è un riquadro
   con bordo + ombra + angoli arrotondati proprio. Impilati, creano
   affaticamento visivo anche quando i contenuti sono già leggibili — va
   contro l'obiettivo "basso carico mentale" già perseguito in §10.
4. **Ridondanza di stato.** Un singolo stato (es. "classe attiva") viene
   comunicato tre volte insieme: pallino verde + bordo verde + badge
   testuale " ATTIVO". Un solo segnale, ben scelto, basta.
5. **Buona base tipografica da preservare.** La coppia Inter/JetBrains Mono
   con tabular-nums per le cifre è già corretta e coerente con lo standard
   istituzionale — nessuna modifica necessaria qui, va solo sfruttata
   meglio (più aria intorno ai numeri-chiave, gerarchia di peso più
   marcata).

**Proposta di direzione — "Instrument Panel":**

- **Palette**: base quasi monocromatica (grafite/carbone, leggero bias
  freddo) + un solo accento di marca riservato a elementi interattivi/di
  brand (tab attiva, link); verde/rosso riservati ESCLUSIVAMENTE al segno
  del P&L, mai per identificare una categoria. Le classi di asset si
  distinguono per etichetta + posizione, non per un colore-bordo dedicato
  a testa.
- **Iconografia**: sostituire le emoji con un piccolo set di glifi lineari
  minimali (SVG inline, nessuna nuova dipendenza) solo dove l'icona aiuta
  davvero la scansione (le 5 classi nel cockpit); ovunque altro (card KPI,
  intestazioni tabella, badge) l'etichetta tipografica sostituisce
  l'icona — molti terminali istituzionali (Bloomberg, FactSet, Addepar)
  non usano icone decorative nelle tabelle/card dati, l'etichetta stessa
  è sufficiente.
- **Chrome**: passare da "ogni elemento è una card con bordo+ombra" a
  sezioni piatte separate da hairline (1px) e spazio bianco; riservare il
  trattamento a card solo al raggruppamento più esterno (es. l'intera riga
  KPI come un'unica striscia con divisori interni, non 6 box separati con
  ombra propria).
- **Ridondanza**: un solo segnale di stato per fatto (colore O etichetta,
  non entrambi più un pallino) — libera spazio e riduce il rumore.
- **Grafici**: disciplina data-ink (Tufte) — griglie sottili o assenti,
  legenda solo se non ridondante, palette desaturata per il treemap
  (niente colori neon), linea benchmark grigio tratteggiato quieto contro
  un solo accento per la curva strategia (schema già vicino a questo
  nell'equity chart attuale, da estendere a treemap e underwater chart).

Questa direzione non sostituisce i contenuti/le informazioni proposte in
§10-§12 (treemap, card arricchite, anello di progresso, underwater chart):
li reinterpreta nel nuovo linguaggio visivo — es. l'anello di progresso del
punto 12.6 va colorato secondo la nuova regola (verde/rosso solo per
P&L, non un colore identitario per classe), le card diventano più piatte,
le emoji nei loro contenuti vanno sostituite dai glifi lineari.

## 14. Implementazione — ondata 2 + direzione visiva istituzionale (2026-08-28)

`app.py` riscritto per intero secondo §12 e §13. Scelte concrete:

- **Design tokens centralizzati** in cima al file: `POS`/`NEG` (verde/rosso,
  usati SOLO per il segno del P&L), `ACCENT` (blu, solo elementi
  interattivi/di marca), `SURFACE`/`BORDER` (superficie e bordo neutri
  unici, riusati ovunque al posto dei colori per-categoria). Helper
  riutilizzabili: `flat_card()`, `monogram()`, `ring_svg()`.
- **Emoji rimosse** da ogni elemento funzionale (header, cockpit, card,
  tabelle, KPI, Guida). Le uniche eccezioni: il colore di marca reale di
  Telegram sul link esterno (#0088cc, non è un'emoji ma un colore di
  marca legittimo di terze parti) e la favicon di fallback del browser
  (`st.set_page_config(page_icon=...)`, fuori dalla superficie applicativa).
- **Iconografia sostituita da monogrammi tipografici**: EQ (Azioni), ₿
  (Bitcoin — carattere Unicode reale, non emoji), AU (Oro, simbolo
  chimico), FI (Obbligazioni), $ (Monetario), AE (logo di fallback). Nessuna
  nuova dipendenza, nessun set di icone SVG da mantenere.
- **Cockpit**: pill sostituite da anelli di progresso (`ring_svg`) — il
  riempimento è il peso %, il colore è lo stato (verde=attiva, grigio
  neutro=in pausa — **non rosso**: una classe in pausa è il sistema che
  evita correttamente un downtrend, non una notizia negativa, quindi il
  rosso resta riservato esclusivamente a P&L negativo reale). La data
  "attiva dal ..." è ora testo sempre visibile, non più solo in tooltip
  (corregge la regressione di §12.1).
- **Bitcoin**: da tabella a card (`instrument_card`), arricchita con
  Peso %, Data Ingresso, Prezzo Ingresso → Attuale — stessa funzione
  riusata anche per Oro e Obbligazioni, garantendo parità informativa
  reale (stesso codice, non solo stesso aspetto).
- **Radar**: ridotto alla sola tabella Azionario. Bitcoin rimosso (nessuna
  candidacy di rotazione per un asset singolo). Badge grafici sostituiti da
  una colonna "Stato" testuale (NUOVO in accento blu, altrimenti vuota) —
  un solo segnale per fatto invece di pallino+bordo+badge ridondanti.
- **Treemap** in cima al Tab Portafoglio (`go.Treemap`): dimensione = peso
  di strategia (indipendente dal capitale inserito, quindi visibile prima
  ancora di quel campo), colore = rendimento su scala rosso-grigio-verde
  desaturata (`#7F1D1D`/`#374151`/`#065F46`, non i colori neon di default
  di Plotly), drill-down nativo sul basket azionario.
- **Curva equity**: da candela giapponese settimanale ad area/linea
  (decisione presa in sede di implementazione, era segnata come
  "opzionale/da valutare" in §12.7) — una candela OHLC comunica un range
  intra-periodo che per un NAV multi-asset ribilanciato è sintetico, non
  un vero prezzo tradabile; area/linea è lo standard nei tearsheet
  istituzionali ed è più leggibile a confronto con il benchmark.
- **Underwater chart** (drawdown nel tempo) aggiunto sotto la curva
  equity, risoluzione giornaliera (non settimanale, per non attenuare la
  vera profondità intra-settimanale del drawdown) filtrata sullo stesso
  intervallo del periodo selezionato.
- **KPI cards**: superficie neutra uniforme per tutte e 6 (era: bordo
  colorato diverso per ciascuna, puramente decorativo). Rimossi i badge
  " POSITIVO"/" NEGATIVO" su Rendimento Lordo e CAGR perché
  ridondanti col colore già presente sul valore; mantenuti i badge
  qualitativi (ECCELLENTE/STABILE, PROTETTO/ATTENZIONE, ecc.) perché
  aggiungono un giudizio soglia, non ripetono il segno.
- **Guida**: card uniformate alla stessa superficie neutra, badge
  per-classe (era colore diverso per categoria) ora un unico grigio
  neutro con testo maiuscolo.

**Verifica**: `py_compile` pulito; `streamlit.testing.v1.AppTest` in bare
mode (stesso mock di `urllib.request.urlopen` usato nel resto della
sessione) eseguito in tre scenari — (1) dati reali di produzione (16
azioni, Oro/Obbligazioni/Bitcoin in pausa — esercita i rami "non
allocato" delle card e l'assenza dei relativi nodi nel treemap), (2) uno
scenario sintetico con Oro/Obbligazioni/Bitcoin iniettati attivi in copie
temporanee di `portfolio.json`/`apex_data.json` (poi ripristinati e
verificati byte-identici all'originale) per esercitare i rami "attivo"
delle card e del treemap, (3) `last_action_log` popolato per verificare
`st.code` — nessuna eccezione in nessuno dei tre scenari. Suite
`test_backend.py`/`test_apex_v2_engine.py` rieseguita: 21/21 verdi (non
toccata da questa modifica, solo verifica di non regressione). La
logica di filtro colonne compatta/estesa della tabella Azionario è stata
inoltre validata direttamente su pandas con i dati reali di
`portfolio.json`, per entrambi i rami — nessun `KeyError`.

## 15. Due bug di leggibilità in §14 — corretti (2026-08-28)

Segnalati dall'utente osservando la dashboard reale (dati live del giorno:
Azioni 19.29% attiva, Bitcoin 19.29% attivo, Monetario 61.41%, Oro e
Obbligazioni 0% in pausa).

**1. Anello del cockpit — verde invisibile.** Il riempimento dell'anello era
proporzionale al peso % (via `stroke-dasharray`/`stroke-dashoffset`). Con un
peso del 19% l'arco verde copriva solo ~19% della circonferenza — troppo
sottile su un anello da 30px per essere notato a colpo d'occhio,
specialmente su sfondo scuro. La dimostrazione confermava il calcolo
corretto (`stroke-dashoffset` giusto, colore `#10B981` giusto), ma il
risultato percettivo falliva l'unico scopo del cockpit: far vedere subito
se una classe è attiva. **Corretto**: `ring_svg()` ora disegna sempre un
cerchio intero (nessun `stroke-dasharray`), il colore da solo è il segnale
di stato — il peso % resta leggibile, ma come cifra accanto all'anello, non
codificato nel disegno. Rimossa anche la dipendenza da `math` (non più
necessaria).

**2. Treemap — "nessun dato su Azioni", "0% su Bitcoin".** Due problemi
distinti, stessa causa: il treemap aveva un drill-down per singolo titolo
(`AZ::<ticker>`, 15 figli sotto il nodo Azionario), e mostrava solo il
rendimento % come testo di ogni riquadro (mai il peso %). Con Azionario e
Bitcoin allo stesso peso complessivo (19.29% ciascuno) ma Azionario diviso
in 15 sotto-celle da ~1.3% l'una, quelle sotto-celle erano troppo piccole
per mostrare testo leggibile — Plotly nasconde automaticamente le etichette
che non entrano nel riquadro, quindi il blocco Azionario appariva vuoto.
Bitcoin, appena entrato in portafoglio con `entry_price == current_price`,
mostrava "+0.00%" (il suo rendimento, correttamente zero) ma essendo
l'unico numero visibile nel riquadro poteva essere letto come "0% di
peso" invece che "0% di rendimento". **Corretto**: rimosso il drill-down
per titolo (il dettaglio per titolo è già nella tabella Azionario subito
sotto, non serve duplicarlo in un treemap troppo affollato per mostrarlo
bene); ogni riquadro ora mostra esplicitamente "peso% · rendimento%"
(es. "19.3% · +0.00%"), eliminando l'ambiguità.

Verificato con `py_compile`, `AppTest` sui dati reali di produzione, e
ispezione diretta dell'HTML/dati generati (SVG dell'anello, valori/testi
del treemap) per i valori attuali (Azioni 19.29%, Bitcoin 19.29%,
Monetario 61.41%). 21/21 test engine invariati. Aggiornato anche l'artifact
di spiegazione del cockpit pubblicato in chat, che nel frattempo usava
`stroke="var(--pos)"` dentro un attributo SVG — non un bug della dashboard
reale (che usa colori esadecimali letterali, non variabili CSS), ma un
rischio di affidabilità cross-browser evitabile, sistemato per coerenza.

## 16. Audit completo testi + coerenza dati col motore reale (2026-08-28)

Su richiesta esplicita dell'utente: rilettura di ogni stringa visibile in
`app.py` verificata contro il comportamento REALE di `backend.py` e
`apex_v2_engine.py` (non contro quello che si presumeva fosse), più
eliminazione di ridondanze e testo obsoleto.

**Errori fattuali trovati e corretti (i più rilevanti):**

1. **Cadenza operativa completamente sbagliata in Guida.** Il testo
   descriveva un "controllo settimanale" con aggiornamento di "livelli di
   protezione" (stop-loss) ogni venerdì. Verificato in `backend.py`
   (`is_rebalancing_schedule()`, `should_decide`): non esiste alcun
   controllo settimanale distinto — le uniche decisioni di trading
   avvengono **una volta al mese**, l'ultimo venerdì (`is_rotation`), con
   la rotazione del basket azionario come sottoinsieme di quei giorni
   quando cade anche a fine trimestre. Il resto della settimana (Lun-Ven)
   il motore aggiorna solo prezzi/NAV (`mark_to_market_and_compound_nav`),
   nessun trade. E lo stop-loss per singola posizione **non esiste in v2**
   — la card "Vol-Targeting" nella stessa tab lo dichiarava già
   correttamente ("non esiste uno stop-loss per singola posizione: testato
   esplicitamente e respinto"), quindi il vecchio testo "Regole Operative"
   si contraddiceva con un'altra card della stessa pagina. Riscritto come
   "Cadenza Operativa" con 3 voci verificate contro il codice: giornaliero
   (prezzi/NAV, nessuna decisione), ultimo venerdì del mese (segnale +
   vol-target), ultimo venerdì del trimestre (rotazione basket).
2. **Riferimento a sezione sbagliata**: la card Vol-Targeting rimandava a
   "APEX_V2_SPEC.md §4" (che è in realtà "Selezione del basket azionario")
   invece di §3 ("Vol-targeting di portafoglio"). Corretto.
3. **Descrizione del segnale incompleta**: il testo diceva "media mobile a
   40 settimane" senza menzionare che dal §8.9 il segnale richiede la
   CONFERMA di MA40w **e** MA20w insieme (multi-timeframe, verificato in
   `apex_v2_engine.py` — `V2_SHORT_MA_WEEKS=20`). Corretto.
4. **Cap settore mancante**: `V2_MAX_PER_SECTOR=2` è una regola reale di
   costruzione del basket (mai più di 2 titoli per settore) non
   menzionata da nessuna parte in Guida. Aggiunta alla card "Selezione del
   Basket Azionario".
5. **Data del track record in testo fisso**: "(Feb 2024 – Ago 2026)" era
   una stringa statica nel banner di Tab Metriche — sarebbe rimasta
   scorretta a ogni mese che passa. Ora calcolata dinamicamente dal primo/
   ultimo giorno reale di `equity.json`.
6. **Timestamp di sync in inglese in una UI italiana**: il backend genera
   `"27 Aug 2026, 23:42 (UTC)"` (mese in inglese, locale del server) e
   veniva mostrato cosi' com'era nell'header. Aggiunto
   `format_sync_timestamp_italian()` per convertirlo coerentemente col
   resto della UI ("27 Ago 2026, 23:42 UTC").
7. **"Motore Attivo" era decorazione statica, sempre verde**, senza alcun
   controllo reale dietro. Ora calcolato dall'età del timestamp di sync:
   oltre 4 giorni senza aggiornamento (copre un weekend + un giorno di
   margine) mostra "Ricalcolo in ritardo (Ng)" invece di affermare uno
   stato che nessuno stava verificando.
8. **Testo Telegram e card fallback** ripulite dallo stesso riferimento a
   "livelli di protezione" inesistenti.

**Ridondanze valutate e non rimosse (motivate):** il peso % di ogni classe
compare sia nel cockpit (sopra le tab, sempre visibile) sia nel treemap
(dentro Tab Portafoglio) — non unificato perché il cockpit ha uno scopo
diverso (stato visibile da qualsiasi tab, senza dover entrare in
Portafoglio) rispetto al treemap (composizione + performance quando sei
già in quella tab); è la stessa cifra vista da due schermate diverse, non
un doppione nello stesso schermo. La card "Rendimento Galleggiante"
(aggregato) e le card per singolo asset (dettaglio) restano entrambe per
lo stesso motivo — sintesi vs dettaglio, non lo stesso livello di
informazione ripetuto due volte.

**Codice**: rimossa una chiamata duplicata a `load_equity()` (stessa
funzione invocata due volte nello stesso run di `tab_perf`, innocua per la
cache ma inutile). Sostituito `datetime.datetime.utcnow()` (deprecato) con
l'equivalente timezone-aware.

**Verifica**: `py_compile` pulito, nessun warning di deprecazione residuo,
`AppTest` su dati reali senza eccezioni, timestamp/date-range verificati
con un piccolo script standalone contro `apex_data.json`/`equity.json`
reali (formattazione italiana corretta, 0 giorni di ritardo rilevati
correttamente su dato fresco). 21/21 test engine invariati.

## 17. Anello cockpit ancora invisibile dopo §15 + heatmap per titolo (2026-08-28)

**Anello ancora non visibile.** Dopo la correzione di §15 (cerchio SVG
pieno invece di arco parziale), l'utente ha segnalato che l'anello
continuava a non vedersi. Il markup generato era corretto (verificato
stampando l'HTML: `stroke="#10B981"` su un cerchio completo), ma restava
un SVG con un elemento di testo sovrapposto in posizione assoluta
(`position:absolute; inset:0`) dentro un contenitore `position:relative` —
una struttura più fragile del necessario e più difficile da diagnosticare
senza poter vedere il rendering effettivo. **Sostituito con l'implementazione
più semplice possibile**: un singolo `<div>` con bordo circolare via CSS
(`border-radius:50%; border:3px solid <colore>`), sigla centrata dentro con
flexbox — nessun SVG, nessun overlay assoluto, un solo elemento invece di
due sovrapposti. `ring_svg()` rinominata `ring_badge()` per riflettere che
ora produce l'intera pillola (bordo colorato + sigla), non solo l'anello.
Stesso identico principio (colore = stato, non riempimento = peso%), solo
implementazione più robusta. Aggiornato anche l'artifact di spiegazione in
chat con lo stesso markup, in caso l'utente stesse guardando quello.

**Heatmap per titolo eliminata in §15 — spiegazione e correzione.** In §15
il drill-down per singolo titolo era stato tolto dal treemap principale
perché i 15 titoli, come sotto-celle di un unico riquadro "Azionario"
grande quanto Bitcoin da solo (~19% del portafoglio ciascuno), diventavano
troppo piccoli per un'etichetta leggibile — non un problema di dati, ma di
spazio: 15 fette dentro il 19% dell'area totale sono per forza minuscole.
L'utente ha chiesto di riavere la vista per titolo. **Corretto senza
reintrodurre il bug**: aggiunto un secondo treemap, dedicato, subito sopra
la tabella "Basket Azionario" — le stesse 15 posizioni, ma come UNICO
contenuto del proprio grafico invece che sotto-celle di un riquadro
condiviso con altre 4 classi. Occupando tutta l'area disponibile invece di
un ritaglio, ogni titolo torna leggibile. Il treemap in cima alla pagina
resta a 5 riquadri (una per classe, senza drill-down) per la vista
d'insieme; questo nuovo treemap è il dettaglio, esattamente dove serve
(accanto alla tabella che già mostra gli stessi 15 titoli in forma
numerica).

**Verifica**: `py_compile` pulito, `AppTest` su dati reali (15 posizioni
azionarie) senza eccezioni — esercita sia il nuovo `ring_badge()` sia il
nuovo treemap per titolo. 21/21 test engine invariati.

## 18. Duplicazione reintrodotta dal treemap per titolo — corretta (2026-08-28)

L'utente ha fatto notare, giustamente, che il nuovo treemap per titolo di
§17 ripeteva peso% e rendimento% di ogni riga **esattamente** come la
tabella "Basket Azionario" subito sotto — nella stessa tab, uno sopra
l'altro. Diverso dal caso valutato in §16 (peso% nel cockpit sopra le tab
vs peso% nel treemap dentro Tab Portafoglio: schermate diverse, stesso
numero visto da due punti di vista): qui era la stessa schermata, la
stessa informazione, due volte.

**Corretto in entrambi i treemap** (quello a 5 classi in cima e quello per
titolo): tolto il numero stampato nei riquadri (`textinfo` da
`"label+text"` a `"label"`). I treemap restano un riepilogo puramente
visivo — dimensione = peso, colore = rendimento — senza più stampare la
cifra esatta, che resta comunque disponibile al passaggio del mouse
(`hovertext`) e, sempre visibile senza bisogno di hover, nelle card e
nella tabella sotto. Principio applicato in modo coerente: i treemap
mostrano *dove* guardare, le card/tabelle mostrano *il numero esatto* —
una sola volta ciascuno, non entrambi gli stessi dati stampati due volte.

**Verifica**: `py_compile` pulito, `AppTest` su dati reali senza eccezioni,
21/21 test engine invariati.

## 19. Ristrutturazione su richiesta esplicita dell'utente (2026-08-28)

L'utente ha proposto un'architettura diversa da §15-§18: basket azionario
di nuovo dentro il treemap principale (sfruttando lo zoom nativo, non un
secondo grafico), la maggior parte delle informazioni importanti stampate
direttamente nei riquadri, e un'unica tabella sotto con tutte le posizioni
di tutti gli asset (non più card separate per Monetario/Obbligazioni/Oro/
Bitcoin + tabella a parte per le azioni). Implementato:

- **Treemap unico con gerarchia reale**: Azionario torna ad avere 15 figli
  (`ids`/`parents`), ma con `maxdepth=1` Plotly mostra inizialmente solo il
  livello classi (5 riquadri, nessuna sotto-cella minuscola) — un clic su
  "AZIONARIO" zooma nativamente sui 15 titoli a piena area, con
  `pathbar` per tornare indietro. Nessun secondo treemap separato: risolve
  sia la richiesta di riportare le azioni nel grafico principale sia il
  problema di leggibilità di §15 (lo zoom nativo di Plotly, non provato
  prima, sostituisce la necessità di un grafico dedicato).
- **Numeri di nuovo nei riquadri** ("peso% · rendimento%"): la scelta di
  §18 di toglierli era corretta nel contesto di allora (card+tabella
  duplicavano gli stessi numeri appena sotto), ma con la card sostituite da
  un'unica tabella la duplicazione non si applica più nello stesso modo —
  il treemap torna a essere sia vista d'insieme sia fonte diretta dei
  numeri principali, come richiesto.
- **Tabella "Tutte le posizioni"**: sostituisce le 4 card per asset singolo
  (`instrument_card`/`cash_card`, ora rimosse come codice morto) più la
  vecchia tabella solo-azioni. Righe unificate per Classe (Azionario,
  Bitcoin, Oro, Obbligazioni, Monetario), stesse colonne per tutte tramite
  `na_rep="—"` nello style Pandas per le celle che non si applicano
  (Monetario non ha prezzo di ingresso/uscita né rendimento %, essendo
  liquidità e non una posizione con costo storico). "Valore" e "Rendimento
  ($)" calcolati direttamente dal peso% (`capitale × peso/100 × fx_ratio`)
  invece che da quote×prezzo, cosi' la stessa formula vale per ogni riga
  senza casi speciali. "Quote" resta una colonna solo testuale (dietro il
  toggle dettagli), formattata diversamente per Bitcoin (frazionaria) e
  per tutto il resto (intera).

**Verifica**: somma dei pesi delle righe unificate = 100.0% e somma dei
"Valore ($)" = capitale inserito, controllati con uno script standalone
sui dati reali di `portfolio.json` (16 posizioni). `AppTest` eseguito sia
sui dati reali (azionario+Bitcoin attivi, Oro/Obbligazioni in pausa) sia
su uno scenario sintetico con Oro/Obbligazioni iniettati attivi (poi
ripristinati, verificati byte-identici agli originali) — nessuna
eccezione in nessuno dei due casi. 21/21 test engine invariati.

## 20. Anello proporzionale al vero tetto (25%), rimozione card residue, Radar, uniformità treemap, striscia Metriche (2026-08-28)

Su richiesta esplicita dell'utente, quattro interventi distinti.

**1. Anello del cockpit — riempimento proporzionale al 25% (il vero
tetto), non più un disco pieno/vuoto.** L'utente ha notato Azioni e
Bitcoin entrambi al 19% con l'anello "tutto pieno" e ha chiesto se 19%
fosse un massimo. Verificato in `apex_v2_engine.py`: `base_weight[cls] =
0.25 if is_active` — ogni classe attiva parte da un peso di base uguale
del 25%, poi **tutte** le classi attive vengono scalate dallo stesso
fattore di vol-target (`scale = min(1.0, V2_VOL_TARGET/port_vol)`, mai
sopra 1.0). Quindi **25% è davvero il tetto per classe** (raggiunto solo
quando il fattore di scala è 1.0, cioè quando la volatilità di
portafoglio è già sotto il target senza bisogno di ridurre l'esposizione).
Azioni e Bitcoin erano uguali non per un limite condiviso ma perché
partono dallo stesso 25% base e vengono scalati allo stesso modo. Il
disco ora si riempie con `conic-gradient` in proporzione a `alloc% / 25%`
— un solo elemento div, nessuna sovrapposizione (`ring_badge()`
aggiornata, vedi `V2_MAX_BASE_ALLOC_PCT` in app.py). Percentuale scritta
rimossa dal testo della pill: il numero esatto resta nella tabella
posizioni. Aggiunta anche una frase sul 25% base nella card
"Vol-Targeting" della Guida (mancava del tutto).
**2. Card residue eliminate, informazione spostata nella tabella.** La
card "Rendimento Galleggiante" (P&L aggregato) è stata sostituita da una
riga "TOTALE" in fondo alla tabella "Tutte le posizioni" (Peso=100%,
Rendimento% = P&L aggregato), calcolata dagli stessi dati invece che in
un riquadro separato — riga in grassetto con bordo superiore per
distinguerla. La colonna capitale/valuta non ha più bisogno dello split a
due colonne (`c_inp`/`c_pnl`) dato che non c'è più una card accanto.
**3. Radar rimosso.** Su giudizio esplicito dell'utente ("non ha valore")
— l'intera sezione (basket in arrivo, candidati NUOVO/IN PORTAFOGLIO) è
stata tolta, incluso il codice ora morto (`held_tickers`,
`style_radar_stato`, `df_radar_eq`).
**4. Colori/font del treemap uniformati al resto dell'app.** Il bordo tra
i riquadri usava un nero puro (`rgba(0,0,0,0.35)`) invece del tono
grigio-neutro (`rgba(128,128,128,…)`) usato ovunque altro per i bordi —
cambiato in `rgba(128,128,128,0.35)`, stessa tinta di `BORDER`/`SURFACE`
con opacità più alta per separare riquadri colorati pieni. Font del testo
nei riquadri e della pathbar cambiato da Inter a 'JetBrains Mono' (i
numeri, ovunque nell'app, sono sempre in monospace — i riquadri
mescolavano etichetta+numero nello stesso font Inter). La scala colori
rosso/grigio/verde (`#7F1D1D`/`#374151`/`#065F46`) restava invece già
coerente: sono le stesse tinte usate per gli sfondi dei badge KPI
(ECCELLENTE/ATTENZIONE/ecc.), un sistema a due livelli già esistente
(colori accesi POS/NEG per il testo, tinte scure per gli sfondi pieni con
testo chiaro sopra) — non serviva cambiarle, solo il bordo e il font.
**5. Metriche: 9 card → 1 striscia.** Le 6 card KPI (Rendimento Lordo,
CAGR, Win Rate, Profit Factor, Payoff Ratio, Max Drawdown) e le 3 card
statistiche trade (Miglior/Peggior Trade, Durata Media) erano 9 riquadri
bordati separati — stesso pattern già applicato al cockpit e alla tabella
posizioni: un solo contenitore con divisori verticali interni (`kpi_item()`),
non 9 box ripetuti. Stessi dati, stessa logica di calcolo, badge
qualitativi invariati.

**Verifica**: `py_compile` pulito, `AppTest` su dati reali senza
eccezioni, riga TOTALE verificata a mano su uno script standalone (P&L
aggregato $656.19 / +0.66% su dati reali di `portfolio.json`, coerente
sia calcolato direttamente sia ricavato dalla formula generica peso%→
valore→rendimento$ usata per ogni riga della tabella). 21/21 test engine
invariati.

## 21. Drill-down treemap non funzionante, ordinamento tabella, nuovo cockpit a barre (2026-08-28)

**1. Il clic su "AZIONARIO" non mostrava i 15 titoli.** Lo zoom nativo di
Plotly (`maxdepth=1` + gerarchia `ids`/`parents`) descritto in §19 non si
è comportato in modo affidabile — senza un browser reale da ispezionare
non è stato possibile diagnosticare se il problema fosse `maxdepth`
stesso, un'interazione con `branchvalues`, o altro. **Rimosso interamente**
invece di continuare a tentare varianti non verificabili: il treemap
torna piatto (5 riquadri, nessuna gerarchia, nessun clic necessario) come
in §18, e il dettaglio per titolo vive solo nella tabella sotto. Non
c'è più un secondo grafico separato per i titoli (l'idea di §17): con la
tabella riorganizzata (punto 2) il dettaglio numerico è già lì, un
secondo treemap sarebbe di nuovo la stessa informazione due volte
(esattamente il problema di §18).

**2. Tabella riordinata in modo logico.** Le azioni erano nell'ordine
d'inserimento del dizionario Python (arbitrario). Ora sono ordinate per
Rendimento % decrescente — chi guadagna di più in cima, chi perde di più
in fondo. Non ordinate per peso: essendo un basket equal-weight i pesi
sono quasi identici (~1.3% ciascuno su 15 titoli), un ordinamento per
peso non le distinguerebbe in modo utile. Le classi restano raggruppate
nell'ordine già usato dal cockpit (Azionario, Bitcoin, Oro, Obbligazioni,
Monetario, TOTALE in fondo).

**3. Cockpit: barre orizzontali al posto degli anelli.** Dopo tre
iterazioni sull'anello (arco SVG parziale §15, cerchio SVG pieno §17,
disco CSS con conic-gradient §20) senza mai avere conferma visiva diretta
che rendesse come previsto, sostituito con la costruzione CSS più
elementare possibile: due `<div>` innestati, riempimento espresso solo
come `width` in percentuale — nessun SVG, nessun gradiente, nessuna
sovrapposizione assoluta. Stesso significato di §20 (riempimento =
peso%/25%, il tetto reale per classe attiva), stesso colore (verde=attiva,
grigio=in pausa). Monetario non ha un tetto del 25% (è il residuo, non
una classe con segnale on/off) quindi mostra la percentuale come testo
invece della barra, unico caso in cui il numero resta scritto nel
cockpit.

**Verifica**: `py_compile` pulito, `AppTest` su dati reali e su uno
scenario sintetico con Oro/Obbligazioni iniettati attivi (poi ripristinati,
verificati byte-identici agli originali) — nessuna eccezione in nessuno
dei due casi. 21/21 test engine invariati.

## 22. Restyle completo — "istituzionale + consumer, lean" (2026-08-28)

Su richiesta esplicita dell'utente ("lo stile generale non mi convince"),
`app.py` riscritto per intero applicando una nuova direzione visiva,
prototipata prima come mockup HTML statico (con dati reali del
portafoglio) e approvata dall'utente prima di toccare il codice.

**Palette**: da neutra fredda (grigio-blu, accento `#3B82F6`) a calda
(`SURFACE`/`BORDER` con tinta `rgba(255,247,237,…)`, accento oro tenue
`#C9A44C`). Verde/rosso P&L ammorbiditi (`#3DDC97`/`#F2726A` al posto di
`#10B981`/`#EF4444`) — stesso principio di sempre (colore riservato al
segno), tono meno "neon".

**Tipografia**: aggiunto 'Fraunces' (serif) per i titoli di sezione e
i nomi delle card — mai sui numeri, che restano sempre in JetBrains Mono.
Nuovo helper `section_title()` sostituisce le intestazioni scritte a mano
in ogni sezione (`Tutte le posizioni`, `Registro Operazioni Chiuse`,
`Cadenza Operativa`, `Documentazione Strategica`, i titoli card in Guida).

**Gerarchia — Tab Portafoglio riorganizzata**:
1. **Hero**: un solo numero grande (valore portafoglio + variazione),
   sostituisce la vecchia riga di card/pill di pari peso. Tecnicamente
   deve apparire PRIMA del controllo capitale ma il suo valore dipende da
   quel controllo — risolto con `hero_slot = st.empty()` dichiarato prima,
   riempito a posteriori con `fill_slot()` una volta letto il widget
   (verificato con `AppTest`: il nodo Markdown dell'hero risulta il primo
   figlio della tab, prima del blocco colonne del capitale — l'ordine
   visivo e' quello corretto).
2. **Capitale broker**: input minimale (senza etichetta visibile, senza
   cornice propria) subito sotto l'hero, non piu' una card a parte.
3. **Segnali per classe**: striscia singola con pallino (verde=attiva,
   grigio=in pausa) + nome + percentuale testuale — niente piu' barre di
   riempimento ne' anelli. Dopo tre tentativi di indicatore proporzionale
   (arco SVG §15, cerchio SVG §17, barra CSS §21) senza mai risolvere
   davvero il problema di percezione, la soluzione piu' semplice
   (pallino binario + numero) è risultata anche la piu' robusta. La data
   "attiva dal..." è ora nell'attributo `title` (tooltip) — accettabile
   qui perché è informazione secondaria, non essenziale come lo era il
   peso% (vedi memoria `no-hover-only-tooltips-for-info`: il divieto di
   hover-only vale per informazione essenziale, non per ogni dettaglio).
4. **Allocazione**: barra orizzontale singola colorata per identità di
   classe (non piu' un treemap) — la performance vive nell'hero e nella
   tabella, non ripetuta anche qui.
5. **Posizioni**: stessa tabella unificata di §19-§21, ora con altezza
   fissa (`height=360`, scroll interno nativo di Streamlit) invece di
   mostrare tutte le righe senza limite — stesso obiettivo del "mostra
   tutti" del mockup, ottenuto senza logica di troncamento fatta a mano.

**Tab Metriche**: le 3 metriche piu' importanti (Rendimento, CAGR, Max
Drawdown) promosse a "sub-hero" (numeri grandi), le altre 6 (Win Rate,
Profit Factor, Payoff Ratio, Miglior/Peggior Trade, Durata Media) restano
in una striscia compatta sotto. Grafici equity/drawdown ricolorati (linea
oro invece di blu, coerente con il nuovo accento).

**Tab Guida**: stesso linguaggio (superfici calde, titoli in Fraunces),
contenuto testuale invariato (già corretto in §16). Card Telegram
prominente qui; nell'header resta solo un piccolo chip.

**Cosa NON e' cambiato**: tutta la logica di calcolo (P&L, CAGR, stima
netto fiscale, riporto perdite, cadenza operativa) e tutte le
correzioni fattuali di §16 restano identiche — questo e' stato un
intervento sulla sola presentazione.

**Verifica**: `py_compile` pulito. `AppTest` in quattro scenari — dati
reali di produzione, scenario sintetico con Oro/Obbligazioni attivi e
`last_action_log` popolato (verifica `st.code`), scenario "tutto
liquidità" (0 posizioni, nessuna divisione per zero), e verifica
esplicita dell'ordine degli elementi nell'albero della tab (hero prima
del blocco capitale) — nessuna eccezione in nessuno scenario, dati di
produzione ripristinati byte-identici dopo ogni test sintetico. 21/21 test
engine invariati.

## 23. Audit colori, allineamento a griglia, pulizia grafico (2026-08-28)

**Audit colori**: verificato ogni valore esadecimale/rgba in `app.py`
contro la nuova palette calda di §22 — un'unica incoerenza trovata: il
chip Telegram nell'header usava un blu diverso (`#6FB3D9`) da quello della
card Telegram in Guida (`#0088cc`, il vero blu di brand). Unificati sullo
stesso `#0088cc` in entrambi i punti. Nessun colore residuo della vecchia
palette fredda (`#3B82F6`/`#10B981`/`#EF4444`/`rgba(128,128,128,…)`)
trovato altrove.

**Allineamento a griglia**: "Segnali per classe" e la striscia KPI sotto
il grafico in Metriche usavano `display:flex; flex-wrap:wrap` — le voci
si accodavano in base alla propria larghezza di contenuto, senza
allinearsi in colonne ne' in righe di altezza uniforme. Passate a
`display:grid; grid-template-columns:repeat(auto-fit, minmax(…,1fr))`:
ogni voce occupa ora una colonna di larghezza uguale, allineata sia
orizzontalmente sia verticalmente. Tolti anche i divisori `border-left`
manuali della striscia KPI (il trucco "nessun bordo sulla prima voce"
non reggeva su più righe quando la griglia va a capo) — lo spazio del
`gap` separa le voci in modo piu' robusto.

**Grafico equity**: tolto il titolo "Base 100" dall'asse Y — il badge
"BASE 100 · BACKTEST OUT-OF-SAMPLE" sopra il grafico spiega gia' la
normalizzazione, ripeterlo sull'asse era ridondante.

**Colonne troppo larghe — proposta, non ancora implementata**. "Classe"
(Azionario/Bitcoin/Oro/Obbligazioni/Monetario/TOTALE) e "Stato" (NUOVO)
nella tabella posizioni, "Motivazione" nel registro operazioni chiuse
(valori reali verificati in `backend.py`: " Ribilanciamento mensile
(trim parziale)", " Uscito da basket/classe disattivata", " Migrazione
a v2" — lunghi e con emoji, residuo del formato pensato per i messaggi
Telegram, non per una colonna di tabella). Proposta con mockup:
<https://claude.ai/code/artifact/6188ce86-3cce-4aa6-a262-e92e73aa4afa> —
"Classe" come sigle coerenti col cockpit (AZ/BTC/AU/FI/CASH/TOT), "Stato"
come pallino colorato invece della parola "NUOVO" (il colore porta gia'
il significato), "Motivazione" come singola parola di categoria (le sole
3 motivazioni possibili oggi: Ribilanciamento/Rotazione/Migrazione) —
verificato che `st.dataframe` non supporta HTML/tooltip nelle celle,
quindi la versione accorciata deve restare leggibile da sola, non un
riassunto recuperabile altrove al passaggio del mouse.

**Verifica**: `py_compile` pulito, `AppTest` su dati reali senza
eccezioni, 21/21 test engine invariati.

## 24. Colore rosso/oro, etichetta backtest/live, range Y del grafico, colonne tabelle (2026-08-28)

**1. Rosso troppo vicino all'oro.** Calcolato lo spazio colore (HSL) di
`NEG` e `ACCENT`: 38 gradi di distanza sulla ruota cromatica (contro i 112
tra verde e oro) — troppo vicini per una distinzione istantanea,
specialmente per chi ha difficolta' nella percezione del rosso. `NEG`
spostato da `#F2726A` a `#EC657B` (rosa-corallo, stessa luminosita' e
contrasto, ma 52 gradi da `ACCENT` invece di 38). Aggiornati anche i
derivati (`BADGE_NEG_BG`, fillcolor del grafico drawdown, bordo del box
legale) per restare coerenti con la nuova tinta.

**2. Etichetta "backtest" onesta nel tempo.** Il banner diceva sempre
"BACKTEST OUT-OF-SAMPLE", ma da quando il motore gira in produzione ogni
notte una parte crescente della curva equity è forward-tracking REALE, non
simulazione. **Corretto alla fonte**: `backend.py::update_equity_curve`
ora marca `"live": True` su ogni voce che scrive lei stessa (le uniche
scritture di produzione — `generate_v2_track_record.py`, il replay
storico offline, scrive le sue voci direttamente e non porta mai questo
campo). `app.py` cerca la prima data marcata `live`: se non ce n'è
ancora nessuna (stato attuale: l'ultima rigenerazione di §8.6/§8.9 non è
ancora stata seguita da un run notturno reale) il banner resta
"SIMULAZIONE... BACKTEST OUT-OF-SAMPLE" — corretto, perché ad oggi è
ancora vero al 100%; da quando compare la prima voce `live`, diventa
"SIMULAZIONE STORICA + FORWARD-TRACKING DAL VIVO" con la data esatta del
passaggio. Nuovo test `test_update_equity_curve_marks_new_entries_as_live`
in `test_backend.py` (22/22 totali). Verificato anche via `AppTest`
iniettando una voce `live` sintetica in una copia di `equity.json` (poi
ripristinato, verificato byte-identico) — banner cambia correttamente.

**3. Linea NAV/benchmark schiacciate in alto nel grafico.** La curva
strategia usa `fill='tozeroy'`, che tirava l'autorange dell'asse Y fino a
0 anche quando i valori reali stavano tutti tra 90 e 140 — le linee
finivano compresse nel 30% superiore del grafico. Corretto calcolando un
range Y esplicito dai valori minimi/massimi effettivamente disegnati
(strategia + benchmark insieme), con l'8% di margine sopra e sotto,
invece di affidarsi all'autorange di Plotly.

**4. Colonne "Classe"/"Stato"/"Motivazione" — proposta confermata e
implementata.** "Classe" ora usa le sigle del cockpit (AZ/BTC/AU/FI/CASH/
TOT) invece dei nomi per esteso. "Stato" mostra un pallino colorato (●)
invece della parola "NUOVO" — il colore porta gia' il significato.
"Motivazione" nel registro operazioni chiuse mappa le 3 motivazioni reali
generate da `backend.py` (verificate nei dati live: solo
"Ribilanciamento"/"Rotazione" oggi, "Migrazione" mai ancora accaduta una
seconda volta) in una singola parola, con un fallback a troncamento per
qualunque motivazione futura non ancora vista.

**5. Allineamento a griglia e pulizia grafico** (richiesta diretta,
implementata prima dell'audit sopra): "Segnali per classe" e la striscia
KPI sotto il grafico passate da `flex-wrap` a `display:grid` per un
allineamento reale su righe e colonne; tolto il titolo "Base 100"
dall'asse Y del grafico equity (il badge sopra il grafico lo spiega gia').

**Verifica**: `py_compile` pulito su `app.py` e `backend.py`, `AppTest` su
dati reali e sullo scenario "live" sintetico (nessuna eccezione in
nessuno dei due), 22/22 test engine (21 + il nuovo test su `live`).
Mapping "Motivazione" verificato contro le motivazioni reali presenti in
`portfolio.json` (239 trade, 2 categorie distinte, entrambe mappate
correttamente).

## 25. Giro completo dell'app: bug reale trovato, Sharpe/Calmar aggiunti, rifiniture (2026-08-28)

Su richiesta esplicita dell'utente di verificare l'intera app per coerenza
lean/frictionless/basso carico cognitivo, oltre a modifiche puntuali
richieste direttamente.

**Bug reale trovato durante l'audit — quote Bitcoin mai formattate
correttamente.** `_quote_display()` controllava `row["Classe"] == "Bitcoin"`
per decidere se mostrare le quote BTC in formato frazionario — ma dal
restyle di §22 "Classe" usa le sigle (§24: "BTC", non più "Bitcoin"). Il
controllo non scattava mai: le quote Bitcoin cadevano nel ramo intero
arrotondato, mostrando **"0"** invece della quantità reale. Verificato con
i dati live: peso 19,29%, prezzo ingresso $80.588,67 → quote vere 0,2394
BTC, con il bug mostrava 0 — visibile a chiunque avesse aperto il toggle
dettagli da quando è stato pubblicato §24. Corretto il confronto a "BTC".
Bug introdotto e mai notato nel turno precedente perché quella colonna è
dietro il toggle "mostra dettagli", non testata nello scenario di default.

**Due regressioni dal restyle di §22, corrette.** Il campo "Capitale
broker" aveva perso l'etichetta visibile (era `label_visibility="collapsed"`
senza alcun testo sostitutivo: un numero nudo, senza contesto su cosa
rappresenti) e la nota sul tasso di cambio EUR/USD era sparita del tutto
dal passaggio al nuovo layout. Ripristinate entrambe (etichetta visibile,
didascalia condizionale solo quando la valuta è EUR).

**Modifiche dirette richieste**: "Liquidità" → "Monetario" nella tabella
posizioni; colonna "Stato" eliminata, il pallino di "nuovo questa
settimana" ora è appeso al Titolo stesso (`stile applicato alla cella
intera, non al singolo carattere — limite reale di `st.dataframe`, che non
supporta HTML nelle celle, documentato anche in §23); switch "mostra
dettagli esecuzione" aggiunto al Registro Operazioni Chiuse, stesso
pattern della tabella posizioni (compatto: Titolo/Data Uscita/Durata/
Rendimento/Motivazione; esteso: + Data Ingresso/Prezzi).

**Card "SIMULAZIONE..." — risposta alla domanda dell'utente.** Sì, il
contenuto (distinzione onesta simulazione/live di §24) va mantenuto, ma il
peso visivo era eccessivo per una nota metodologica — non è il primo dato
che un utente deve vedere. Ridotta da riquadro colorato con badge a una
singola `st.caption()` sopra il sub-hero.

**Le metriche mostrate erano quelle giuste? No — mancava la coppia
Sharpe/Calmar.** Rispondendo alla domanda dell'utente: Win Rate/Profit
Factor/Payoff Ratio sono statistiche di meccanica del trading, utili ma
secondarie per un investitore. Sharpe e Calmar sono stati il criterio
*primario* di valutazione in ogni test di questa sessione (dozine di
citazioni in questo stesso documento) ma non comparivano mai in
dashboard — un buco reale tra cosa si usa per decidere e cosa si mostra
all'utente finale. Aggiunti al sub-hero (ora 5 metriche: Rendimento, CAGR,
Sharpe, Calmar, Max Drawdown), calcolati con la stessa convenzione di
`multi_asset_lab.py::perf_metrics` (rendimenti settimanali, non
giornalieri, annualizzati con `sqrt(52)`, nessun tasso privo di rischio
sottratto) per restare coerenti con tutta la fase di ricerca invece di
inventare una convenzione nuova solo per la dashboard.

**Verifica**: `py_compile` pulito, `AppTest` su dati reali senza eccezioni
(2 switch confermati), logica colonne compatte/estese del registro
operazioni verificata anche direttamente su pandas con i 239 trade reali
(entrambi i rami, nessun errore). Sharpe/Calmar verificati con uno script
standalone sui dati reali di `equity.json` (Sharpe 1.35, Calmar 1.78 —
coerenti con i range 1.39-1.56 / ~1.98 citati nei test di ricerca di
questa sessione, non identici perché quei test erano su campioni diversi).
22/22 test engine invariati.

---

## 26. Audit del 22/12/2026: errori corretti, dati verificati, strategia al netto delle tasse

Questa sezione prevale su quelle precedenti dove i numeri non coincidono.

### 26.1 Errori corretti nel codice

| Errore | Correzione |
|---|---|
| Il rendimento azionario della settimana usava il segnale della stessa settimana (fuga di informazione) | Rendimento del paniere tenuto, peso deciso prima |
| Rendimenti di Apex in dollari sommati a quelli di Convex in euro | Tutto in euro |
| Segnali live su prezzi senza dividendi, backtest con dividendi | Prezzi rettificati in entrambi |
| Live giornaliero, backtest mensile | Pesi cambiati solo alla decisione mensile |
| Liquidita' a rendimento zero nel live | Rende come XEON.DE |
| Rotazione trimestrale del paniere non tassata; minus degli ETF date per perse; zainetto senza scadenza | Motore fiscale rifatto (`framework/tax_engine.py`) |
| Metriche della dashboard scritte a mano | Calcolate dalle serie |
| Motore altcoin sopra il 100% investito a novembre 2026 | Motore tolto dal live |

### 26.2 Dati verificati contro fonti esterne

| Serie | Esito |
|---|---|
| SPY, IEF, GLD, VFINX, VUSTX, oro, T-Bill, BTC, DBMF, VBR, DFSVX, NAESX | Corrette (correlazione oltre 0,998 con Yahoo) |
| Azioni mondo, small value, S&P 500, oro, liquidita', NTSG in euro | Coerenti con gli ETF europei reali |
| Obbligazioni prima del 2002 | **Corrette**: VUSTX (30 anni) sostituito da `IEF_proxy_weekly.csv` |
| Titoli S&P 500 delistati | **Corretti**: 13 societa' acquisite o fallite usavano i prezzi dell'acquirente (XLNX = AMD, FRC = JPM) e altre sigle erano di societa' diverse (COL, EP, STI, BBT). Copertura 92-94% nel 2012-2013, dal 96% al 99% negli anni dal 2014 in poi |
| Managed futures (DBMFE) | **Corretta**: la serie era coperta dal cambio, DBMFE non lo e'; prima del 2007 rendeva il doppio dei gestori veri (9,7% contro 4,6% l'anno oltre la liquidita') |
| Altcoin | **Sbagliate**: 16 file su 132 non corrispondono al token; universo scelto col senno di poi |

Fonti dei titoli spariti: Quandl WIKI (fino a 2018-03), archivi Kaggle `jacksoncrow` e
`paultimothymooney`, `defeatbeta/yahoo-finance-data` (Hugging Face, licenza ODC-BY), Alpha Vantage;
per i semplici cambi di sigla la societa' attuale. Ogni tratto e' stato unito solo dopo aver
verificato una correlazione settimanale oltre 0,97 con quello precedente.
Questi prezzi **non sono nel repository pubblico**, perche' la licenza di alcune fonti non e'
verificata: senza, rigenerare le serie di Apex da' numeri un po' diversi da quelli pubblicati.
Effetto su Apex: rendimento lordo in dollari dal 2012 da 13,6% a 14,2%, Sharpe da 1,03 a 1,09.
Restano incompleti 15 titoli: APC, CBS, CELG, CXO, DISH, FLIR, INFO, PXD, SBNY, SIVB, STI, VIAB,
VIAC, WCG, WRK. BTC entra solo da ottobre 2014.
Managed futures prima del 2007: mesi dal modello AQR, media e volatilita' dal BTOP50 (BarclayHedge).
`datasets/test_price_identity.py` impedisce che gli errori sui titoli ritornino.

### 26.3 Altcoin: nessun vantaggio utilizzabile

Prova e numeri completi in `comparative_studies/altcoin_edge_binance_test.py`. Con l'universo
dell'epoca (top 25) il guadagno medio oltre BTC e' +4% per operazione (t = 0,9), contro il +20%
con i token scelti col senno di poi. Token presi a caso negli stessi giorni rendono quasi
uguale. Al netto, dal 2022, ogni universo provato rende meno di BTC con lo stesso filtro.

### 26.4 Strategia per un residente in Italia

Obiettivo: **100% Convex, 0% Apex**; pesi Convex **45% NTSG, 15% AVWS, 25% DBMFE, 7,5% PPFB, 7,5% WBTC**.
PAC sullo strumento piu' indietro, vendite solo su oro e Bitcoin oltre 1,75 volte il target.
Netto, vendendo tutto alla fine (`comparative_studies/convex_netto_italia.py`):
rendimento annuo / Sharpe / calo massimo, fino a novembre 2026.

| | 1990-2012 | 2013-2026 | Intero periodo |
|---|---|---|---|
| Convex in produzione | 6,4 / 0,41 / -20,6 | 12,4 / 1,22 / -11,4 | 8,8 / 0,73 / -20,6 |
| 45/10/25/15/5 | 6,4 / 0,42 / -19,6 | 11,0 / 1,23 / -9,2 | 8,4 / 0,73 / -19,6 |
| Trend per meta' coperto (MFEH) | 6,6 / 0,46 / -18,6 | 12,1 / 1,21 / -11,5 | 8,8 / 0,76 / -18,6 |
| Solo azioni mondo | 4,5 / 0,18 / -47,6 | 10,3 / 0,92 / -16,7 | 7,0 / 0,44 / -47,6 |

I pesi 45/10/25/15/5, proposti con la vecchia serie dei managed futures, **sono stati ritirati**:
con i dati corretti lo Sharpe e' identico e il rendimento piu' basso di 0,5-1,3 punti.

Su 113 combinazioni di pesi **nessuna** batte quella in produzione per Sharpe e rendimento sia nel
1990-2012 sia nel 2013-2026. Anche il vecchio candidato con DBMFE al 35% e NTSG al 35% non ha
vantaggi (Sharpe -0,01, intervallo da -0,05 a +0,04).

Quota di Apex nel mix, al netto, fino ad agosto 2026:

| Apex | dal 1990 | dal 2013 | dal 2020-09 |
|---|---|---|---|
| 0% | 8,9 / 0,73 / -20,6 | 12,7 / 1,25 / -11,4 | 12,3 / 1,21 / -8,4 |
| 15% | 8,6 / 0,75 / -18,1 | 12,2 / 1,25 / -10,4 | 12,7 / 1,27 / -7,2 |
| 30% | 8,3 / 0,75 / -15,7 | 11,6 / 1,22 / -9,5 | 13,0 / 1,28 / -6,0 |
| 70% (precedente) | 7,3 / 0,66 / -11,2 | 10,2 / 1,01 / -10,5 | 13,8 / 1,14 / -10,4 |
| 100% | 6,5 / 0,53 / -15,1 | 9,0 / 0,80 / -15,1 | 14,3 / 0,99 / -15,1 |

Fino al 30% la differenza di Sharpe non e' significativa: un po' di Apex riduce i cali e costa
0,3-0,6 punti l'anno sul lungo periodo. Oltre il 50% peggiora. Dal 2020 Apex rende di piu', ma i
suoi parametri sono stati ritoccati guardando quegli anni.

### 26.5 Altri strumenti provati

Ognuno al 10%, preso in proporzione da tutto Convex, netto, bootstrap a blocchi di 12 mesi.
Nessuno supera la soglia del 95% per uno strumento comprabile in Europa: con 25 prove uno o due
risultati "buoni" sono attesi per caso.

| Strumento | Differenza Sharpe | Rendimento annuo |
|---|---|---|
| Trend coperto EUR (MFEH) | +0,03 (93%) | -0,3 |
| Cat bond (SHRIX in USD; in Europa CATB, da dicembre 2025) | +0,03 (91%) | -0,6 |
| Altri gestori trend (AHL, AQR, KMLM, AlphaSimplex) | da -0,03 a +0,03 | da -0,3 a -0,7 |
| Protezioni con opzioni (VXTH, TAIL, PHDG), vendita di put | da -0,03 a +0,01 | da -0,1 a -1,7 |
| Materie prime, argento, minerari oro | da -0,08 a -0,02 | da 0,0 a -0,6 |
| Azioni momentum, qualita', min vol, emergenti, immobili | da -0,05 a -0,01 | da 0,0 a -1,1 |
| Titoli di Stato euro, inflazione, high yield, merger arbitrage | da -0,04 a 0,00 | da -0,3 a -1,4 |
| Anti-beta (BTAL) | 0,00 | -1,2 |
| Style premia (QSPIX, non venduto in Europa) | +0,07 (95%) | -0,1 |

Aggiungere un mercato ad Apex (materie prime, argento, immobili, emergenti, azioni ex-USA,
Treasury 20+, dollaro): da -0,07 a +0,03 di Sharpe, nessun vantaggio.
Senza versamenti mensili Convex non si ribilancia: il Bitcoin, arrivato nel 2014, non sarebbe quasi
mai stato comprato. L'importo del PAC, da 200 a 3.000 euro al mese, non cambia le conclusioni.

Oro e Bitcoin si comprano con ETC ed ETP: 26% e compensazione delle minusvalenze, contro il 33%
non compensabile con gli altri titoli del Bitcoin diretto. Regole fiscali da confermare con un
commercialista.
