// Quant Desk — logica della dashboard (Alpine.js). API_TOKEN è inserito dal template dopo il login.
const CHAT_TIMEOUT_MS = 60000;  // il COO può ragionare e cercare sul web: il server risponde entro ~45 s (COO_BUDGET_S)

function dashboard() {
    return {
        connected: true,
        tab: 'oggi',
        tabs: [
            { id: 'oggi', label: 'Panoramica', icon: 'layout-dashboard' },
            { id: 'titoli', label: 'Posizioni', icon: 'briefcase' },
            { id: 'mercato', label: 'Mercato', icon: 'activity' },
            { id: 'chiedi', label: 'Assistente', icon: 'message-square' },
            { id: 'macchine', label: 'Diagnostica', icon: 'wrench' },
        ],
        MAX_POSITIONS: 10,  // aggiornato dal bot a ogni lettura (agents/portfolio_allocator.py)
        // Diagnostica: la vista tecnica di prima, divisa in sotto-schede
        engineTab: 'agenti',
        engineTabs: [
            { id: 'agenti', label: 'Agenti' },
            { id: 'radar', label: 'Radar e canali' },
            { id: 'audit', label: 'Registro e pagella' },
            { id: 'log', label: 'Log tecnici' },
        ],
        // Glossario: ogni parola tecnica ha un'icona ⓘ che apre questa spiegazione
        helpKey: '',
        glossary: {
            conto: { t: 'Valore del conto', d: 'Liquidità più valore di mercato delle posizioni aperte. Varia durante la giornata con i prezzi.' },
            investito: { t: 'Capitale investito', d: 'Valore di mercato delle posizioni aperte: sale e scende con i prezzi dei titoli.' },
            cassa: { t: 'Liquidità', d: 'Capitale non investito: non è esposto ai movimenti di mercato ed è disponibile per nuovi acquisti.' },
            titolo: { t: 'Titolo', d: "Azione di una società quotata (per esempio Apple): rappresenta una quota dell'azienda." },
            stop: { t: 'Uscita di sicurezza (stop loss)', d: 'Prezzo sotto il quale il bot vende automaticamente per limitare la perdita. Viene fissato prima dell\'acquisto in base alla volatilità del titolo (3 volte l\'escursione media giornaliera, tra 1,5% e 9%).' },
            target: { t: 'Obiettivo', d: 'Prezzo a cui il bot vende metà della posizione per incassare il guadagno (3 volte il rischio iniziale). La parte restante segue il prezzo con uno stop mobile.' },
            regime: { t: 'Regime di mercato', d: 'Lo stato della borsa americana secondo le regole del bot: tendenza dei principali indici rispetto alle loro medie e livello dell\'indice della paura (VIX). Con un regime favorevole il bot usa il budget di rischio pieno; con un regime prudente o ribassista compra meno; oltre VIX 28 vende tutte le posizioni.' },
            spy: { t: 'SPY', d: 'ETF che replica l\'indice S&P 500, le 500 maggiori società statunitensi: il riferimento per il mercato americano.' },
            qqq: { t: 'QQQ', d: 'ETF che replica il Nasdaq-100, le 100 maggiori società non finanziarie del Nasdaq, in prevalenza tecnologiche.' },
            btc: { t: 'Bitcoin', d: 'La principale criptovaluta. Più volatile delle azioni e negoziata 24 ore su 24.' },
            vix: { t: 'Indice della paura (VIX)', d: 'Volatilità attesa dello S&P 500 nei prossimi 30 giorni. Sotto 20 mercato calmo; da 25 il bot riduce il rischio; da 28 il Guardian liquida le posizioni.' },
            winrate: { t: 'Operazioni vinte', d: 'Percentuale di operazioni chiuse in guadagno. Va letta insieme al risultato: conta che le vincite siano più grandi delle perdite.' },
            rischiozero: { t: 'Metti al sicuro il guadagno', d: 'Vende subito il 50% della posizione e porta l\'uscita di sicurezza del resto al prezzo di carico più le commissioni: da quel momento la posizione non può chiudersi in perdita.' },
            pausa: { t: 'Bot in pausa', d: 'Nessun acquisto né vendita automatica. Le posizioni aperte restano invariate.' },
            daytrade: { t: 'Day-trading SPY', d: 'Strategia intraday dello studio "Beat the Market" (Zarattini, Aziz, Barbon 2024). Ogni giorno il bot calcola l\'area di rumore di SPY: quanto si muove normalmente dall\'apertura negli ultimi 14 giorni. Ogni 30 minuti, se il prezzo esce sopra l\'area compra, se esce sotto vende allo scoperto; lo stop è il VWAP o il bordo dell\'area. Tutto viene chiuso prima della chiusura: nessun rischio overnight. La taglia si riduce quando SPY è molto volatile. È il portafoglio Rischiosissimo: 20% del conto con leva fino a 4x, cioè fino all\'80% del conto in giornata usando il margine di Alpaca; di notte nessuna posizione. Insieme all\'indice sempre investito, nei test 2019-2025 il conto avrebbe reso circa il 23% l\'anno contro il 16% del solo indice; nel 2022 -6,8% contro -18,2%.' },
            sicuro: { t: 'Portafoglio Sicuro', d: 'L\'indice S&P 500 (ETF IVV), le 500 maggiori società americane, tenuto sempre. Riceve tutta la liquidità che gli altri due portafogli non usano, così il conto è sempre investito. Non viene venduto quando il mercato scende: si vende solo la parte che serve a finanziare un acquisto dello swing. Dal 2019 al 2025 ha reso circa il 16% l\'anno, ma nel 2020 è sceso del 34% prima di risalire.' },
            compravendita: { t: 'Portafoglio Compravendita', d: 'Il bot swing: lo sciame di scout e gli agenti scelgono i titoli più forti, il CIO decide, il Guardian vende su stop, obiettivo, trailing o trend rotto. Fino a 10 titoli, con il 40% del conto come quota.' },
            turbo: { t: 'Turbo settimanale', d: 'Budget fisso a settimana (60 $) puntato tutto in opzioni SPY che scadono in giornata, alle 15:30 di New York, nella direzione della prima mezz\'ora; vendita prima della chiusura. Se la settimana arriva all\'obiettivo (1.200 $) si ferma e i profitti restano da parte; il lunedì riparte da 60 $. Il resto del conto non viene mai toccato. Prima di ogni puntata il Time Machine (dalla day-trader-skill) mostra le probabilità oneste dalle ultime 60 sedute. Nei test 2019-2025 l\'obiettivo è stato raggiunto in 1 settimana su 342: è una puntata ad alto rischio, non un guadagno atteso.' },
            panico: { t: 'Acquisti nel panico', d: 'Quando l\'indice della paura (VIX) chiude sopra 28 il bot compra l\'S&P 500 (ETF VOO) con il 10% del conto, al massimo 3 volte a distanza di 5 sedute. Vende quando il VIX torna sotto 20, dopo 60 sedute o se l\'indice scende del 15% sotto il prezzo medio. Backtest 1993-2026: 47 episodi, oltre l\'80% in guadagno, perdita peggiore circa -6% del conto (2008).' },
        },
        // Agent Matrix
        agents: [], blocks: { asset_classes: [], sectors: [], symbols: [] }, blockLabels: [], tuning: null, agentBusy: '',
        brainOpen: false, brainId: '', brain: null, brainTimer: null,
        // Stanza dei Dipendenti AI
        persona: 'coo', chatMessages: [], chatInput: '', chatSending: false, chatPending: {},
        personas: {
            coo: { name: 'COO', short: 'COO', tagline: 'COO: agente IA con accesso in lettura a tutto il sistema e ricerca sul web. Chiedimi qualsiasi cosa su bot, mercati e portafoglio: se serve verifico online e cito le fonti. Le modifiche (agenti, blocchi, aggressività, modalità) le propongo e le applico solo dopo la tua conferma.' },
            risk: { name: 'Risk Manager', short: 'Risk Manager', tagline: 'Risk Manager: stesse capacità, con un occhio più severo su rischi, drawdown e protezioni. Nessuna modifica senza la tua conferma.' },
        },
        chatSuggestions: ['Come stanno andando i miei soldi?', 'Perché oggi non hai comprato niente?', 'Spiegami il titolo che sta perdendo di più', 'Ci sono notizie importanti oggi?', 'Sto rischiando troppo?'],
        account: {}, positions: [], closedPositions: [], bot: { logs: [] },
        radar: {}, channels: {}, macro: {}, perf: {}, cio: {}, tactical: {}, sleeves: {}, activity: [], health: {},
        settings: { watchlist: [] }, envLocked: {},
        showSettings: false, saving: false, notice: '', noticeError: false, tickerInput: '',
        showPosition: false, posSymbol: '', posDetail: null, posLoading: false, posError: '', posNotice: '', posNoticeError: false, selling: false,
        deRisking: '',
        showHistory: false, historyRows: [], historyOffline: true, historyLoading: false,
        audit: {}, auditTab: 'rejected', auditStage: '',
        auditTabs: [{ id: 'rejected', label: 'Bocciate (5h)' }, { id: 'executed', label: 'Approvate & Storico' }, { id: 'scorecard', label: 'Pagella Agenti' }],
        localLogs: [], clearedId: 0, clearedTs: 0,
        logs: [], lastLogId: 0, dialogue: [], lastDialogueId: 0, fetching: false, streamPinned: true,
        numberFields: [
            { key: 'max_allocation_pct', label: 'Quanto può mettere al massimo su un solo titolo (%)', step: 0.5, min: 0.5, max: 100,
              hint: 'Percentuale del conto. Più è bassa, più i soldi sono divisi tra titoli diversi.' },
            { key: 'max_exposure_pct', label: 'Quanto del conto può investire in tutto (%)', step: 5, min: 10, max: 50,
              hint: 'Il resto resta sempre in cassa.' },
            { key: 'stop_loss_pct', label: 'Uscita di sicurezza di riserva (%)', step: 0.5, min: -50, max: -0.5,
              hint: 'Usata solo se il bot non riesce a calcolarne una su misura per il titolo. Numero negativo: per esempio −5 vuol dire vendere se perde il 5%.' },
            { key: 'scan_interval_min', label: 'Ogni quanti minuti controlla il mercato', step: 1, min: 1, max: 1440,
              hint: 'Più è basso, più spesso guarda i prezzi.' },
        ],

        init() {
            try { const t = localStorage.getItem('bot.tab'); if (t && this.tabs.some(x => x.id === t)) this.tab = t; } catch (e) { /* storage non disponibile */ }
            this.fetchStatus();
            this.loadSettings();
            setInterval(() => this.fetchStatus(), 1000);
            this.loadAudit();
            setInterval(() => this.loadAudit(), 15000);
            this.loadAgents();
            setInterval(() => this.loadAgents(), 2000);
            this.loadActivity();
            setInterval(() => this.loadActivity(), 60000);
            this.loadChat();
            this.$watch('tab', t => { try { localStorage.setItem('bot.tab', t); } catch (e) { /* ignora */ } this.icons(); });
            this.icons();
        },
        icons() { this.$nextTick(() => window.lucide && lucide.createIcons()); },
        // Icona SVG come testo: resta corretta anche dentro x-for e quando cambia (lucide.createIcons sostituisce l'elemento)
        icon(name) {
            const L = window.lucide;
            if (!L || !name) return '';
            const key = String(name).split('-').map(w => w.charAt(0).toUpperCase() + w.slice(1)).join('');
            const node = L.icons && L.icons[key];
            if (!node) return '';
            try { return L.createElement(node).outerHTML; } catch (e) { return ''; }
        },
        help(key) { this.helpKey = this.glossary[key] ? key : ''; },

        // ---------- Frasi semplici per chi non conosce la borsa ----------
        toneClass(v) {
            if (v === null || v === undefined || isNaN(v) || Number(v) === 0) return '';
            return Number(v) > 0 ? 'up-t' : 'down-t';
        },
        todayTone() {
            const v = Number(this.account.daily_pnl_usd);
            return isNaN(v) || Math.abs(v) < 0.5 ? '' : (v > 0 ? 'up' : 'down');
        },
        todayHeadline() {
            if (!this.connected && this.account.portfolio === undefined) return 'Non riesco a leggere il tuo conto.';
            if (this.account.portfolio === undefined) return 'Sto leggendo il tuo conto…';
            const v = Number(this.account.daily_pnl_usd);
            if (isNaN(v) || Math.abs(v) < 0.5) return 'Oggi i tuoi soldi sono rimasti fermi.';
            return v > 0 ? `Oggi i tuoi soldi sono cresciuti di ${this.usd(v)}.` : `Oggi i tuoi soldi sono scesi di ${this.usd(Math.abs(v))}.`;
        },
        todayWhy() {
            const n = this.positions.length;
            if (!n) return 'Conto interamente in liquidità: il valore non varia con i prezzi di mercato.';
            return `Variazione dei prezzi delle ${n === 1 ? 'posizione aperta' : n + ' posizioni aperte'}. `
                + 'Il risultato diventa realizzato solo alla vendita.';
        },
        botNow() {
            if (!this.connected) return { lamp: 'off', title: 'Non collegato', text: 'Il server non risponde; nuovo tentativo automatico ogni secondo.' };
            if (!this.bot.active) return { lamp: 'pause', title: 'In pausa', text: 'Nessun acquisto né vendita automatica. Le posizioni aperte restano invariate.' };
            const busy = String(this.bot.status || '').startsWith('Scansione');
            const mode = this.settings.auto_execute_trades
                ? 'Ordini inviati automaticamente entro i limiti di rischio.'
                : 'Modalità consulenza: le decisioni vengono registrate, nessun ordine inviato.';
            const pnl = Number(this.account.daily_pnl_pct);
            const careful = !isNaN(pnl) && pnl <= -3 ? ' Perdita giornaliera elevata: rischio ridotto.' : '';
            return { lamp: 'on', title: busy ? 'Analisi in corso' : 'Operativo',
                     text: (busy ? 'Ciclo di analisi in corso. ' : 'Analisi del mercato a intervalli regolari. ') + mode + careful };
        },
        decision() {
            const c = this.cio || {};
            const why = c.reason ? String(c.reason) : '';
            if (!c.action) return { title: 'nessuna decisione dall\'avvio.', short: '—', text: '' };
            if (c.action === 'BUY') return { title: `acquisto di ${c.buy_symbol}` + (c.amount ? ` per ${this.usd(c.amount)}.` : '.'),
                                             short: `Acquisto ${c.buy_symbol}` + (c.amount ? ` · ${this.usd(c.amount)}` : ''), text: why };
            if (c.action === 'ROTATE') return { title: `rotazione da ${c.sell_symbol} a ${c.buy_symbol}.`, short: `Rotazione ${c.sell_symbol} → ${c.buy_symbol}`, text: why };
            if (c.action === 'SELL') return { title: `vendita di ${c.sell_symbol}.`, short: `Vendita ${c.sell_symbol}`, text: why };
            return { title: 'nessun acquisto.', short: 'Attesa', text: why };
        },
        // Capitale tattico: day-trading su SPY e acquisti nel panico su VOO
        dayTrade() {
            const t = this.tactical || {};
            if (!t.enabled) return { tag: 'Spento', tone: '', text: 'Quota del capitale tattico a zero nelle impostazioni.' };
            if (t.state === 'mercato chiuso') return { tag: 'In attesa', tone: '', text: 'Borsa USA chiusa: primo controllo alle 10:00 di New York.' };
            const p = t.position;
            if (t.state === 'long' || t.state === 'short') {
                const pnl = p && p.pnl != null ? ` · risultato ${this.usd(p.pnl, true)} (${this.pct(p.pnl_pct)})` : '';
                return { tag: t.state === 'long' ? 'Long' : 'Short', tone: t.state === 'long' ? 'good' : 'blue',
                         text: `${Math.abs(p ? p.qty : 0)} azioni da ${this.usd(p ? p.entry : 0)}${pnl}.` };
            }
            return { tag: 'Flat', tone: '', text: 'Nessuna posizione: il prezzo è dentro l\'area di rumore o il segnale non è ancora arrivato.' };
        },
        bandText() {
            const c = this.tactical.last_check || {};
            if (c.lower == null || c.upper == null) return '—';
            return `${this.num(c.lower, 2)} – ${this.num(c.upper, 2)} · SPY ${this.num(c.price, 2)}`;
        },
        panicNow() {
            const p = (this.tactical || {}).panic || {};
            if (!this.tactical.enabled) return { title: 'Spento', text: '' };
            if (p.tranches) return { title: `${p.tranches} tranche su VOO`, text: (p.first ? `Dal ${p.first}. ` : '') + (p.note || '') };
            return { title: 'Nessuna', text: p.note || 'Controllo ogni giorno alle 09:35 di New York.' };
        },
        // Motori del bot: da quanto hanno lavorato l'ultima volta (fermo = bloccato o spento)
        engines() {
            const names = { cio: 'CIO', radar: 'Sciame', guardian: 'Guardian', daytrade: 'Day-trading' };
            const h = this.health || {};
            const list = Object.keys(names).filter(k => h[k]).map(k => ({ k, name: names[k], ...h[k] }));
            const ago = s => s < 90 ? `${s} s fa` : `${Math.round(s / 60)} min fa`;
            const stale = list.filter(e => e.stale);
            return { ok: list.length > 0 && !stale.length,
                     title: !list.length ? 'In avvio' : stale.length ? `${stale.map(e => e.name).join(', ')} ferm${stale.length > 1 ? 'i' : 'o'}` : 'Tutti attivi',
                     text: list.map(e => `${e.name} ${ago(e.ago)}`).join(' · ') };
        },
        sleeveSafe() {
            const s = this.sleeves;
            if (!s.equity) return '';
            return `${this.num(s.safe_value / s.equity * 100, 0)}% del conto (quota base ${this.num(s.safe_pct, 0)}% più la liquidità non usata dagli altri due). Mai venduto per il mercato: si vende solo per finanziare gli acquisti dello swing.`;
        },
        sleeveSwing() {
            const s = this.sleeves;
            if (!s.equity) return '';
            return `${s.swing_count || 0} titoli su 10 · ${this.usd(s.swing_exposure)} investiti su una quota di ${this.usd(s.swing_quota)} (${this.num(s.swing_pct, 0)}%).`;
        },
        sleeveRisky() {
            const s = this.sleeves;
            if (!s.equity) return '';
            return `Quota ${this.num(s.daytrade_pct, 0)}% con leva fino a ${this.num(s.leverage, 0)}x: in giornata fino al ${this.num(s.daytrade_pct * s.leverage, 0)}% del conto su SPY, di notte nessuna posizione.`;
        },
        turboNow() {
            const t = (this.tactical || {}).turbo;
            if (!t) return { title: '—', text: '' };
            const o = t.odds;
            const odds = o ? ` Time Machine: in utile ${this.num(o.p_profit * 100, 0)}%, obiettivo ${this.num(o.p_target * 100, 1)}%, valore atteso ${this.num(o.ev_ratio, 2)}x il prezzo.` : '';
            return { title: `${this.usd(t.cash)} / ${this.usd(t.target)}`, text: (t.note || '') + '.' + odds };
        },
        moneySentence() {
            const inv = this.investedPct();
            if (inv === null) return 'Calcolo della ripartizione in corso.';
            if (inv < 0.5) return 'Nessuna posizione aperta: capitale interamente disponibile.';
            return `${inv.toFixed(0)}% investito, ${(100 - inv).toFixed(0)}% disponibile per nuovi ingressi.`;
        },
        // Regime di mercato (stesse soglie del bot): trend degli indici + indice della paura
        regime() {
            const st = (this.macro.regime || {}).stock;
            const vix = this.macro.vix == null ? NaN : Number(this.macro.vix);
            if (!st) return { name: 'In aggiornamento', tag: '—', tone: '', text: 'I dati di mercato arrivano con il prossimo ciclo dello sciame.' };
            if (!isNaN(vix) && vix >= 28) return { name: 'Stress', tag: 'VIX ' + vix.toFixed(1), tone: 'bad',
                text: 'Volatilità estrema: il Guardian liquida le posizioni e non si aprono nuovi rischi.' };
            if (st === 'RISK-OFF') return { name: 'Ribassista', tag: 'rischio ridotto', tone: 'bad',
                text: 'Indici sotto la media a 50 giorni o volatilità in aumento: acquisti ridotti e più selettivi.' };
            if (!isNaN(vix) && vix >= 25) return { name: 'Prudente', tag: 'VIX ' + vix.toFixed(1), tone: 'warn',
                text: 'Tendenza positiva ma volatilità alta: budget di rischio ridotto al 60%.' };
            return { name: 'Favorevole', tag: 'rischio pieno', tone: 'good', text: 'Indici in tendenza positiva e volatilità contenuta: budget di rischio pieno.' };
        },
        vixPos(v) { return Math.min(100, Math.max(0, (Number(v) - 10) / 30 * 100)); },   // scala VIX 10-40
        marketState() {
            const closed = this.radar.pulse != null || /chiuso/i.test(String(this.channels.mode || ''));
            if (!closed) return { open: true, label: 'Borsa USA aperta', text: 'Negoziazione regolare, 15:30-22:00 ora italiana.' };
            return { open: false, label: 'Borsa USA chiusa',
                     text: this.settings.closed_market_mode === 'crypto'
                        ? 'Acquisti solo su crypto (mercato 24/7).'
                        : 'Acquisti solo su crypto; le azioni vengono analizzate per l\'apertura.' };
        },
        slotsText() {
            const free = Math.max(0, this.MAX_POSITIONS - this.positions.length);
            return free ? `${free} ${free === 1 ? 'posto libero' : 'posti liberi'} per nuovi acquisti.`
                        : 'Limite raggiunto: nuovi acquisti solo dopo una vendita.';
        },
        weightPct(p) {
            const eq = Number(this.account.portfolio);
            return eq ? (p.market_value / eq * 100).toLocaleString('it-IT', { minimumFractionDigits: 1, maximumFractionDigits: 1 }) + '%' : '—';
        },
        dateShort(v) {
            if (!v) return '—';
            const d = new Date(v);
            return isNaN(d) ? String(v) : d.toLocaleString('it-IT', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
        },
        // Margine dallo stop: frazione della distanza ingresso-stop ancora disponibile prima dell'uscita
        roomPct(p) {
            const stop = this.stopPrice(p);
            if (stop === null || !p.current_price || !p.avg_entry_price) return 0;
            if (stop >= p.avg_entry_price) return 100;                          // stop già in guadagno
            return Math.min(100, Math.max(0, (p.current_price - stop) / (p.avg_entry_price - stop) * 100));
        },
        roomTone(p) { const r = this.roomPct(p); return r < 25 ? 'bad' : r < 50 ? 'warn' : ''; },
        roomText(p) {
            const stop = this.stopPrice(p);
            if (stop === null || !p.current_price) return 'uscita in calcolo';
            if (stop >= p.avg_entry_price) return 'stop in guadagno';
            return `${((p.current_price / stop - 1) * 100).toFixed(1).replace('.', ',')}% sopra l'uscita`;
        },
        indexCards() {
            const names = { SPY: ['Le 500 aziende più grandi degli USA', 'spy'], QQQ: ['Le grandi aziende tecnologiche USA', 'qqq'], 'BTC-USD': ['Bitcoin', 'btc'] };
            return Object.entries(this.macro.indices || {}).map(([k, v]) => ({
                key: k, name: (names[k] || [k])[0], help: (names[k] || [])[1], up: v.trend === 'RIALZISTA' }));
        },
        fearText() {
            const v = Number(this.macro.vix);
            if (isNaN(v)) return '—';
            return v.toFixed(1).replace('.', ',') + (v < 20 ? ' · calmo' : v < 25 ? ' · moderato' : v < 28 ? ' · alto' : ' · estremo');
        },
        durationPlain(min) {
            if (min === null || min === undefined) return '—';
            if (min < 60) return Math.round(min) + ' minuti';
            if (min < 1440) return Math.round(min / 60) + ' ore';
            const d = Math.round(min / 1440);
            return d === 1 ? '1 giorno' : d + ' giorni';
        },
        async loadActivity() {
            try {
                const res = await fetch('/api/activity');
                if (res.ok) this.activity = (await res.json()).orders || [];
            } catch (e) { /* riprova al prossimo giro */ }
        },
        // Operazioni eseguite su Alpaca di tutti i portafogli, con la motivazione quando il bot la conosce
        diary() {
            if (this.activity && this.activity.length) {
                const label = { 'day-trading': 'Day-trading', 'sicuro': 'Sicuro · indice', 'bot': 'Swing', 'panico': 'Panico',
                                'turbo': 'Turbo', 'core SPY': 'Core SPY', 'altro': 'Manuale' };
                return this.activity.slice(0, 10).map(o => {
                    const buy = o.side === 'BUY';
                    const value = (o.filled_qty || 0) * (o.filled_avg_price || 0);
                    let why = '';
                    if (o.source === 'bot' && buy) why = (this.positions.find(p => p.symbol === o.symbol) || {}).buy_thesis || '';
                    if (o.source === 'bot' && !buy) why = (this.closedPositions.find(c => c.symbol === o.symbol) || {}).exit_reason || '';
                    if (o.source === 'day-trading') why = buy ? (o.qty && String(o.client_order_id).startsWith('dt-exit') ? 'Chiusura dello short' : 'Entrata: prezzo fuori dall\'area di rumore')
                                                               : (String(o.client_order_id).startsWith('dt-exit') ? 'Uscita: stop o chiusura di fine giornata' : 'Entrata short: prezzo sotto l\'area di rumore');
                    if (o.source === 'sicuro') why = buy ? 'Liquidità non usata investita nell\'indice' : 'Venduto per finanziare acquisti dello swing';
                    return { key: o.id, kind: buy ? 'buy' : 'sell', symbol: o.symbol, ts: Date.parse(o.filled_at) || 0,
                             when: this.dateShort(o.filled_at),
                             text: `${label[o.source] || o.source} · ${this.qty(o.filled_qty)} a ${this.usd(o.filled_avg_price)} (${this.usd(value)})` + (why ? ` — ${why}` : '') };
                });
            }
            const items = [];
            for (const p of this.positions) {
                if (!p.opened_at) continue;
                items.push({ key: 'b' + p.symbol, kind: 'buy', symbol: p.symbol, ts: Date.parse(p.opened_at) || 0, when: this.dateShort(p.opened_at),
                             title: `Ha comprato ${p.symbol}`, text: p.buy_thesis || '' });
            }
            for (const c of this.closedPositions) {
                items.push({ key: 's' + c.symbol + c.closed_at, kind: 'sell', symbol: c.symbol, ts: Date.parse(c.closed_at) || 0, when: this.dateShort(c.closed_at),
                             title: `Ha venduto ${c.symbol}`, text: c.exit_reason || '' });
            }
            return items.sort((a, b) => b.ts - a.ts).slice(0, 6);
        },
        // Percorso del prezzo tra uscita di sicurezza e obiettivo
        stopPct(p) { return p.effective_stop_pct ?? p.stop_pct; },
        stopPrice(p) {
            const s = this.stopPct(p);
            return (s === null || s === undefined || !p.avg_entry_price) ? null : p.avg_entry_price * (1 + s / 100);
        },
        targetPrice(p) {
            return (p.target_pct === null || p.target_pct === undefined || !p.avg_entry_price || p.scaled_out)
                ? null : p.avg_entry_price * (1 + p.target_pct / 100);
        },
        _onTrack(p, value) {
            const lo = this.stopPrice(p), hi = this.targetPrice(p);
            if (lo === null || hi === null || !value || hi <= lo) return null;
            return Math.min(100, Math.max(0, (value - lo) / (hi - lo) * 100));
        },
        track(p) { return this._onTrack(p, p.current_price); },
        entryMark(p) { return this._onTrack(p, p.avg_entry_price) ?? 0; },
        planText(p) {
            const stop = this.stopPrice(p), target = this.targetPrice(p);
            const parts = [];
            if (stop !== null) parts.push(stop >= p.avg_entry_price
                ? `Se scende a ${this.price(stop)} lo vende, ma ormai in guadagno.`
                : `Se scende a ${this.price(stop)} lo vende, per non perdere troppo.`);
            if (target !== null) parts.push(`Se sale a ${this.price(target)} vende metà e incassa il guadagno.`);
            if (p.scaled_out) parts.push('Metà del guadagno è già stata incassata: il resto lo tiene finché il prezzo sale.');
            return parts.join(' ') || 'Il bot sta calcolando le uscite per questo titolo.';
        },
        positionHeadline(p) {
            if (!p) return '';
            const v = Number(p.unrealized_pl);
            if (isNaN(v) || Math.abs(v) < 0.01) return `${p.symbol}: posizione in pari.`;
            return `${p.symbol}: risultato non realizzato ${this.usd(v, true)} (${this.pct(p.unrealized_plpc)}).`;
        },
        // Titoli sotto esame (radar)
        candidates() {
            const seen = new Set(), out = [];
            for (const r of [...(this.radar.queue || []), ...(this.radar.recent || [])]) {
                if (seen.has(r.symbol)) continue;
                seen.add(r.symbol); out.push(r);
            }
            return out.slice(0, 10);
        },
        plainStatus(st) {
            return { SUBMITTED_PITCH: 'Appena trovato', UNDER_REVIEW: 'Sotto esame', APPROVED_BY_RISK: 'Promosso', REJECTED_BY_RISK: 'Scartato',
                     EXPIRED: 'Scaduto', EXECUTED: 'Comprato' }[st] || st;
        },
        candidateTone(st) {
            return { APPROVED_BY_RISK: 'good', EXECUTED: 'blue', REJECTED_BY_RISK: 'bad', EXPIRED: '' }[st] ?? 'warn';
        },
        candidateIcon(st) {
            return { APPROVED_BY_RISK: 'circle-check', EXECUTED: 'shopping-cart', REJECTED_BY_RISK: 'circle-x', EXPIRED: 'clock' }[st] || 'search';
        },
        candidateWhy(r) {
            if (r.status === 'REJECTED_BY_RISK') {
                const v = (r.vetoes || [])[0];
                return 'Scartato perché non ha superato tutti i controlli' + (v ? ': ' + (v.reason || v.detail || v) : (r.note ? ': ' + r.note : '.'));
            }
            if (r.status === 'APPROVED_BY_RISK') return 'Ha superato tutti i controlli: il bot può comprarlo se ha soldi e posto liberi.';
            if (r.status === 'EXECUTED') return 'Il bot lo ha comprato.';
            if (r.status === 'EXPIRED') return 'Nessuno lo ha comprato in tempo: l\'occasione è passata.';
            return 'Il bot lo sta controllando adesso.';
        },
        verdictPlain(v) {
            return { ESEGUITO: 'fatto', SCONSIGLIATO: 'sconsigliato', IMPOSSIBILE: 'non posso', PROPOSTA: 'proposta', INFO: 'risposta', CHIARIMENTO: 'chiarimento' }[v] || String(v).toLowerCase();
        },

        // ---------- HUD: 4 indicatori leggibili da chiunque ----------
        investedPct() {
            const eq = Number(this.account.portfolio);
            if (!eq || this.account.exposure === undefined) return null;
            return Math.min(100, Math.max(0, this.account.exposure / eq * 100));
        },
        health() {
            if (!this.connected) return { label: 'OFFLINE', pill: 'pill-muted', hint: 'Riconnessione al server in corso' };
            if (!this.bot.active) return { label: 'IN PAUSA', pill: 'pill-muted', hint: 'Agenti fermi: nessuna scansione né acquisto' };
            const pnl = Number(this.account.daily_pnl_pct);
            if (!isNaN(pnl) && pnl <= -3) return { label: 'PROTEZIONE ATTIVA', pill: 'pill-down', hint: `Giornata ${this.pct(pnl)}: priorità alla difesa del capitale` };
            return { label: 'OPERATIVO', pill: 'pill-up', hint: this.settings.auto_execute_trades ? 'Auto-Trading attivo' : 'Advisor: ordini non inviati' };
        },
        pnlPill(v) {
            if (v === null || v === undefined || isNaN(v) || Number(v) === 0) return 'pill-muted';
            return Number(v) > 0 ? 'pill-up' : 'pill-down';
        },
        focusCommand() { this.tab = 'chiedi'; this.$nextTick(() => this.$refs.cmd && this.$refs.cmd.focus()); },
        thoughtColor(t) {
            if (t.level === 'veto' || /❌|Errore|VETO|🚨|🛑|REJECTED/.test(t.text)) return 'text-red-400';
            if (t.level === 'ok' || /✅|APPROVED|ESEGUIT/.test(t.text)) return 'text-emerald-500';
            if (t.level === 'muted') return 'text-zinc-500';
            return 'text-zinc-300';
        },

        // ---------- Agent Matrix ----------
        async loadAgents() {
            try {
                const res = await fetch('/api/agents');
                if (res.status === 401) { window.location.href = '/login'; return; }
                if (!res.ok) return;
                const data = await res.json();
                const firstLoad = !this.agents.length;
                this.agents = data.agents || [];
                this.blocks = data.blocks || this.blocks;
                this.blockLabels = data.block_labels || [];
                if (firstLoad) this.icons();
            } catch (e) { /* riprova al prossimo giro */ }
        },
        statusText(st) {
            return { ACTIVE: 'ATTIVO', PROCESSING: 'ELABORAZIONE IN CORSO', PAUSED: 'IN PAUSA', STANDBY: 'STANDBY' }[st] || st;
        },
        async controlAgent(a, body) {
            this.agentBusy = a.id;
            try {
                const { res, data } = await this.api('/api/agents/' + a.id + '/control', 'POST', body);
                this.addLog(data.message || (res.ok ? 'Comando inviato' : 'Errore'), !res.ok);
                this.toast(data.message || (res.ok ? 'Comando inviato' : 'Errore'), !res.ok);
                await this.loadAgents();
                if (this.brainOpen && this.brainId === a.id) this.loadBrain();
            } finally {
                this.agentBusy = '';
            }
        },
        togglePause(a) {
            if (!a.paused && a.id === '06' && this.positions.length &&
                !confirm(`Il Guardian protegge ${this.positions.length} posizioni aperte. Sospenderlo davvero?`)) return;
            this.controlAgent(a, { paused: !a.paused });
        },
        async removeBlock(kind, value) {
            const { res, data } = await this.api('/api/controls/blocks', 'POST', kind ? { kind, value } : { clear: true });
            if (res.ok) { this.blocks = data.blocks; this.loadAgents(); this.toast('Blocchi aggiornati'); }
        },
        blockChips() {
            const b = this.blocks || {};
            const sectorLabel = { tech: 'Tecnologia', commodities: 'Materie prime', bonds: 'Obbligazioni', energy: 'Energia', finance: 'Finanza', biotech: 'Biotech' };
            return [
                ...(b.asset_classes || []).map(v => ({ kind: 'asset', value: v, label: v === 'crypto' ? 'Crypto' : 'Azioni' })),
                ...(b.sectors || []).map(v => ({ kind: 'sector', value: v, label: sectorLabel[v] || v })),
                ...(b.symbols || []).map(v => ({ kind: 'symbol', value: v, label: v })),
            ];
        },

        // ---------- Ispeziona Cervello (drawer) ----------
        openBrain(a) {
            this.brainId = a.id; this.brain = { agent: a, thoughts: null }; this.brainOpen = true;
            this.loadBrain();
            clearInterval(this.brainTimer);
            this.brainTimer = setInterval(() => this.brainOpen ? this.loadBrain() : clearInterval(this.brainTimer), 2000);
            this.icons();
        },
        closeBrain() { this.brainOpen = false; clearInterval(this.brainTimer); },
        async loadBrain() {
            try {
                const res = await fetch('/api/agents/' + this.brainId + '/brain');
                if (res.ok && this.brainOpen) this.brain = await res.json();
            } catch (e) { /* riprova */ }
        },
        ago(ts) {
            if (!ts) return '';
            const s = Math.max(0, Math.round(Date.now() / 1000 - ts));
            return s < 60 ? s + 's fa' : s < 3600 ? Math.round(s / 60) + ' min fa' : Math.round(s / 3600) + ' h fa';
        },

        // ---------- Stanza dei Dipendenti AI ----------
        async loadChat() {
            try {
                const res = await this.fetchWithTimeout('/api/chat', {}, CHAT_TIMEOUT_MS);
                if (res.ok) { const d = await res.json(); this.chatMessages = d.messages || []; this.chatPending = d.pending || {}; this.scrollChat(); }
            } catch (e) { /* riprova */ }
        },
        personaMessages() { return this.chatMessages.filter(m => m.persona === this.persona); },
        scrollChat() { this.$nextTick(() => { const b = this.$refs.chat; if (b) b.scrollTo({ top: b.scrollHeight, behavior: 'smooth' }); }); },
        async sendChat(text) {
            const message = (text ?? this.chatInput).trim();
            if (!message || this.chatSending) return;
            const fail = (msg) => this.chatMessages.push({ id: 'err' + Date.now(), role: 'agent', persona: this.persona, verdict: 'IMPOSSIBILE',
                                                          author: this.personas[this.persona].name, text: msg });
            this.chatInput = '';
            this.chatSending = true;
            const local = { id: 'tmp' + Date.now(), role: 'user', persona: this.persona, author: 'Comandante', text: message,
                            time: new Date().toLocaleTimeString('it-IT') };
            this.chatMessages.push(local);
            this.scrollChat();
            try {
                const { res, data } = await this.api('/api/chat', 'POST', { persona: this.persona, message }, CHAT_TIMEOUT_MS);
                if (res.ok && data.reply) {
                    this.chatMessages = this.chatMessages.filter(m => m !== local);
                    this.chatMessages.push({ ...local, id: 'sent' + Date.now() }, data.reply);   // risposta subito visibile
                    this.loadChat();   // riallinea storico e proposte in sospeso, senza bloccare l'input
                    if (data.reply.change) { this.loadAgents(); this.loadSettings(); this.fetchStatus(); }
                } else {
                    fail(data.message || 'Errore di comunicazione con il dirigente.');
                }
            } catch (e) {
                fail(e.name === 'AbortError' ? `Nessuna risposta entro ${CHAT_TIMEOUT_MS / 1000} secondi: riprova.` : 'Connessione persa: ' + e.message);
            } finally {
                this.chatSending = false;   // in OGNI caso: "penso…" -> "Invia", input sbloccato
                this.scrollChat();
                this.$nextTick(() => this.$refs.cmd?.focus());
            }
        },
        verdictTone(v) {
            return { ESEGUITO: 'text-emerald-500', SCONSIGLIATO: 'text-amber-500', IMPOSSIBILE: 'text-red-500', PROPOSTA: 'text-sky-400' }[v] || 'text-indigo-400';
        },

        // ---------- toast ----------
        toasts: [],
        toast(text, error = false) {
            const t = { id: Date.now() + Math.random(), text, error };
            this.toasts.push(t);
            setTimeout(() => { this.toasts = this.toasts.filter(x => x !== t); }, 3800);
        },

        // ---------- formattazione ----------
        usd(v, signed = false) {
            if (v === null || v === undefined || isNaN(v)) return '—';
            const n = Number(v);
            const s = Math.abs(n).toLocaleString('it-IT', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
            return (signed ? (n > 0 ? '+' : n < 0 ? '−' : '') : (n < 0 ? '−' : '')) + s + ' $';
        },
        pct(v) {
            if (v === null || v === undefined || isNaN(v)) return '—';
            const n = Number(v);
            return (n > 0 ? '+' : n < 0 ? '−' : '') + Math.abs(n).toLocaleString('it-IT', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + '%';
        },
        num(v, d = 2) {
            if (v === null || v === undefined || v === '' || isNaN(v)) return '—';
            return Number(v).toLocaleString('it-IT', { minimumFractionDigits: d, maximumFractionDigits: d });
        },
        qty(v) { return Number(v).toLocaleString('it-IT', { maximumFractionDigits: 6 }); },
        tone(v) {
            if (v === null || v === undefined || isNaN(v) || Number(v) === 0) return 'text-zinc-300';
            return Number(v) > 0 ? 'text-emerald-500' : 'text-red-500';
        },
        exposurePct() {
            const eq = Number(this.account.portfolio);
            if (!eq || this.account.exposure === undefined) return '—';
            return (this.account.exposure / eq * 100).toFixed(1) + '%';
        },
        duration(min) {
            if (min === null || min === undefined) return '—';
            if (min < 60) return Math.round(min) + ' min';
            if (min < 1440) return (min / 60).toFixed(1) + ' h';
            return (min / 1440).toFixed(1) + ' g';
        },
        weight(p) {
            const eq = Number(this.account.portfolio);
            return eq ? (p.market_value / eq * 100).toFixed(1) + '% (peso)' : '—';
        },
        vetoes() { return (this.radar.recent || []).filter(r => r.status === 'REJECTED_BY_RISK').slice(0, 8); },
        otherRecent() { return (this.radar.recent || []).filter(r => r.status !== 'REJECTED_BY_RISK').slice(0, 5); },
        shortTime(iso) {
            return iso ? String(iso).replace('T', ' ').slice(11, 19) : '';
        },
        mmss(sec) {
            if (sec === null || sec === undefined) return '';
            const s = Math.max(0, Math.floor(sec));
            return String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0');
        },
        statusLabel(st) {
            return { SUBMITTED_PITCH: 'PITCH', UNDER_REVIEW: 'IN REVISIONE', APPROVED_BY_RISK: 'APPROVATA',
                     REJECTED_BY_RISK: 'VETO', EXPIRED: 'SCADUTA', EXECUTED: 'ESEGUITA' }[st] || st;
        },
        statusStyle(st, textOnly = false) {
            const map = {
                APPROVED_BY_RISK: ['border-emerald-500/30 text-emerald-500', 'text-emerald-500'],
                EXECUTED: ['border-indigo-500/40 text-indigo-400', 'text-indigo-400'],
                REJECTED_BY_RISK: ['border-red-500/30 text-red-500', 'text-red-500'],
                EXPIRED: ['border-zinc-700 text-zinc-500', 'text-zinc-500'],
            };
            const v = map[st] || ['border-amber-500/30 text-amber-400', 'text-amber-400'];
            return textOnly ? v[1] : v[0];
        },
        actionStyle(a) {
            return {
                BUY: 'border-emerald-500/30 text-emerald-500 bg-emerald-500/10',
                SELL: 'border-red-500/30 text-red-500 bg-red-500/10',
                ROTATE: 'border-indigo-500/40 text-indigo-400 bg-indigo-500/10',
            }[a] || 'border-zinc-700 text-zinc-300 bg-zinc-800/40';
        },
        verdictStyle(v) {
            return v === 'APPROVATO' ? 'text-emerald-500' : v === 'RESPINTO' ? 'text-red-500' : 'text-zinc-500';
        },
        cioTarget() {
            const c = this.cio;
            if (c.action === 'ROTATE') return `${c.sell_pct || 100}% ${c.sell_symbol} → ${c.buy_symbol}`;
            if (c.action === 'SELL') return `${c.sell_pct || 100}% ${c.sell_symbol}`;
            return c.buy_symbol || c.sell_symbol || '—';
        },
        cioDescription() {
            const c = this.cio;
            if (c.action === 'ROTATE') return `ROTATE ${c.sell_pct || 100}% ${c.sell_symbol} → ${c.buy_symbol}`;
            if (c.action === 'BUY') return `BUY ${c.buy_symbol}`;
            if (c.action === 'SELL') return `SELL ${c.sell_pct || 100}% ${c.sell_symbol}`;
            return 'HOLD';
        },

        // ---------- log ----------
        logClass(text) {
            if (/❌|Errore|🚨|🛑|VETO|BLOCCATI/.test(text)) return 'text-red-500';
            if (/✅|ORDINE ACQUISTO/.test(text)) return 'text-emerald-300/90';
            if (/⚠️|⛔|🌅|🧭/.test(text)) return 'text-amber-400';
            if (/━━━|===/.test(text)) return 'text-zinc-500';
            return 'text-zinc-400';
        },
        visibleLogs() {
            const server = this.logs
                .filter(l => l && l.id > this.clearedId)
                .map(l => ({ key: 's' + l.id, ts: l.ts, text: l.text, cls: this.logClass(l.text) }));
            const local = this.localLogs.filter(l => l.ts > this.clearedTs);
            return server.concat(local).sort((a, b) => a.ts - b.ts);
        },
        addLog(message, error = false) {
            const ts = Date.now() / 1000;
            const time = new Date().toLocaleTimeString('it-IT');
            this.localLogs.push({ key: 'l' + ts, ts, text: `[${time}] ${message}`, cls: error ? 'text-red-500' : 'text-indigo-400' });
            if (this.localLogs.length > 30) this.localLogs.shift();
        },
        clearLogs() {
            this.clearedId = this.lastLogId;
            this.clearedTs = Date.now() / 1000;
            this.localLogs = [];
        },

        // ---------- API ----------
        async fetchWithTimeout(url, options = {}, timeoutMs = 0) {
            if (!timeoutMs) return fetch(url, options);
            const ctrl = new AbortController();
            const timer = setTimeout(() => ctrl.abort(), timeoutMs);
            try {
                return await fetch(url, { ...options, signal: ctrl.signal });
            } finally {
                clearTimeout(timer);
            }
        },
        async api(url, method = 'POST', body, timeoutMs = 0) {
            const headers = { 'X-API-Key': API_TOKEN };
            if (body !== undefined) headers['Content-Type'] = 'application/json';
            const res = await this.fetchWithTimeout(url, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined }, timeoutMs);
            if (res.status === 401) { window.location.href = '/login'; }
            const data = await res.json().catch(() => ({}));
            return { res, data };
        },
        async fetchStatus() {
            if (this.fetching) return;   // niente richieste sovrapposte con il polling a 1s
            this.fetching = true;
            try {
                const res = await fetch(`/api/data?since_log=${this.lastLogId}&since_dialogue=${this.lastDialogueId}`);
                if (res.status === 401) { window.location.href = '/login'; return; }
                if (!res.ok) throw new Error(res.status);
                const data = await res.json();
                this.account = data.account || {};
                this.positions = Array.isArray(data.positions) ? data.positions : [];
                this.closedPositions = Array.isArray(data.closed_positions) ? data.closed_positions : [];
                this.bot = data.bot || { logs: [] };
                this.radar = data.radar || {};
                this.channels = this.radar.channels || {};
                this.macro = this.channels.macro || {};
                this.perf = this.bot.performance || {};
                this.cio = this.bot.cio || {};
                if (this.bot.max_positions) this.MAX_POSITIONS = this.bot.max_positions;
                this.tactical = this.bot.tactical || {};
                this.sleeves = this.bot.sleeves || {};
                this.health = this.bot.health || {};
                // Log e dialoghi arrivano in modo incrementale; riallineamento dopo un riavvio del server
                if ((data.log_head || 0) < this.lastLogId) { this.logs = []; this.lastLogId = 0; this.clearedId = 0; }
                if ((data.dialogue_head || 0) < this.lastDialogueId) { this.dialogue = []; this.lastDialogueId = 0; }
                const newLogs = this.bot.logs || [];
                if (newLogs.length) {
                    this.logs = this.logs.concat(newLogs).slice(-300);
                    this.lastLogId = newLogs[newLogs.length - 1].id;
                }
                const newDialogue = data.agent_dialogue || [];
                if (newDialogue.length) {
                    this.dialogue = this.dialogue.concat(newDialogue).slice(-100);
                    this.lastDialogueId = newDialogue[newDialogue.length - 1].id;
                }
                this.connected = true;
            } catch (e) {
                this.connected = false;
            } finally {
                this.fetching = false;
            }
        },
        streamAlive() {
            const last = this.dialogue[this.dialogue.length - 1];
            return last && (Date.now() / 1000 - last.ts) < 30;
        },
        agentColor(agent) { return agent.startsWith('Scout') ? 'text-zinc-500' : 'text-zinc-400'; },
        feed() { return this.dialogue.slice(-40).reverse(); },
        levelColor(level) {
            return { alert: 'text-amber-400', veto: 'text-red-400', ok: 'text-emerald-500', muted: 'text-zinc-500' }[level] || 'text-zinc-300';
        },
        async loadSettings() {
            try {
                const res = await fetch('/api/settings');
                if (res.status === 401) { window.location.href = '/login'; return; }
                const cfg = await res.json();
                this.envLocked = cfg.env_locked || {};
                delete cfg.env_locked;
                this.settings = cfg;
            } catch (e) { /* riprova alla prossima apertura */ }
        },
        locked(key) { return Boolean(this.envLocked[key]); },
        lockTitle(key) { return this.envLocked[key] ? `Fissato dalla variabile d'ambiente ${this.envLocked[key]} su Render` : ''; },
        addTicker() {
            const t = this.tickerInput.trim().toUpperCase();
            if (!/^[A-Z0-9.\-]{1,15}$/.test(t)) { this.flash('Ticker non valido', true); return; }
            if (!this.settings.watchlist.includes(t)) this.settings.watchlist.push(t);
            this.tickerInput = '';
        },
        removeTicker(t) { this.settings.watchlist = this.settings.watchlist.filter(x => x !== t); },
        flash(message, error = false) {
            this.notice = message; this.noticeError = error;
            clearTimeout(this._noticeTimer);
            this._noticeTimer = setTimeout(() => this.notice = '', 4000);
        },
        async saveSettings() {
            const payload = JSON.parse(JSON.stringify(this.settings));
            for (const key of Object.keys(this.envLocked)) delete payload[key];
            this.saving = true;
            try {
                const { res, data } = await this.api('/api/settings', 'POST', payload);
                if (res.ok && data.settings) {
                    this.envLocked = data.settings.env_locked || {};
                    delete data.settings.env_locked;
                    this.settings = data.settings;
                    this.flash('Impostazioni salvate');
                } else {
                    this.flash(data.message || 'Errore nel salvataggio', true);
                }
            } catch (e) {
                this.flash('Errore nel salvataggio: ' + e.message, true);
            } finally {
                this.saving = false;
            }
        },
        async forceCio() {
            this.addLog('⚡ Forza CIO richiesto');
            const { res, data } = await this.api('/api/scan');
            this.addLog(data.message || (res.ok ? 'CIO attivato' : 'Errore'), !res.ok || data.status === 'warning');
            this.toast(data.message || (res.ok ? 'CIO attivato' : 'Errore'), !res.ok || data.status === 'warning');
        },
        async toggleBot() {
            const { res, data } = await this.api('/api/toggle');
            if (res.ok) {
                this.bot.active = Boolean(data.active);
                this.addLog(data.active ? 'Bot riattivato' : 'Bot in pausa');
                this.toast(data.active ? 'Sistema riattivato' : 'Sistema in pausa');
                this.loadAgents();
            }
        },
        // ---------- scheda posizione ----------
        price(v) {
            if (v === null || v === undefined || isNaN(v)) return '—';
            const n = Number(v);
            return n.toLocaleString('it-IT', { minimumFractionDigits: 2, maximumFractionDigits: Math.abs(n) < 10 ? 6 : 2 }) + ' $';
        },
        dateTime(v) {
            if (!v) return '—';
            const d = new Date(v);
            return isNaN(d) ? String(v) : d.toLocaleString('it-IT', { dateStyle: 'short', timeStyle: 'medium' });
        },
        agentRows(a) {
            const f = (v, d = 4) => (v === null || v === undefined) ? 'N/D' : Number(v).toFixed(d);
            const q = a.agent_01_quant || {}, m = a.agent_02_micro || {}, r = a.agent_03_risk || {}, mc = a.agent_04_macro || {}, c = a.agent_05_cio || {};
            const qm = q.metrics || {};
            const g = a.agent_06_guardian || {}, ch = a.agent_07_chop || {};
            const lat = ch.latency_ms || {};
            const chopTxt = ((ch.scouts || []).join(' · ') || 'nessuno Scout attivato')
                + (lat.stage1 != null ? ` · latenze S1 ${lat.stage1}ms / S2 ${lat.stage2}ms / S3 ${lat.stage3}ms` : '');
            return [
                { name: '#1 Quant', score: q.score ?? '—', detail: `Hurst ${f(qm.hurst_exponent)} · GARCH ${f(qm.garch_vol_pct)}% · Z ${f(qm.z_score, 2)} · ${q.signal || ''}` },
                { name: '#2 Micro', score: m.score ?? '—', detail: `VPIN ${f(m.vpin)} · OFI ${f(m.ofi)} · ${m.signal || ''}` },
                { name: '#3 Risk', score: r.score ?? '—', detail: `${r.approved ? 'Approvato' : 'Respinto'} · ${r.reason || ''}` },
                { name: '#4 Macro', score: mc.score ?? '—', detail: `Stress ${mc.stress_level || 'N/D'} · ${mc.approved ? 'Approvato' : 'Respinto'}` },
                { name: '#5 CIO', score: c.score ?? '—', detail: `${c.decision || ''} · ${c.reason || ''}` },
                { name: '#6 Guardian', score: g.approved == null ? '—' : (g.approved ? 'OK' : 'VETO'), detail: g.reason || '' },
                { name: '#7 CHOP', score: (ch.scouts || []).length + ' scout', detail: chopTxt },
            ];
        },
        async openPosition(p) {
            this.posSymbol = p.symbol; this.posDetail = null; this.posError = ''; this.posNotice = '';
            this.showPosition = true; this.posLoading = true;
            try {
                const res = await fetch('/api/positions/' + encodeURIComponent(p.symbol));
                if (res.status === 401) { window.location.href = '/login'; return; }
                const data = await res.json().catch(() => ({}));
                if (!res.ok) { this.posError = data.message || ('Errore ' + res.status); return; }
                this.posDetail = data;
            } catch (e) {
                this.posError = 'Errore di rete: ' + e.message;
            } finally {
                this.posLoading = false;
            }
        },
        async sellNow() {
            const sym = this.posDetail?.position?.symbol || this.posSymbol;
            if (!sym || !confirm(`Vendere SUBITO l'intera posizione ${sym} a mercato?`)) return;
            this.selling = true;
            try {
                const { res, data } = await this.api('/api/positions/' + encodeURIComponent(sym) + '/close');
                this.posNotice = data.message || (res.ok ? 'Vendita inviata' : 'Errore'); this.posNoticeError = !res.ok;
                this.addLog(this.posNotice, !res.ok);
                if (res.ok) { this.fetchStatus(); setTimeout(() => { this.showPosition = false; }, 1200); }
            } finally {
                this.selling = false;
            }
        },

        // 🛡️ Rischio Zero: vende il 50% a mercato e porta lo stop del resto a breakeven + commissioni
        canDeRisk(p) { return p && p.unrealized_pl > 0 && !p.scaled_out && !String(p.side || '').includes('SHORT'); },
        async deRisk(p) {
            const sym = p?.symbol;
            if (!sym || this.deRisking) return;
            if (!confirm(`Attivare RISCHIO ZERO su ${sym}?\n\n• vende subito il 50% a mercato\n• porta lo stop del restante 50% a breakeven + commissioni\n• il resto resta gestito dal Guardian con il Trailing ATR Stop`)) return;
            this.deRisking = sym;
            try {
                const { res, data } = await this.api('/api/position/de-risk', 'POST', { symbol: sym });
                const msg = data.message || (res.ok ? 'Rischio Zero attivato' : 'Errore');
                this.addLog('🛡️ ' + msg, !res.ok);
                if (this.showPosition) { this.posNotice = msg; this.posNoticeError = !res.ok; }
                if (res.ok) this.fetchStatus();
            } finally {
                this.deRisking = '';
            }
        },

        // ---------- audit agenti & revisioni ----------
        async loadAudit() {
            try {
                const res = await fetch('/api/audit');
                if (res.ok) this.audit = await res.json();
            } catch (e) { /* riprova al prossimo giro */ }
        },
        auditRejected() {
            const rows = this.audit.rejected?.rows || [];
            return this.auditStage ? rows.filter(r => r.stage === this.auditStage) : rows;
        },
        agentVotes(a) {
            a = a || {};
            const sc = (x, ok = 60) => x?.score == null ? { value: '—', cls: 'text-zinc-500' }
                : { value: Number(x.score).toFixed(1), cls: x.score >= ok ? 'text-emerald-500' : 'text-zinc-300' };
            const ap = (x) => x?.approved == null ? { value: '—', cls: 'text-zinc-500' }
                : { value: x.approved ? 'OK' : 'VETO', cls: x.approved ? 'text-emerald-500' : 'text-red-500' };
            const risk = a.agent_03_risk;
            return [
                { name: '#1 Quant', ...sc(a.agent_01_quant) },
                { name: '#2 Micro', ...sc(a.agent_02_micro, 50) },
                { name: '#3 Risk', ...(risk ? { value: (risk.approved ? 'OK ' : 'VETO ') + (risk.score != null ? Number(risk.score).toFixed(0) : ''), cls: risk.approved ? 'text-emerald-500' : 'text-red-500' } : ap(risk)) },
                { name: '#4 Macro', ...sc(a.agent_04_macro, 50) },
                { name: '#5 CIO', value: a.agent_05_cio ? (a.agent_05_cio.decision + ' ' + (a.agent_05_cio.score ?? '')) : '—', cls: a.agent_05_cio?.decision === 'BUY' ? 'text-emerald-500' : 'text-zinc-300' },
                { name: '#6 Guardian', ...ap(a.agent_06_guardian) },
                { name: '#7 CHOP', value: a.agent_07_chop ? ((a.agent_07_chop.scouts || []).length + ' scout' + (a.agent_07_chop.latency_ms ? ' · ' + a.agent_07_chop.latency_ms.stage3 + 'ms' : '')) : '—', cls: 'text-zinc-300' },
            ];
        },

        // ---------- storico offline ----------
        openHistory() { this.showHistory = true; this.loadHistory(); },
        async loadHistory() {
            this.historyLoading = true;
            try {
                const res = await fetch('/api/history?offline=' + (this.historyOffline ? '1' : '0'));
                if (res.status === 401) { window.location.href = '/login'; return; }
                const data = await res.json().catch(() => ({}));
                this.historyRows = Array.isArray(data.executions) ? data.executions : [];
            } catch (e) {
                this.historyRows = [];
            } finally {
                this.historyLoading = false;
            }
        },
        historySummary() {
            const rows = this.historyRows;
            const pnl = rows.reduce((s, h) => s + (Number(h.realized_pnl) || 0), 0);
            return `${rows.length} operazioni${this.historyOffline ? ' eseguite in tua assenza' : ''} · PnL realizzato ${this.usd(pnl, true)}`;
        },
        rationaleText(h) {
            const r = h.rationale || {};
            const a = r.agents || r.agents_at_exit;
            const parts = [];
            if (a) parts.push(`Q ${a.agent_01_quant?.score ?? '—'} · M ${a.agent_02_micro?.score ?? '—'} · R ${a.agent_03_risk?.score ?? '—'} · Macro ${a.agent_04_macro?.score ?? '—'} · CIO ${a.agent_05_cio?.score ?? '—'}`
                + (a.agent_06_guardian?.approved != null ? ` · Guardian ${a.agent_06_guardian.approved ? 'OK' : 'VETO'}` : '')
                + (a.agent_07_chop?.scouts?.length ? ` · ${a.agent_07_chop.scouts.length} scout` : ''));
            if (r.desk_cio) parts.push(`convinzione ${r.desk_cio.conviction}: ${r.desk_cio.reason || ''}`);
            if (r.exit_reason) parts.push(r.exit_reason);
            return parts.join(' — ') || h.note || '—';
        },
        async liquidate() {
            if (!confirm('🚨 PANIC: annullare gli ordini, chiudere TUTTE le posizioni a mercato e mettere il bot in pausa?')) return;
            const { res, data } = await this.api('/api/liquidate');
            this.addLog(data.message || 'Liquidazione inviata', !res.ok);
            this.toast(data.message || 'Liquidazione inviata', !res.ok);
            this.fetchStatus();
        },
    };
}
