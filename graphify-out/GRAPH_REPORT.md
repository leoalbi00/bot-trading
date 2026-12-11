# Graph Report - bot-trading  (2026-12-11)

## Corpus Check
- 51 files · ~93,467 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 6 file(s) not represented in the graph (top: (none) 4, .css 2)

## Summary
- 1398 nodes · 3105 edges · 82 communities (63 shown, 19 thin omitted)
- Extraction: 97% EXTRACTED · 3% INFERRED · 0% AMBIGUOUS · INFERRED: 98 edges (avg confidence: 0.87)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `7d3e8f85`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- start_background_threads
- MacroSentimentAgent
- trading_core.py
- turbo.py
- log_message
- Any
- normalize_symbol
- PitchAuditRegister
- DynamicUniverseScreener
- _chat_context
- ask_desk_cio
- HyperQuantAgent
- InstitutionalRiskAgent
- quant_core.py
- run_scout_swarm
- MicrostructureAgent
- graphify.yml
- PortfolioGuardianAgent
- ChopWatchdog
- pandas
- micro_scout
- test_day_trader.py
- snapshot_state
- ScoutSwarm
- api_position_de_risk
- pitch_audit
- CIOStrategistAgent
- env_overrides
- read_json_file
- clamp_stop_pct
- risk_limits
- coo_agent.py
- run_trading_cycle
- core_allocation.py
- get_config
- command_center.py
- universe_screener.py
- get_config
- chat
- _validate_config
- _decide
- pipeline_diagnosis
- turbo_week.py
- package.json
- test_sleeves.py
- parse_command
- initial_capital
- gate_risk_atr
- Piano di riorganizzazione del bot
- Any
- universe_chunk
- _build_logger
- typing
- QuantitativeTradingCore
- apply_trend_rank
- segment_matches
- quant_engine
- detectors.py
- git_sync_status.sh
- fix_and_run.sh
- start_background.sh
- stop_background.sh
- app.py
- test_order_history.py
- .process_scout_stream
- panic_buyer.py
- now_local
- test_day_trader.py
- risk_committee
- numpy
- _warn_throttled
- week_state
- test_closed_market_mode.py
- build_scout_payload
- datetime
- api_position_close
- rebalance_safe
- _fallback_thesis

## God Nodes (most connected - your core abstractions)
1. `run_trading_cycle()` - 53 edges
2. `normalize_symbol()` - 53 edges
3. `get_config()` - 45 edges
4. `log_message()` - 44 edges
5. `run_scout_swarm()` - 36 edges
6. `QuantitativeTradingCore` - 29 edges
7. `now_local()` - 26 edges
8. `agent_say()` - 26 edges
9. `validate_desk_decision()` - 26 edges
10. `is_crypto()` - 24 edges

## Surprising Connections (you probably didn't know these)
- `Dati e affidabilità` --references--> `log_message()`  [INFERRED]
  docs/PIANO_RIORGANIZZAZIONE.md → app.py
- `Organizzazione del codice` --references--> `run_trading_cycle()`  [INFERRED]
  docs/PIANO_RIORGANIZZAZIONE.md → app.py
- `Organizzazione del codice` --references--> `_decide()`  [INFERRED]
  docs/PIANO_RIORGANIZZAZIONE.md → command_center.py
- `Organizzazione del codice` --references--> `run_scout_swarm()`  [INFERRED]
  docs/PIANO_RIORGANIZZAZIONE.md → trading_core.py
- `5. Nuova organizzazione degli agenti` --references--> `validate_desk_decision()`  [INFERRED]
  docs/PIANO_RIORGANIZZAZIONE.md → trading_core.py

## Import Cycles
- None detected.

## Communities (82 total, 19 thin omitted)

### Community 0 - "start_background_threads"
Cohesion: 0.15
Nodes (7): background_loop(), chop_loop(), ensure_background_threads(), guardian_loop(), keep_alive_loop(), keep_alive_url(), start_background_threads()

### Community 1 - "MacroSentimentAgent"
Cohesion: 0.08
Nodes (5): build_news_prompt(), _epoch(), MacroSentimentAgent, NewsRadar, test_negative_news_stays_a_veto()

