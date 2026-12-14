# Graph Report - bot-trading  (2026-12-14)

## Corpus Check
- 52 files · ~94,368 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 6 file(s) not represented in the graph (top: (none) 4, .css 2)

## Summary
- 1409 nodes · 3136 edges · 81 communities (61 shown, 20 thin omitted)
- Extraction: 97% EXTRACTED · 3% INFERRED · 0% AMBIGUOUS · INFERRED: 98 edges (avg confidence: 0.87)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `07555bf1`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- PitchAuditRegister
- MacroSentimentAgent
- trading_core.py
- turbo.py
- app.py
- test_sleeves.py
- _warn_throttled
- coo_agent.py
- DynamicUniverseScreener
- ask_desk_cio
- pandas
- HyperQuantAgent
- InstitutionalRiskAgent
- quant_core.py
- load_scout_registry
- MicrostructureAgent
- graphify.yml
- PortfolioGuardianAgent
- ChopWatchdog
- micro_scout
- test_day_trader.py
- snapshot_state
- ScoutSwarm
- api_position_de_risk
- pitch_audit
- CIOStrategistAgent
- env_overrides
- read_json_file
- risk_committee
- risk_limits
- agent_04_macro.py
- rebalance_safe
- core_allocation.py
- get_config
- command_center.py
- swarm_baskets
- get_config
- chat
- _validate_config
- _decide
- run_closed_market_pulse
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
- api_agent_brain
- QuantitativeTradingCore
- apply_trend_rank
- segment_matches
- run_scout_swarm
- detectors.py
- git_sync_status.sh
- fix_and_run.sh
- start_background.sh
- stop_background.sh
- route
- test_order_history.py
- .process_scout_stream
- panic_buyer.py
- run_trading_cycle
- test_day_trader.py
- vix_shock
- numpy
- desk
- week_state
- guardian_signals
- build_scout_payload
- agent_03_risk.py
- agent_say

## God Nodes (most connected - your core abstractions)
1. `run_trading_cycle()` - 53 edges
2. `normalize_symbol()` - 53 edges
3. `log_message()` - 46 edges
4. `get_config()` - 46 edges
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

## Communities (81 total, 20 thin omitted)

### Community 0 - "PitchAuditRegister"
Cohesion: 0.15
Nodes (5): _key(), _num(), PitchAuditRegister, bucket(), _rate()

### Community 1 - "MacroSentimentAgent"
Cohesion: 0.08
Nodes (5): build_news_prompt(), _epoch(), MacroSentimentAgent, NewsRadar, test_negative_news_stays_a_veto()

### Community 2 - "trading_core.py"
Cohesion: 0.04
Nodes (17): account_after_buy(), allocation_pct_for_score(), _alpaca_minute_bars(), available_funds(), cancel_order(), dialogue_head(), mark_user_seen(), option_chain() (+9 more)

### Community 3 - "turbo.py"
Cohesion: 0.20
Nodes (6): choose_contract(), direction(), entry_due(), odds(), test_turbo_direction_and_contract_within_budget(), test_turbo_odds_from_simulated_closes()

### Community 4 - "app.py"
Cohesion: 0.07
Nodes (35): background_loop(), beat(), chop_loop(), daytrade_loop(), daytrade_tick(), dt_check(), dt_flatten(), _dt_order() (+27 more)

### Community 5 - "test_sleeves.py"
Cohesion: 0.15
Nodes (7): broker(), Orders, test_day_trade_positions_do_not_count_as_cash(), test_idle_cash_goes_into_the_index(), test_swing_buy_sells_just_enough_index_first(), test_swing_quota_has_no_regime_brake_except_panic(), desk_limits()

### Community 6 - "_warn_throttled"
Cohesion: 0.11
Nodes (9): groq_news_llm(), market_session(), _no_ai_keys(), option_quotes(), _resolve_provider(), spy_5min_bars(), _TimeoutAdapter, _warn_throttled() (+1 more)

### Community 7 - "coo_agent.py"
Cohesion: 0.10
Nodes (6): _clip(), COOAgent, _public_url(), _retry_after(), _strip_html(), WebResearch

### Community 8 - "DynamicUniverseScreener"
Cohesion: 0.09
Nodes (5): DynamicUniverseScreener, test_closed_market_universe_includes_stocks_only_in_preparation(), test_foreign_markets_snapshot_reports_daily_change(), test_render_variable_overrides_the_mode(), test_alpaca_assets_read_as_raw_json()

### Community 9 - "ask_desk_cio"
Cohesion: 0.22
Nodes (7): ask_desk_cio(), _ask_gemini(), _ask_groq(), _clean_number(), _clean_score(), parse_broker_json(), parse_desk_decision()

