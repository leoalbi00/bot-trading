# Graph Report - bot-trading  (2026-12-11)

## Corpus Check
- 51 files · ~93,580 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 6 file(s) not represented in the graph (top: (none) 4, .css 2)

## Summary
- 1399 nodes · 3109 edges · 78 communities (60 shown, 18 thin omitted)
- Extraction: 97% EXTRACTED · 3% INFERRED · 0% AMBIGUOUS · INFERRED: 98 edges (avg confidence: 0.87)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `c48f3535`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- start_background_threads
- MacroSentimentAgent
- trading_core.py
- turbo.py
- log_message
- test_sleeves.py
- _gstate_read
- coo_agent.py
- DynamicUniverseScreener
- _chat_context
- pandas
- HyperQuantAgent
- InstitutionalRiskAgent
- quant_core.py
- run_scout_swarm
- MicrostructureAgent
- graphify.yml
- PortfolioGuardianAgent
- ChopWatchdog
- agents/__init__.py
- micro_scout
- test_day_trader.py
- snapshot_state
- ScoutSwarm
- run_trading_cycle
- pitch_audit
- CIOStrategistAgent
- _coo_tools
- read_json_file
- clamp_stop_pct
- risk_limits
- snapshot_state
- log_message
- core_allocation.py
- get_config
- command_center.py
- swarm_baskets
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
- _secret
- _build_logger
- rebalance_core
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
- consumer
- panic_buyer.py
- now_local
- test_day_trader.py
- numpy
- week_state
- test_closed_market_mode.py
- build_scout_payload
- agent_03_risk.py
- agent_say

## God Nodes (most connected - your core abstractions)
1. `run_trading_cycle()` - 53 edges
2. `normalize_symbol()` - 53 edges
3. `get_config()` - 46 edges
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

## Communities (78 total, 18 thin omitted)

### Community 0 - "start_background_threads"
Cohesion: 0.12
Nodes (9): background_loop(), chop_loop(), daytrade_loop(), ensure_background_threads(), guardian_loop(), keep_alive_loop(), keep_alive_url(), start_background_threads() (+1 more)

### Community 1 - "MacroSentimentAgent"
Cohesion: 0.07
Nodes (6): build_news_prompt(), _epoch(), MacroSentimentAgent, NewsRadar, parse_news_assessment(), test_negative_news_stays_a_veto()

### Community 2 - "trading_core.py"
Cohesion: 0.05
Nodes (23): _alpaca_minute_bars(), ask_desk_cio(), _ask_gemini(), _ask_groq(), cancel_order(), cio_inbox(), _clean_number(), _clean_score() (+15 more)

### Community 3 - "turbo.py"
Cohesion: 0.20
Nodes (6): choose_contract(), direction(), entry_due(), odds(), test_turbo_direction_and_contract_within_budget(), test_turbo_odds_from_simulated_closes()

### Community 4 - "log_message"
Cohesion: 0.09
Nodes (19): daytrade_tick(), dt_check(), dt_flatten(), _dt_order(), _dt_side(), _find(), _hhmm(), panic_entry() (+11 more)

### Community 5 - "test_sleeves.py"
Cohesion: 0.13
Nodes (8): sleeve_cash(), broker(), Orders, test_day_trade_positions_do_not_count_as_cash(), test_idle_cash_goes_into_the_index(), test_swing_buy_sells_just_enough_index_first(), test_swing_quota_has_no_regime_brake_except_panic(), desk_limits()

### Community 6 - "_gstate_read"
Cohesion: 0.16
Nodes (8): _fallback_thesis(), _gstate_read(), _gstate_write(), guardian_position_state(), guardian_prune(), guardian_record_exit(), guardian_register_entry(), _thesis_fields()

### Community 7 - "coo_agent.py"
Cohesion: 0.05
Nodes (13): _clip(), COOAgent, _public_url(), _retry_after(), _strip_html(), WebResearch, _key(), _num() (+5 more)

### Community 8 - "DynamicUniverseScreener"
Cohesion: 0.08
Nodes (6): DynamicUniverseScreener, test_alpaca_assets_read_as_raw_json(), option_quotes(), spy_5min_bars(), _TimeoutAdapter, with_http_timeout()

### Community 9 - "_chat_context"
Cohesion: 0.18
Nodes (10): account_with_pnl(), api_data(), api_position_detail(), cached(), _chat_context(), _find_position(), get_open_positions(), positions_with_allocation() (+2 more)

### Community 10 - "pandas"
Cohesion: 0.24
Nodes (5): mix(), ema(), rolling_max(), rolling_min(), trades()

### Community 11 - "HyperQuantAgent"
Cohesion: 0.14
Nodes (3): HyperQuantAgent, neg_log_likelihood(), variance_path()