### Community 2 - "trading_core.py"
Cohesion: 0.04
Nodes (20): account_after_buy(), _alpaca_minute_bars(), cancel_order(), cio_inbox(), dialogue_head(), dynamic_volume_spikes(), get_dashboard_password(), get_secret_key() (+12 more)

### Community 3 - "turbo.py"
Cohesion: 0.20
Nodes (6): choose_contract(), direction(), entry_due(), odds(), test_turbo_direction_and_contract_within_budget(), test_turbo_odds_from_simulated_closes()

### Community 4 - "log_message"
Cohesion: 0.09
Nodes (26): api_liquidate(), daytrade_loop(), daytrade_tick(), dt_check(), dt_flatten(), _dt_order(), _dt_side(), fetch_open_positions() (+18 more)

### Community 5 - "Any"
Cohesion: 0.17
Nodes (3): _clip(), COOAgent, WebResearch

### Community 6 - "normalize_symbol"
Cohesion: 0.10
Nodes (16): _find(), _gstate_read(), _gstate_write(), guardian_evaluate(), guardian_peak(), guardian_position_state(), guardian_prune(), guardian_record_exit() (+8 more)

### Community 7 - "PitchAuditRegister"
Cohesion: 0.15
Nodes (5): _key(), _num(), PitchAuditRegister, bucket(), _rate()

### Community 8 - "DynamicUniverseScreener"
Cohesion: 0.08
Nodes (6): DynamicUniverseScreener, test_alpaca_assets_read_as_raw_json(), option_quotes(), spy_5min_bars(), _TimeoutAdapter, with_http_timeout()

### Community 9 - "_chat_context"
Cohesion: 0.18
Nodes (10): account_with_pnl(), api_data(), api_position_detail(), cached(), _chat_context(), _find_position(), get_open_positions(), positions_with_allocation() (+2 more)

### Community 10 - "ask_desk_cio"
Cohesion: 0.18
Nodes (8): ask_desk_cio(), _ask_gemini(), _ask_groq(), _audit_stages(), _clean_number(), _clean_score(), parse_broker_json(), parse_desk_decision()

### Community 11 - "HyperQuantAgent"
Cohesion: 0.14
Nodes (3): HyperQuantAgent, neg_log_likelihood(), variance_path()

### Community 14 - "run_scout_swarm"
Cohesion: 0.07
Nodes (25): _audit_safe(), _close(), crypto_fear_greed(), crypto_order_books(), _daily_frames(), desk_universe(), _download(), foreign_markets_snapshot() (+17 more)

### Community 16 - "graphify.yml"
Cohesion: 0.10
Nodes (20): concurrency, cancel-in-progress, group, jobs, update-graph, name, on, push (+12 more)

### Community 17 - "PortfolioGuardianAgent"
Cohesion: 0.12
Nodes (6): PortfolioGuardianAgent, _usd(), test_backtest_vix_exit_matches_guardian_rule(), test_guardian_moves_stop_to_breakeven_after_one_r(), test_guardian_trend_break_exit(), test_small_vix_rise_is_not_a_news_shock()

### Community 18 - "ChopWatchdog"
Cohesion: 0.06
Nodes (13): ChopWatchdog, _long_pitch(), _ok_gate(), test_cio_prompt_accepts_unknown_vwap(), test_cio_prompt_fits_groq_free_tier_with_many_pitches(), test_groq_guard_not_blocked_by_abandoned_slow_calls(), test_idle_scouts_are_not_stalled(), test_news_llm_limit_matches_measured_groq_latency() (+5 more)

### Community 19 - "pandas"
Cohesion: 0.12
Nodes (8): core_returns(), mix(), stats(), main(), simulate(), ema(), rolling_max(), rolling_min()

### Community 20 - "micro_scout"
Cohesion: 0.07
Nodes (17): atr_pct(), beta_correlation(), classify_score(), completed_bars(), compute_indicators(), get_indicators(), guardian_atr(), guardian_atr_info() (+9 more)

### Community 21 - "test_day_trader.py"
Cohesion: 0.09
Nodes (20): check_due(), check_minutes(), decide(), exposure_fraction(), noise_bands(), session_frames(), shares_for(), snapshot_at() (+12 more)