### Community 10 - "pandas"
Cohesion: 0.13
Nodes (8): core_returns(), mix(), stats(), main(), ema(), rolling_max(), rolling_min(), trades()

### Community 11 - "HyperQuantAgent"
Cohesion: 0.14
Nodes (3): HyperQuantAgent, neg_log_likelihood(), variance_path()

### Community 14 - "load_scout_registry"
Cohesion: 0.12
Nodes (13): test_closed_market_buy_goes_to_opening_list_only_in_preparation(), test_old_opening_candidates_expire(), test_opening_candidates_are_remembered_and_forgotten(), forget_opening_candidate(), load_scout_registry(), opening_candidates(), _prepare_for_opening(), record_cio_outcome() (+5 more)

### Community 16 - "graphify.yml"
Cohesion: 0.10
Nodes (20): concurrency, cancel-in-progress, group, jobs, update-graph, name, on, push (+12 more)

### Community 17 - "PortfolioGuardianAgent"
Cohesion: 0.12
Nodes (5): PortfolioGuardianAgent, _usd(), test_guardian_moves_stop_to_breakeven_after_one_r(), test_guardian_trend_break_exit(), test_small_vix_rise_is_not_a_news_shock()

### Community 18 - "ChopWatchdog"
Cohesion: 0.06
Nodes (13): ChopWatchdog, _long_pitch(), _ok_gate(), test_cio_prompt_accepts_unknown_vwap(), test_cio_prompt_fits_groq_free_tier_with_many_pitches(), test_groq_guard_not_blocked_by_abandoned_slow_calls(), test_idle_scouts_are_not_stalled(), test_news_llm_limit_matches_measured_groq_latency() (+5 more)

### Community 20 - "micro_scout"
Cohesion: 0.05
Nodes (25): test_trend_features_ignore_illiquid_and_todays_bar(), atr_pct(), beta_correlation(), classify_score(), completed_bars(), completed_daily_close(), compute_indicators(), _ema() (+17 more)

### Community 21 - "test_day_trader.py"
Cohesion: 0.11
Nodes (14): check_due(), check_minutes(), decide(), noise_bands(), session_frames(), snapshot_at(), load_minutes(), main() (+6 more)

### Community 22 - "snapshot_state"
Cohesion: 0.17
Nodes (10): block_reason(), blocks_text(), brief_state_text(), build_system_prompt(), diagnosis_lines(), _fmt(), live_state_text(), local_reply() (+2 more)

### Community 24 - "api_position_de_risk"
Cohesion: 0.15
Nodes (10): api_position_de_risk(), execute_sell(), guardian_tick(), journal_operation(), radar_loop(), record_sell(), request_cio(), close_position_pct() (+2 more)

### Community 25 - "pitch_audit"
Cohesion: 0.09
Nodes (17): rejected(), _ago(), audit_board(), fallback_votes(), _audit_close(), _audit_stages(), _chop_health(), _db() (+9 more)

### Community 26 - "CIOStrategistAgent"
Cohesion: 0.17
Nodes (4): build_buy_thesis(), CIOStrategistAgent, test_full_portfolio_is_not_a_veto_so_no_cooldown(), test_trade_is_possible_without_news()

### Community 27 - "env_overrides"
Cohesion: 0.25
Nodes (5): settings(), config_sources(), env_overrides(), _parse_env_value(), public_config()

### Community 28 - "read_json_file"
Cohesion: 0.14
Nodes (9): current_drawdown(), drawdown_controller(), _intraday_equity_peak(), load_state(), read_json_file(), _review_context(), save_state(), win_rates() (+1 more)

### Community 29 - "risk_committee"
Cohesion: 0.11
Nodes (10): _desk_cio_prompt_text(), _finnhub_headlines(), _fmt_pct(), gate_quant_ensemble(), gate_sentiment_compliance(), gate_technical_liquidity(), get_recent_news(), max_exposure_pct() (+2 more)

### Community 30 - "risk_limits"
Cohesion: 0.09
Nodes (21): conviction_factor(), drawdown_scale(), open_risk_usd(), regime_scale(), risk_limits(), size_trade(), stop_pct(), trend_up_confirmed() (+13 more)

### Community 31 - "agent_04_macro.py"
Cohesion: 0.27
Nodes (3): parse_news_assessment(), blocked_name(), main()

### Community 32 - "rebalance_safe"
Cohesion: 0.25
Nodes (4): rebalance_safe(), sleeve_cash(), sleeve_values(), submit_safe_order()

### Community 33 - "core_allocation.py"
Cohesion: 0.14
Nodes (11): is_core(), rebalance(), satellite_account(), split_positions(), target_value(), 2. Criticità trovate, Capitale e rischio, Dati e affidabilità (+3 more)