### Community 14 - "run_scout_swarm"
Cohesion: 0.07
Nodes (28): test_closed_market_buy_goes_to_opening_list_only_in_preparation(), test_old_opening_candidates_expire(), test_opening_candidates_are_remembered_and_forgotten(), _audit_safe(), _close(), crypto_fear_greed(), crypto_order_books(), _daily_frames() (+20 more)

### Community 16 - "graphify.yml"
Cohesion: 0.10
Nodes (20): concurrency, cancel-in-progress, group, jobs, update-graph, name, on, push (+12 more)

### Community 17 - "PortfolioGuardianAgent"
Cohesion: 0.11
Nodes (6): PortfolioGuardianAgent, _usd(), test_backtest_vix_exit_matches_guardian_rule(), test_guardian_moves_stop_to_breakeven_after_one_r(), test_guardian_trend_break_exit(), test_small_vix_rise_is_not_a_news_shock()

### Community 18 - "ChopWatchdog"
Cohesion: 0.06
Nodes (11): ChopWatchdog, _long_pitch(), _ok_gate(), test_cio_prompt_accepts_unknown_vwap(), test_cio_prompt_fits_groq_free_tier_with_many_pitches(), test_groq_guard_not_blocked_by_abandoned_slow_calls(), test_idle_scouts_are_not_stalled(), test_news_llm_limit_matches_measured_groq_latency() (+3 more)

### Community 20 - "micro_scout"
Cohesion: 0.06
Nodes (18): atr_pct(), beta_correlation(), classify_score(), completed_bars(), compute_indicators(), get_indicators(), guardian_atr(), guardian_atr_info() (+10 more)

### Community 21 - "test_day_trader.py"
Cohesion: 0.13
Nodes (12): check_due(), check_minutes(), decide(), exposure_fraction(), shares_for(), load_minutes(), main(), simulate() (+4 more)

### Community 22 - "snapshot_state"
Cohesion: 0.16
Nodes (10): api_agent_brain(), agents_snapshot(), blocks_text(), _clean(), logs(), diagnosis_lines(), _fmt(), live_state_text() (+2 more)

### Community 24 - "run_trading_cycle"
Cohesion: 0.09
Nodes (20): api_position_de_risk(), deploy_liquidity(), describe_decision(), execute_sell(), guardian_tick(), journal_operation(), position_open_risk(), radar_loop() (+12 more)

### Community 25 - "pitch_audit"
Cohesion: 0.13
Nodes (12): audit_board(), fallback_votes(), _audit_close(), _audit_stages(), _chop_health(), _db(), last_entry_execution(), list_executions() (+4 more)

### Community 26 - "CIOStrategistAgent"
Cohesion: 0.15
Nodes (5): build_buy_thesis(), CIOStrategistAgent, ofi_to_score(), test_full_portfolio_is_not_a_veto_so_no_cooldown(), test_trade_is_possible_without_news()

### Community 27 - "_coo_tools"
Cohesion: 0.22
Nodes (6): _coo_tools(), rejected(), settings(), _fn(), _ticker_detail(), public_config()

### Community 28 - "read_json_file"
Cohesion: 0.14
Nodes (9): current_drawdown(), drawdown_controller(), _intraday_equity_peak(), load_state(), read_json_file(), _review_context(), save_state(), win_rates() (+1 more)

### Community 29 - "clamp_stop_pct"
Cohesion: 0.09
Nodes (12): allocation_pct_for_score(), available_funds(), build_desk_cio_prompt(), buy_budget(), _desk_cio_prompt_text(), estimate_tokens(), _fmt_pct(), gate_quant_ensemble() (+4 more)

### Community 30 - "risk_limits"
Cohesion: 0.08
Nodes (18): conviction_factor(), drawdown_scale(), open_risk_usd(), regime_scale(), risk_limits(), size_trade(), stop_pct(), trend_up_confirmed() (+10 more)

### Community 31 - "snapshot_state"
Cohesion: 0.33
Nodes (4): block_reason(), filter_inbox(), snapshot_state(), pitch_conviction()

### Community 32 - "log_message"
Cohesion: 0.13
Nodes (14): api_liquidate(), execute_buy(), fetch_open_positions(), fund_from_safe(), get_account_summary(), log_message(), rebalance_safe(), record_sell() (+6 more)

### Community 33 - "core_allocation.py"
Cohesion: 0.14
Nodes (11): is_core(), rebalance(), satellite_account(), split_positions(), target_value(), 2. Criticità trovate, Capitale e rischio, Dati e affidabilità (+3 more)