### Community 22 - "snapshot_state"
Cohesion: 0.12
Nodes (14): agents_snapshot(), block_reason(), blocks_text(), brief_state_text(), _clean(), logs(), diagnosis_lines(), filter_inbox() (+6 more)

### Community 24 - "api_position_de_risk"
Cohesion: 0.15
Nodes (10): api_position_de_risk(), execute_sell(), guardian_tick(), journal_operation(), radar_loop(), record_sell(), request_cio(), close_position_pct() (+2 more)

### Community 25 - "pitch_audit"
Cohesion: 0.15
Nodes (11): audit_board(), fallback_votes(), _audit_close(), _chop_health(), _db(), last_entry_execution(), list_executions(), pitch_audit() (+3 more)

### Community 26 - "CIOStrategistAgent"
Cohesion: 0.13
Nodes (5): build_buy_thesis(), CIOStrategistAgent, ofi_to_score(), test_full_portfolio_is_not_a_veto_so_no_cooldown(), test_trade_is_possible_without_news()

### Community 27 - "env_overrides"
Cohesion: 0.25
Nodes (5): settings(), config_sources(), env_overrides(), _parse_env_value(), public_config()

### Community 28 - "read_json_file"
Cohesion: 0.14
Nodes (9): current_drawdown(), drawdown_controller(), _intraday_equity_peak(), load_state(), read_json_file(), _review_context(), save_state(), win_rates() (+1 more)

### Community 29 - "clamp_stop_pct"
Cohesion: 0.12
Nodes (9): clamp_stop_pct(), allocation_pct_for_score(), available_funds(), buy_budget(), _desk_cio_prompt_text(), desk_limits(), _fmt_pct(), max_exposure_pct() (+1 more)

### Community 30 - "risk_limits"
Cohesion: 0.10
Nodes (14): conviction_factor(), drawdown_scale(), regime_scale(), risk_limits(), size_trade(), stop_pct(), test_crypto_cap(), test_drawdown_scale() (+6 more)

### Community 31 - "coo_agent.py"
Cohesion: 0.16
Nodes (4): parse_news_assessment(), _public_url(), _retry_after(), _strip_html()

### Community 32 - "run_trading_cycle"
Cohesion: 0.10
Nodes (14): deploy_liquidity(), describe_decision(), execute_buy(), position_open_risk(), rebalance_core(), run_trading_cycle(), set_ai_analysis(), buy_thesis_for() (+6 more)

### Community 33 - "core_allocation.py"
Cohesion: 0.14
Nodes (11): is_core(), rebalance(), satellite_account(), split_positions(), target_value(), 2. Criticità trovate, Capitale e rischio, Dati e affidabilità (+3 more)

### Community 34 - "get_config"
Cohesion: 0.20
Nodes (11): enabled(), bot_account(), core_spy_pct(), fetch_bot_positions(), sleeve_values(), test_swing_never_sees_tactical_positions_or_capital(), test_tactical_off_with_core_spy_or_zero(), test_swing_account_and_positions_in_the_cycle() (+3 more)

### Community 35 - "command_center.py"
Cohesion: 0.18
Nodes (11): _agent(), build_system_prompt(), chat_history(), _coo_tools(), rejected(), _fn(), _groq_client(), _llm_chat() (+3 more)

### Community 37 - "get_config"
Cohesion: 0.20
Nodes (20): test_cio_cannot_buy_tactical_symbols(), test_pending_buys_count_toward_the_position_limit(), account(), buy(), desk(), holding(), pitch(), test_ai_cannot_choose_the_size() (+12 more)

### Community 38 - "chat"
Cohesion: 0.14
Nodes (9): _apply(), chat(), describe_command(), fallback_reply(), local_reply(), _precheck(), _propose(), _push() (+1 more)

### Community 39 - "_validate_config"
Cohesion: 0.20
Nodes (7): test_defaults_are_the_chosen_split_and_validated(), _load_config(), _read_config_file(), repo_defaults(), _save_config(), update_config(), _validate_config()

### Community 40 - "_decide"
Cohesion: 0.24
Nodes (9): clear_blocks(), _decide(), _default_state(), is_paused(), _load(), _save(), set_agent(), set_block() (+1 more)