### Community 34 - "get_config"
Cohesion: 0.19
Nodes (10): bot_account(), core_spy_pct(), fetch_bot_positions(), test_swing_never_sees_tactical_positions_or_capital(), test_tactical_off_with_core_spy_or_zero(), test_core_position_is_invisible_to_guardian_and_radar(), test_swing_account_and_positions_in_the_cycle(), is_tactical_symbol() (+2 more)

### Community 35 - "command_center.py"
Cohesion: 0.18
Nodes (10): _agent(), chat_history(), _coo_tools(), account(), _fn(), _groq_client(), _llm_chat(), pending_proposal() (+2 more)

### Community 36 - "swarm_baskets"
Cohesion: 0.33
Nodes (3): desk_universe(), dynamic_volume_spikes(), swarm_baskets()

### Community 37 - "get_config"
Cohesion: 0.36
Nodes (14): test_pending_buys_count_toward_the_position_limit(), account(), buy(), holding(), pitch(), test_ai_cannot_choose_the_size(), test_bot_never_buys_the_core_symbol(), test_exhausted_risk_budget_holds() (+6 more)

### Community 38 - "chat"
Cohesion: 0.29
Nodes (4): fallback_reply(), _precheck(), _propose(), _push()

### Community 39 - "_validate_config"
Cohesion: 0.18
Nodes (8): test_default_is_preparation_and_values_are_validated(), test_defaults_are_the_chosen_split_and_validated(), _load_config(), _read_config_file(), repo_defaults(), _save_config(), update_config(), _validate_config()

### Community 40 - "_decide"
Cohesion: 0.24
Nodes (9): clear_blocks(), _decide(), _default_state(), is_paused(), _load(), _save(), set_agent(), set_block() (+1 more)

### Community 41 - "run_closed_market_pulse"
Cohesion: 0.14
Nodes (9): crypto_fear_greed(), _daily_frames(), _download(), foreign_markets_snapshot(), is_us_market_open(), _now_epoch(), radar_snapshot(), refresh_held_evaluations() (+1 more)

### Community 42 - "turbo_week.py"
Cohesion: 0.15
Nodes (10): build_pool(), five_minute_sessions(), option_value(), simulate(), bs(), day_candidates(), main(), run() (+2 more)

### Community 43 - "package.json"
Cohesion: 0.29
Nodes (9): dependencies, clsx@^2.1.1, framer-motion@^14.0.0, lightweight-charts@^5.2.1, lucide@^1.52.0, clsx, framer-motion, lightweight-charts (+1 more)

### Community 44 - "test_sleeves.py"
Cohesion: 0.16
Nodes (8): enabled(), funding_need(), rebalance_order(), safe_target(), swing_account(), validate_split(), test_safe_target_takes_all_unused_cash_and_rebalances_outside_the_band(), test_swing_sees_its_quota_and_can_spend_the_index()

### Community 45 - "parse_command"
Cohesion: 0.17
Nodes (8): _apply(), chat(), propose(), describe_command(), normalize_command(), parse_command(), _rule_parse(), _segment_label()

### Community 46 - "initial_capital"
Cohesion: 0.25
Nodes (4): account_balance_for_agents(), equity_drawdown_pct(), initial_capital(), pnl_summary()

### Community 47 - "gate_risk_atr"
Cohesion: 0.20
Nodes (5): alpaca_order_symbol(), gate_risk_atr(), is_tradable(), submit_notional_buy(), to_alpaca_symbol()

### Community 48 - "Piano di riorganizzazione del bot"
Cohesion: 0.14
Nodes (13): 1. In breve, 3. Strategie: cosa dicono gli studi, 3a. Metà "trading" (giorni-settimane): trend e momentum, 3b. Metà "day trading" (dentro la giornata, tutto chiuso entro le 15:55 di New York), 4. Divisione 50% / 50%, 5. Nuova organizzazione degli agenti, 6. Riorganizzazione del codice, 7. Grafica "a prova di bambino" (+5 more)

### Community 49 - "Any"
Cohesion: 0.14
Nodes (5): ofi_to_score(), age_assessment(), conviction_strength(), _fmt(), symbol_key()

### Community 50 - "_secret"
Cohesion: 0.40
Nodes (3): get_dashboard_password(), get_secret_key(), _secret()

### Community 52 - "api_agent_brain"
Cohesion: 0.33
Nodes (5): api_agent_brain(), agents_snapshot(), _clean(), logs(), thoughts_for()

### Community 53 - "QuantitativeTradingCore"
Cohesion: 0.20
Nodes (4): dummy_ohlcv(), main(), QuantitativeTradingCore, test_pipeline_buys_a_trending_stock_without_news()