### Community 34 - "get_config"
Cohesion: 0.16
Nodes (14): enabled(), bot_account(), core_spy_pct(), fetch_bot_positions(), sleeve_values(), test_pending_buys_count_toward_the_position_limit(), test_swing_never_sees_tactical_positions_or_capital(), test_tactical_off_with_core_spy_or_zero() (+6 more)

### Community 35 - "command_center.py"
Cohesion: 0.23
Nodes (8): _agent(), brief_state_text(), build_system_prompt(), chat_history(), _groq_client(), _llm_chat(), pending_proposal(), _web_research()

### Community 36 - "swarm_baskets"
Cohesion: 0.33
Nodes (3): desk_universe(), dynamic_volume_spikes(), swarm_baskets()

### Community 37 - "get_config"
Cohesion: 0.25
Nodes (17): account(), buy(), desk(), holding(), pitch(), test_ai_cannot_choose_the_size(), test_bot_never_buys_the_core_symbol(), test_cycle_reinvests_idle_cash_even_with_ai_on_hold() (+9 more)

### Community 38 - "chat"
Cohesion: 0.18
Nodes (7): _apply(), chat(), fallback_reply(), local_reply(), _precheck(), _propose(), _push()

### Community 39 - "_validate_config"
Cohesion: 0.14
Nodes (10): test_defaults_are_the_chosen_split_and_validated(), config_sources(), env_overrides(), _load_config(), _parse_env_value(), _read_config_file(), repo_defaults(), _save_config() (+2 more)

### Community 40 - "_decide"
Cohesion: 0.24
Nodes (9): clear_blocks(), _decide(), _default_state(), is_paused(), _load(), _save(), set_agent(), set_block() (+1 more)

### Community 41 - "pipeline_diagnosis"
Cohesion: 0.14
Nodes (7): _ago(), latest_channels(), pipeline_diagnosis(), radar_snapshot(), _reason_key(), _registry_data(), _registry_view()

### Community 42 - "turbo_week.py"
Cohesion: 0.13
Nodes (11): build_pool(), five_minute_sessions(), option_value(), simulate(), bs(), day_candidates(), main(), run() (+3 more)

### Community 43 - "package.json"
Cohesion: 0.29
Nodes (9): dependencies, clsx@^2.1.1, framer-motion@^14.0.0, lightweight-charts@^5.2.1, lucide@^1.52.0, clsx, framer-motion, lightweight-charts (+1 more)

### Community 44 - "test_sleeves.py"
Cohesion: 0.18
Nodes (7): funding_need(), rebalance_order(), safe_target(), swing_account(), validate_split(), test_safe_target_takes_all_unused_cash_and_rebalances_outside_the_band(), test_swing_sees_its_quota_and_can_spend_the_index()

### Community 45 - "parse_command"
Cohesion: 0.22
Nodes (6): propose(), describe_command(), normalize_command(), parse_command(), _rule_parse(), _segment_label()

### Community 46 - "initial_capital"
Cohesion: 0.25
Nodes (4): account_balance_for_agents(), equity_drawdown_pct(), initial_capital(), pnl_summary()

### Community 47 - "gate_risk_atr"
Cohesion: 0.12
Nodes (9): alpaca_order_symbol(), gate_risk_atr(), is_tradable(), release_memory(), submit_notional_buy(), to_alpaca_symbol(), universe_chunk(), universe_screener() (+1 more)

### Community 48 - "Piano di riorganizzazione del bot"
Cohesion: 0.14
Nodes (13): 1. In breve, 3. Strategie: cosa dicono gli studi, 3a. Metà "trading" (giorni-settimane): trend e momentum, 3b. Metà "day trading" (dentro la giornata, tutto chiuso entro le 15:55 di New York), 4. Divisione 50% / 50%, 5. Nuova organizzazione degli agenti, 6. Riorganizzazione del codice, 7. Grafica "a prova di bambino" (+5 more)

### Community 49 - "Any"
Cohesion: 0.11
Nodes (5): age_assessment(), conviction_strength(), QuantitativeTradingCore, symbol_key(), test_pipeline_buys_a_trending_stock_without_news()

### Community 50 - "_secret"
Cohesion: 0.40
Nodes (3): get_dashboard_password(), get_secret_key(), _secret()

### Community 54 - "apply_trend_rank"
Cohesion: 0.33
Nodes (4): test_rank_is_computed_on_the_universe(), test_score_outside_trend_never_enters(), apply_trend_rank(), trend_score()

### Community 55 - "segment_matches"
Cohesion: 0.40
Nodes (3): sector_of(), _segment_impact(), segment_matches()

### Community 56 - "quant_engine"
Cohesion: 0.09
Nodes (12): news(), chop_audit(), earnings_within(), events_for_agents(), _finnhub_headlines(), gate_sentiment_compliance(), get_recent_news(), guardian_signals() (+4 more)