### Community 41 - "pipeline_diagnosis"
Cohesion: 0.17
Nodes (6): _ago(), pipeline_diagnosis(), radar_snapshot(), _reason_key(), _registry_data(), _registry_view()

### Community 42 - "turbo_week.py"
Cohesion: 0.14
Nodes (10): build_pool(), five_minute_sessions(), option_value(), simulate(), bs(), day_candidates(), main(), run() (+2 more)

### Community 43 - "package.json"
Cohesion: 0.29
Nodes (9): dependencies, clsx@^2.1.1, framer-motion@^14.0.0, lightweight-charts@^5.2.1, lucide@^1.52.0, clsx, framer-motion, lightweight-charts (+1 more)

### Community 44 - "test_sleeves.py"
Cohesion: 0.09
Nodes (13): funding_need(), rebalance_order(), safe_target(), swing_account(), validate_split(), sleeve_cash(), broker(), Orders (+5 more)

### Community 45 - "parse_command"
Cohesion: 0.33
Nodes (4): propose(), normalize_command(), parse_command(), _rule_parse()

### Community 46 - "initial_capital"
Cohesion: 0.25
Nodes (4): account_balance_for_agents(), equity_drawdown_pct(), initial_capital(), pnl_summary()

### Community 47 - "gate_risk_atr"
Cohesion: 0.14
Nodes (7): hard_stop_pct(), alpaca_order_symbol(), dynamic_stop_pct(), gate_risk_atr(), is_tradable(), submit_notional_buy(), to_alpaca_symbol()

### Community 48 - "Piano di riorganizzazione del bot"
Cohesion: 0.14
Nodes (13): 1. In breve, 3. Strategie: cosa dicono gli studi, 3a. Metà "trading" (giorni-settimane): trend e momentum, 3b. Metà "day trading" (dentro la giornata, tutto chiuso entro le 15:55 di New York), 4. Divisione 50% / 50%, 5. Nuova organizzazione degli agenti, 6. Riorganizzazione del codice, 7. Grafica "a prova di bambino" (+5 more)

### Community 49 - "Any"
Cohesion: 0.18
Nodes (4): age_assessment(), conviction_strength(), _fmt(), symbol_key()

### Community 50 - "universe_chunk"
Cohesion: 0.14
Nodes (10): test_closed_market_buy_goes_to_opening_list_only_in_preparation(), test_old_opening_candidates_expire(), test_opening_candidates_are_remembered_and_forgotten(), opening_candidates(), _prepare_for_opening(), release_memory(), remember_opening_candidate(), universe_chunk() (+2 more)

### Community 52 - "typing"
Cohesion: 0.13
Nodes (4): open_risk_usd(), trend_up_confirmed(), test_one_close_below_ema100_does_not_flip_the_regime(), test_open_risk_of_a_runner_is_smaller()

### Community 53 - "QuantitativeTradingCore"
Cohesion: 0.20
Nodes (4): dummy_ohlcv(), main(), QuantitativeTradingCore, test_pipeline_buys_a_trending_stock_without_news()

### Community 54 - "apply_trend_rank"
Cohesion: 0.33
Nodes (4): test_rank_is_computed_on_the_universe(), test_score_outside_trend_never_enters(), apply_trend_rank(), trend_score()

### Community 55 - "segment_matches"
Cohesion: 0.40
Nodes (3): sector_of(), _segment_impact(), segment_matches()

### Community 56 - "quant_engine"
Cohesion: 0.15
Nodes (7): news(), chop_audit(), earnings_within(), events_for_agents(), guardian_signals(), _ofi_exit_signal(), quant_engine()

### Community 57 - "detectors.py"
Cohesion: 0.20
Nodes (9): _atr(), breakout(), hurst_exponent(), mean_reversion(), orderbook(), _signal(), volatility(), volume() (+1 more)

### Community 65 - "app.py"
Cohesion: 0.08
Nodes (29): _agent_feeds(), api_agent_brain(), api_agent_control(), api_agents(), api_audit(), api_blocks(), api_chat(), api_chat_history() (+21 more)

### Community 67 - "test_order_history.py"
Cohesion: 0.21
Nodes (6): FakeAlpaca, test_api_orders_requires_token_and_validates_date(), test_order_history_classifies_core_bot_and_manual(), test_order_history_filters_symbol_and_returns_none_without_alpaca(), get_api_token(), order_history()