### Community 54 - "apply_trend_rank"
Cohesion: 0.33
Nodes (4): test_rank_is_computed_on_the_universe(), test_score_outside_trend_never_enters(), apply_trend_rank(), trend_score()

### Community 55 - "segment_matches"
Cohesion: 0.40
Nodes (3): sector_of(), _segment_impact(), segment_matches()

### Community 56 - "run_scout_swarm"
Cohesion: 0.07
Nodes (21): news(), _audit_safe(), chop_audit(), cio_inbox(), _close(), crypto_order_books(), earnings_within(), events_for_agents() (+13 more)

### Community 57 - "detectors.py"
Cohesion: 0.20
Nodes (9): _atr(), breakout(), hurst_exponent(), mean_reversion(), orderbook(), _signal(), volatility(), volume() (+1 more)

### Community 65 - "route"
Cohesion: 0.07
Nodes (28): account_with_pnl(), _agent_feeds(), api_activity(), api_agents(), api_audit(), api_chat_history(), api_data(), api_history() (+20 more)

### Community 67 - "test_order_history.py"
Cohesion: 0.21
Nodes (6): FakeAlpaca, test_api_orders_requires_token_and_validates_date(), test_order_history_classifies_core_bot_and_manual(), test_order_history_filters_symbol_and_returns_none_without_alpaca(), get_api_token(), order_history()

### Community 69 - "panic_buyer.py"
Cohesion: 0.19
Nodes (7): entry_amount(), episode(), exit_reason(), sessions_between(), simulate(), test_panic_episode_rebuilt_from_orders(), test_panic_exit_rules()

### Community 70 - "run_trading_cycle"
Cohesion: 0.05
Nodes (36): clamp_stop_pct(), deploy_liquidity(), describe_decision(), execute_buy(), ping(), position_open_risk(), rebalance_core(), run_trading_cycle() (+28 more)

### Community 71 - "test_day_trader.py"
Cohesion: 0.11
Nodes (14): exposure_fraction(), shares_for(), live(), minute_bars(), Recorder, _session(), test_cio_cannot_buy_tactical_symbols(), test_option_positions_never_reach_the_swing() (+6 more)

### Community 73 - "numpy"
Cohesion: 0.18
Nodes (10): daily_index(), effective_stop(), enter(), entries_allocator(), entries_current(), exits_trend(), load_data(), Market (+2 more)

### Community 75 - "week_state"
Cohesion: 0.29
Nodes (4): week_start(), week_state(), test_turbo_week_cash_from_orders_and_target_lock(), turbo_orders()

### Community 77 - "build_scout_payload"
Cohesion: 0.33
Nodes (3): build_scout_payload(), looks_crypto(), normalize_ohlcv()

### Community 79 - "agent_say"
Cohesion: 0.11
Nodes (14): api_agent_control(), api_blocks(), api_chat(), api_liquidate(), api_position_close(), api_settings_post(), api_toggle(), api_trigger() (+6 more)

## Knowledge Gaps
- **20 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `QuantitativeTradingCore` connect `QuantitativeTradingCore` to `MacroSentimentAgent`, `trading_core.py`, `.process_scout_stream`, `quant_core.py`, `MicrostructureAgent`, `PortfolioGuardianAgent`, `ChopWatchdog`, `Any`, `ScoutSwarm`, `run_scout_swarm`, `CIOStrategistAgent`?**
  _High betweenness centrality (0.079) - this node is a cross-community bridge._
- **Are the 2 inferred relationships involving `run_trading_cycle()` (e.g. with `api_trigger()` and `Organizzazione del codice`) actually correct?**
  _`run_trading_cycle()` has 2 INFERRED edges - model-reasoned connections that need verification._
- **Should `PitchAuditRegister` be split into smaller, more focused modules?**
  _Cohesion score 0.14666666666666667 - nodes in this community are weakly interconnected._
- **Why does `DynamicUniverseScreener` connect `DynamicUniverseScreener` to `trading_core.py`, `_warn_throttled`, `test_day_trader.py`, `quant_core.py`, `run_scout_swarm`?**
  _High betweenness centrality (0.043) - this node is a cross-community bridge._
- **Are the 13 inferred relationships involving `log_message()` (e.g. with `api_activity()` and `api_orders()`) actually correct?**
  _`log_message()` has 13 INFERRED edges - model-reasoned connections that need verification._
- **Should `MacroSentimentAgent` be split into smaller, more focused modules?**
  _Cohesion score 0.08194905869324474 - nodes in this community are weakly interconnected._
- **Why does `MacroSentimentAgent` connect `MacroSentimentAgent` to `quant_core.py`, `Any`, `QuantitativeTradingCore`, `risk_limits`, `agent_04_macro.py`?**
  _High betweenness centrality (0.035) - this node is a cross-community bridge._