### Community 57 - "detectors.py"
Cohesion: 0.20
Nodes (9): _atr(), breakout(), hurst_exponent(), mean_reversion(), orderbook(), _signal(), volatility(), volume() (+1 more)

### Community 65 - "app.py"
Cohesion: 0.10
Nodes (20): _agent_feeds(), api_agents(), api_audit(), api_blocks(), api_chat_history(), api_history(), api_orders(), api_settings_get() (+12 more)

### Community 67 - "test_order_history.py"
Cohesion: 0.21
Nodes (6): FakeAlpaca, test_api_orders_requires_token_and_validates_date(), test_order_history_classifies_core_bot_and_manual(), test_order_history_filters_symbol_and_returns_none_without_alpaca(), get_api_token(), order_history()

### Community 69 - "panic_buyer.py"
Cohesion: 0.20
Nodes (7): entry_amount(), episode(), exit_reason(), sessions_between(), test_panic_entry_rules(), test_panic_episode_rebuilt_from_orders(), test_panic_exit_rules()

### Community 70 - "now_local"
Cohesion: 0.09
Nodes (17): clamp_stop_pct(), hard_stop_pct(), test_trend_features_ignore_illiquid_and_todays_bar(), completed_daily_close(), dynamic_stop_pct(), _ema(), get_daily_bars(), guardian_evaluate() (+9 more)

### Community 71 - "test_day_trader.py"
Cohesion: 0.10
Nodes (14): noise_bands(), session_frames(), snapshot_at(), live(), minute_bars(), Recorder, _session(), test_backtest_runs_the_bot_module_and_follows_a_trend() (+6 more)

### Community 73 - "numpy"
Cohesion: 0.14
Nodes (13): core_returns(), stats(), daily_index(), effective_stop(), enter(), entries_allocator(), entries_current(), exits_trend() (+5 more)

### Community 75 - "week_state"
Cohesion: 0.29
Nodes (4): week_start(), week_state(), test_turbo_week_cash_from_orders_and_target_lock(), turbo_orders()

### Community 76 - "test_closed_market_mode.py"
Cohesion: 0.25
Nodes (4): test_closed_market_universe_includes_stocks_only_in_preparation(), test_default_is_preparation_and_values_are_validated(), test_foreign_markets_snapshot_reports_daily_change(), test_render_variable_overrides_the_mode()

### Community 77 - "build_scout_payload"
Cohesion: 0.20
Nodes (5): build_scout_payload(), dummy_ohlcv(), looks_crypto(), main(), normalize_ohlcv()

### Community 79 - "agent_say"
Cohesion: 0.12
Nodes (12): api_agent_control(), api_chat(), api_position_close(), api_settings_post(), api_toggle(), api_trigger(), _cancel_open_orders(), require_token() (+4 more)

## Knowledge Gaps
- **18 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `QuantitativeTradingCore` connect `Any` to `MacroSentimentAgent`, `trading_core.py`, `consumer`, `build_scout_payload`, `quant_core.py`, `MicrostructureAgent`, `PortfolioGuardianAgent`, `ChopWatchdog`, `.prune_caches`, `ScoutSwarm`, `quant_engine`, `CIOStrategistAgent`?**
  _High betweenness centrality (0.075) - this node is a cross-community bridge._
- **Are the 2 inferred relationships involving `run_trading_cycle()` (e.g. with `api_trigger()` and `Organizzazione del codice`) actually correct?**
  _`run_trading_cycle()` has 2 INFERRED edges - model-reasoned connections that need verification._
- **Should `start_background_threads` be split into smaller, more focused modules?**
  _Cohesion score 0.11764705882352941 - nodes in this community are weakly interconnected._
- **Why does `DynamicUniverseScreener` connect `DynamicUniverseScreener` to `trading_core.py`, `test_day_trader.py`, `coo_agent.py`, `test_closed_market_mode.py`, `gate_risk_atr`?**
  _High betweenness centrality (0.039) - this node is a cross-community bridge._
- **Are the 13 inferred relationships involving `log_message()` (e.g. with `api_orders()` and `api_position_de_risk()`) actually correct?**
  _`log_message()` has 13 INFERRED edges - model-reasoned connections that need verification._
- **Should `MacroSentimentAgent` be split into smaller, more focused modules?**
  _Cohesion score 0.07227891156462585 - nodes in this community are weakly interconnected._
- **Why does `MacroSentimentAgent` connect `MacroSentimentAgent` to `Any`, `get_config`, `quant_core.py`, `risk_limits`?**
  _High betweenness centrality (0.036) - this node is a cross-community bridge._