### Community 69 - "panic_buyer.py"
Cohesion: 0.22
Nodes (6): entry_amount(), episode(), exit_reason(), sessions_between(), test_panic_episode_rebuilt_from_orders(), test_panic_exit_rules()

### Community 70 - "now_local"
Cohesion: 0.17
Nodes (9): test_trend_features_ignore_illiquid_and_todays_bar(), completed_daily_close(), _ema(), get_daily_bars(), guardian_trend_break(), macro_channel(), now_local(), timeframe_trend() (+1 more)

### Community 71 - "test_day_trader.py"
Cohesion: 0.18
Nodes (7): live(), Recorder, _session(), test_option_positions_never_reach_the_swing(), test_panic_entry_rules(), test_tick_closes_before_the_bell_and_leftovers_at_open(), test_tick_does_nothing_when_market_closed_or_disabled()

### Community 72 - "risk_committee"
Cohesion: 0.15
Nodes (7): _finnhub_headlines(), gate_quant_ensemble(), gate_sentiment_compliance(), gate_technical_liquidity(), get_recent_news(), risk_committee(), sentiment_score()

### Community 73 - "numpy"
Cohesion: 0.16
Nodes (12): daily_index(), effective_stop(), enter(), entries_allocator(), entries_current(), exits_trend(), load_data(), Market (+4 more)

### Community 74 - "_warn_throttled"
Cohesion: 0.25
Nodes (5): groq_news_llm(), market_session(), _no_ai_keys(), _resolve_provider(), _warn_throttled()

### Community 75 - "week_state"
Cohesion: 0.29
Nodes (4): week_start(), week_state(), test_turbo_week_cash_from_orders_and_target_lock(), turbo_orders()

### Community 76 - "test_closed_market_mode.py"
Cohesion: 0.25
Nodes (4): test_closed_market_universe_includes_stocks_only_in_preparation(), test_default_is_preparation_and_values_are_validated(), test_foreign_markets_snapshot_reports_daily_change(), test_render_variable_overrides_the_mode()

### Community 77 - "build_scout_payload"
Cohesion: 0.33
Nodes (3): build_scout_payload(), looks_crypto(), normalize_ohlcv()

## Knowledge Gaps
- **19 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `QuantitativeTradingCore` connect `QuantitativeTradingCore` to `MacroSentimentAgent`, `trading_core.py`, `.process_scout_stream`, `quant_core.py`, `MicrostructureAgent`, `PortfolioGuardianAgent`, `ChopWatchdog`, `Any`, `ScoutSwarm`, `quant_engine`, `CIOStrategistAgent`?**
  _High betweenness centrality (0.074) - this node is a cross-community bridge._
- **Are the 2 inferred relationships involving `run_trading_cycle()` (e.g. with `api_trigger()` and `Organizzazione del codice`) actually correct?**
  _`run_trading_cycle()` has 2 INFERRED edges - model-reasoned connections that need verification._
- **Should `MacroSentimentAgent` be split into smaller, more focused modules?**
  _Cohesion score 0.08194905869324474 - nodes in this community are weakly interconnected._
- **Why does `validate_desk_decision()` connect `get_config` to `run_trading_cycle`, `core_allocation.py`, `trading_core.py`, `get_config`, `normalize_symbol`, `datetime`, `run_scout_swarm`, `Piano di riorganizzazione del bot`, `snapshot_state`, `clamp_stop_pct`, `risk_limits`?**
  _High betweenness centrality (0.042) - this node is a cross-community bridge._
- **Are the 13 inferred relationships involving `log_message()` (e.g. with `api_orders()` and `api_position_de_risk()`) actually correct?**
  _`log_message()` has 13 INFERRED edges - model-reasoned connections that need verification._
- **Should `trading_core.py` be split into smaller, more focused modules?**
  _Cohesion score 0.041364296081277216 - nodes in this community are weakly interconnected._
- **Why does `DynamicUniverseScreener` connect `DynamicUniverseScreener` to `trading_core.py`, `universe_screener.py`, `test_day_trader.py`, `test_closed_market_mode.py`, `universe_chunk`?**
  _High betweenness centrality (0.040) - this node is a cross-community bridge._