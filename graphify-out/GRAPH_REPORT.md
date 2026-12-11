# Graph Report - bot-trading  (2026-12-11)

## Corpus Check
- 49 files · ~91,367 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 6 file(s) not represented in the graph (top: (none) 4, .css 2)

## Summary
- 1360 nodes · 3010 edges · 76 communities (55 shown, 21 thin omitted)
- Extraction: 97% EXTRACTED · 3% INFERRED · 0% AMBIGUOUS · INFERRED: 98 edges (avg confidence: 0.87)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `c84a2251`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- log_message
- MacroSentimentAgent
- trading_core.py
- turbo.py
- daytrade_tick
- Any
- guardian_evaluate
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
- numpy
- micro_scout
- test_day_trader.py
- snapshot_state
- ScoutSwarm
- normalize_symbol
- pitch_audit
- QuantitativeTradingCore
- _coo_tools
- read_json_file
- validate_desk_decision
- risk_limits
- coo_agent.py
- run_trading_cycle
- core_allocation.py
- fetch_bot_positions
- command_center.py
- universe_screener.py
- get_config
- chat
- env_overrides
- _decide
- run_closed_market_pulse
- turbo_week.py
- package.json
- COOAgent
- parse_command
- initial_capital
- risk_committee
- Piano di riorganizzazione del bot
- test_swarm_regressions.py
- load_scout_registry
- _build_logger
- build_desk_cio_prompt
- .guarded_llm_call
- apply_trend_rank
- segment_matches
- agent_07_chop.py
- detectors.py
- git_sync_status.sh
- fix_and_run.sh
- start_background.sh
- stop_background.sh
- app.py
- live_state_text
- pandas
- panic_buyer.py
- now_local
- live
- earnings_within
- daily_index
- swarm_baskets
- prune_runtime_caches

## God Nodes (most connected - your core abstractions)
1. `run_trading_cycle()` - 52 edges
2. `normalize_symbol()` - 50 edges
3. `log_message()` - 42 edges
4. `get_config()` - 38 edges
5. `run_scout_swarm()` - 36 edges
6. `QuantitativeTradingCore` - 29 edges
7. `now_local()` - 26 edges
8. `validate_desk_decision()` - 26 edges
9. `agent_say()` - 25 edges
10. `is_crypto()` - 24 edges

## Surprising Connections (you probably didn't know these)
- `Dati e affidabilità` --references--> `log_message()`  [INFERRED]
  docs/PIANO_RIORGANIZZAZIONE.md → app.py
- `Capitale e rischio` --references--> `rebalance()`  [INFERRED]
  docs/PIANO_RIORGANIZZAZIONE.md → agents/core_allocation.py
- `Organizzazione del codice` --references--> `run_trading_cycle()`  [INFERRED]
  docs/PIANO_RIORGANIZZAZIONE.md → app.py
- `Organizzazione del codice` --references--> `_decide()`  [INFERRED]
  docs/PIANO_RIORGANIZZAZIONE.md → command_center.py
- `Organizzazione del codice` --references--> `run_scout_swarm()`  [INFERRED]
  docs/PIANO_RIORGANIZZAZIONE.md → trading_core.py

## Import Cycles
- None detected.

## Communities (76 total, 21 thin omitted)

### Community 0 - "log_message"
Cohesion: 0.14
Nodes (17): api_agent_control(), api_chat(), api_liquidate(), api_position_close(), api_position_de_risk(), api_settings_post(), api_toggle(), api_trigger() (+9 more)

### Community 1 - "MacroSentimentAgent"
Cohesion: 0.07
Nodes (6): build_news_prompt(), _epoch(), MacroSentimentAgent, NewsRadar, parse_news_assessment(), test_negative_news_stays_a_veto()

### Community 2 - "trading_core.py"
Cohesion: 0.04
Nodes (17): account_after_buy(), allocation_pct_for_score(), _alpaca_minute_bars(), available_funds(), cancel_order(), dialogue_head(), guardian_signals(), mark_user_seen() (+9 more)

### Community 3 - "turbo.py"
Cohesion: 0.06
Nodes (19): choose_contract(), direction(), entry_due(), odds(), week_start(), week_state(), test_turbo_direction_and_contract_within_budget(), test_turbo_odds_from_simulated_closes() (+11 more)

### Community 4 - "daytrade_tick"
Cohesion: 0.11
Nodes (17): daytrade_tick(), dt_check(), dt_flatten(), _dt_order(), _dt_side(), _find(), _hhmm(), panic_entry() (+9 more)

### Community 6 - "guardian_evaluate"
Cohesion: 0.11
Nodes (11): _fallback_thesis(), _gstate_read(), _gstate_write(), guardian_position_state(), guardian_prune(), guardian_record_exit(), guardian_register_entry(), portfolio_guardian() (+3 more)

### Community 7 - "PitchAuditRegister"
Cohesion: 0.15
Nodes (5): _key(), _num(), PitchAuditRegister, bucket(), _rate()

### Community 8 - "DynamicUniverseScreener"
Cohesion: 0.06
Nodes (9): DynamicUniverseScreener, test_closed_market_universe_includes_stocks_only_in_preparation(), test_foreign_markets_snapshot_reports_daily_change(), test_render_variable_overrides_the_mode(), option_quotes(), spy_5min_bars(), _TimeoutAdapter, universe_screener() (+1 more)

### Community 9 - "_chat_context"
Cohesion: 0.20
Nodes (9): account_with_pnl(), api_data(), api_position_detail(), cached(), _chat_context(), _find_position(), get_open_positions(), positions_with_allocation() (+1 more)

### Community 10 - "ask_desk_cio"
Cohesion: 0.12
Nodes (12): ask_desk_cio(), _ask_gemini(), _ask_groq(), _clean_number(), _clean_score(), groq_news_llm(), market_session(), _no_ai_keys() (+4 more)

### Community 11 - "HyperQuantAgent"
Cohesion: 0.14
Nodes (3): HyperQuantAgent, neg_log_likelihood(), variance_path()

### Community 12 - "InstitutionalRiskAgent"
Cohesion: 0.10
Nodes (4): crypto_night_blocked(), hard_stop_pct(), InstitutionalRiskAgent, dynamic_stop_pct()

### Community 14 - "run_scout_swarm"
Cohesion: 0.08
Nodes (18): news(), _audit_safe(), chop_audit(), cio_inbox(), _close(), crypto_order_books(), is_crypto(), quant_engine() (+10 more)

### Community 16 - "graphify.yml"
Cohesion: 0.10
Nodes (20): concurrency, cancel-in-progress, group, jobs, update-graph, name, on, push (+12 more)

### Community 17 - "PortfolioGuardianAgent"
Cohesion: 0.11
Nodes (6): PortfolioGuardianAgent, _usd(), test_backtest_vix_exit_matches_guardian_rule(), test_guardian_moves_stop_to_breakeven_after_one_r(), test_guardian_trend_break_exit(), test_small_vix_rise_is_not_a_news_shock()

### Community 19 - "numpy"
Cohesion: 0.12
Nodes (13): core_returns(), stats(), main(), simulate(), effective_stop(), enter(), entries_allocator(), entries_current() (+5 more)

### Community 20 - "micro_scout"
Cohesion: 0.07
Nodes (17): atr_pct(), beta_correlation(), classify_score(), completed_bars(), compute_indicators(), get_indicators(), guardian_atr(), guardian_atr_info() (+9 more)

### Community 21 - "test_day_trader.py"
Cohesion: 0.08
Nodes (20): check_due(), check_minutes(), decide(), exposure_fraction(), noise_bands(), session_frames(), shares_for(), snapshot_at() (+12 more)

### Community 22 - "snapshot_state"
Cohesion: 0.19
Nodes (9): api_agent_brain(), agents_snapshot(), block_reason(), blocks_text(), filter_inbox(), local_reply(), snapshot_state(), status_text() (+1 more)

### Community 24 - "normalize_symbol"
Cohesion: 0.08
Nodes (18): clamp_stop_pct(), _cancel_open_orders(), guardian_tick(), journal_operation(), position_open_risk(), radar_loop(), rebalance_core(), request_cio() (+10 more)

### Community 25 - "pitch_audit"
Cohesion: 0.10
Nodes (15): _ago(), audit_board(), fallback_votes(), _audit_close(), _audit_stages(), _chop_health(), _db(), last_entry_execution() (+7 more)

### Community 26 - "QuantitativeTradingCore"
Cohesion: 0.05
Nodes (16): build_buy_thesis(), CIOStrategistAgent, ofi_to_score(), age_assessment(), build_scout_payload(), conviction_strength(), dummy_ohlcv(), _fmt() (+8 more)

### Community 27 - "_coo_tools"
Cohesion: 0.25
Nodes (6): _coo_tools(), account(), rejected(), settings(), _fn(), public_config()

### Community 28 - "read_json_file"
Cohesion: 0.14
Nodes (9): current_drawdown(), drawdown_controller(), _intraday_equity_peak(), load_state(), read_json_file(), _review_context(), save_state(), win_rates() (+1 more)

### Community 29 - "validate_desk_decision"
Cohesion: 0.15
Nodes (11): 2. Criticità trovate, Capitale e rischio, Dati e affidabilità, Organizzazione del codice, test_cio_cannot_buy_tactical_symbols(), test_pending_buys_count_toward_the_position_limit(), desk_limits(), is_tactical_symbol() (+3 more)

### Community 30 - "risk_limits"
Cohesion: 0.08
Nodes (18): conviction_factor(), drawdown_scale(), open_risk_usd(), regime_scale(), risk_limits(), size_trade(), stop_pct(), trend_up_confirmed() (+10 more)

### Community 31 - "coo_agent.py"
Cohesion: 0.24
Nodes (3): _public_url(), _retry_after(), _strip_html()

### Community 32 - "run_trading_cycle"
Cohesion: 0.10
Nodes (16): deploy_liquidity(), describe_decision(), execute_buy(), fetch_open_positions(), get_account_summary(), rotate_capital(), run_trading_cycle(), set_ai_analysis() (+8 more)

### Community 33 - "core_allocation.py"
Cohesion: 0.19
Nodes (7): is_core(), rebalance(), satellite_account(), split_positions(), target_value(), test_core_rebalances_only_outside_the_band(), test_satellite_account_hides_the_core_cash()

### Community 34 - "fetch_bot_positions"
Cohesion: 0.25
Nodes (7): bot_account(), core_spy_pct(), fetch_bot_positions(), test_swing_never_sees_tactical_positions_or_capital(), test_tactical_off_with_core_spy_or_zero(), test_core_position_is_invisible_to_guardian_and_radar(), tactical_pct()

### Community 35 - "command_center.py"
Cohesion: 0.26
Nodes (8): _agent(), brief_state_text(), build_system_prompt(), chat_history(), _groq_client(), _llm_chat(), pending_proposal(), _web_research()

### Community 37 - "get_config"
Cohesion: 0.25
Nodes (17): account(), buy(), desk(), holding(), pitch(), test_ai_cannot_choose_the_size(), test_bot_never_buys_the_core_symbol(), test_cycle_reinvests_idle_cash_even_with_ai_on_hold() (+9 more)

### Community 38 - "chat"
Cohesion: 0.29
Nodes (4): fallback_reply(), _precheck(), _propose(), _push()

### Community 39 - "env_overrides"
Cohesion: 0.14
Nodes (10): test_default_is_preparation_and_values_are_validated(), config_sources(), env_overrides(), _load_config(), _parse_env_value(), _read_config_file(), repo_defaults(), _save_config() (+2 more)

### Community 40 - "_decide"
Cohesion: 0.21
Nodes (10): api_blocks(), clear_blocks(), _decide(), _default_state(), is_paused(), _load(), _save(), set_agent() (+2 more)

### Community 41 - "run_closed_market_pulse"
Cohesion: 0.14
Nodes (9): crypto_fear_greed(), _daily_frames(), _download(), foreign_markets_snapshot(), is_us_market_open(), _now_epoch(), radar_snapshot(), refresh_held_evaluations() (+1 more)

### Community 42 - "turbo_week.py"
Cohesion: 0.13
Nodes (11): build_pool(), five_minute_sessions(), option_value(), simulate(), bs(), day_candidates(), main(), run() (+3 more)

### Community 43 - "package.json"
Cohesion: 0.29
Nodes (9): dependencies, clsx@^2.1.1, framer-motion@^14.0.0, lightweight-charts@^5.2.1, lucide@^1.52.0, clsx, framer-motion, lightweight-charts (+1 more)

### Community 45 - "parse_command"
Cohesion: 0.17
Nodes (8): _apply(), chat(), propose(), describe_command(), normalize_command(), parse_command(), _rule_parse(), _segment_label()

### Community 46 - "initial_capital"
Cohesion: 0.25
Nodes (4): account_balance_for_agents(), equity_drawdown_pct(), initial_capital(), pnl_summary()

### Community 47 - "risk_committee"
Cohesion: 0.11
Nodes (10): alpaca_order_symbol(), _desk_cio_prompt_text(), _fmt_pct(), gate_quant_ensemble(), gate_risk_atr(), gate_technical_liquidity(), is_tradable(), risk_committee() (+2 more)

### Community 48 - "Piano di riorganizzazione del bot"
Cohesion: 0.14
Nodes (13): 1. In breve, 3. Strategie: cosa dicono gli studi, 3a. Metà "trading" (giorni-settimane): trend e momentum, 3b. Metà "day trading" (dentro la giornata, tutto chiuso entro le 15:55 di New York), 4. Divisione 50% / 50%, 5. Nuova organizzazione degli agenti, 6. Riorganizzazione del codice, 7. Grafica "a prova di bambino" (+5 more)

### Community 49 - "test_swarm_regressions.py"
Cohesion: 0.18
Nodes (5): _ok_gate(), test_idle_scouts_are_not_stalled(), test_refresh_held_evaluations_passes_real_exposure(), test_risk_committee_approves_when_vwap_is_unknown(), test_scout_timeout_ignores_waiting_in_queue()

### Community 50 - "load_scout_registry"
Cohesion: 0.12
Nodes (13): test_closed_market_buy_goes_to_opening_list_only_in_preparation(), test_old_opening_candidates_expire(), test_opening_candidates_are_remembered_and_forgotten(), forget_opening_candidate(), load_scout_registry(), opening_candidates(), _prepare_for_opening(), record_cio_outcome() (+5 more)

### Community 52 - "build_desk_cio_prompt"
Cohesion: 0.25
Nodes (5): _long_pitch(), test_cio_prompt_accepts_unknown_vwap(), test_cio_prompt_fits_groq_free_tier_with_many_pitches(), build_desk_cio_prompt(), estimate_tokens()

### Community 54 - "apply_trend_rank"
Cohesion: 0.33
Nodes (4): test_rank_is_computed_on_the_universe(), test_score_outside_trend_never_enters(), apply_trend_rank(), trend_score()

### Community 55 - "segment_matches"
Cohesion: 0.40
Nodes (3): sector_of(), _segment_impact(), segment_matches()

### Community 57 - "detectors.py"
Cohesion: 0.20
Nodes (9): _atr(), breakout(), hurst_exponent(), mean_reversion(), orderbook(), _signal(), volatility(), volume() (+1 more)

### Community 65 - "app.py"
Cohesion: 0.06
Nodes (27): _agent_feeds(), api_agents(), api_audit(), api_chat_history(), api_history(), api_orders(), api_settings_get(), background_loop() (+19 more)

### Community 67 - "live_state_text"
Cohesion: 0.29
Nodes (5): _clean(), logs(), diagnosis_lines(), _fmt(), live_state_text()

### Community 68 - "pandas"
Cohesion: 0.16
Nodes (9): mix(), load_minutes(), main(), simulate(), stats(), ema(), rolling_max(), rolling_min() (+1 more)

### Community 69 - "panic_buyer.py"
Cohesion: 0.20
Nodes (7): entry_amount(), episode(), exit_reason(), sessions_between(), test_panic_entry_rules(), test_panic_episode_rebuilt_from_orders(), test_panic_exit_rules()

### Community 70 - "now_local"
Cohesion: 0.17
Nodes (9): test_trend_features_ignore_illiquid_and_todays_bar(), completed_daily_close(), _ema(), get_daily_bars(), guardian_trend_break(), macro_channel(), now_local(), timeframe_trend() (+1 more)

### Community 72 - "earnings_within"
Cohesion: 0.18
Nodes (6): earnings_within(), events_for_agents(), _finnhub_headlines(), gate_sentiment_compliance(), get_recent_news(), sentiment_score()

### Community 74 - "swarm_baskets"
Cohesion: 0.33
Nodes (3): desk_universe(), dynamic_volume_spikes(), swarm_baskets()

## Knowledge Gaps
- **21 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `QuantitativeTradingCore` connect `QuantitativeTradingCore` to `MacroSentimentAgent`, `trading_core.py`, `quant_core.py`, `run_scout_swarm`, `MicrostructureAgent`, `PortfolioGuardianAgent`, `ChopWatchdog`, `ScoutSwarm`?**
  _High betweenness centrality (0.095) - this node is a cross-community bridge._
- **Are the 2 inferred relationships involving `run_trading_cycle()` (e.g. with `api_trigger()` and `Organizzazione del codice`) actually correct?**
  _`run_trading_cycle()` has 2 INFERRED edges - model-reasoned connections that need verification._
- **Should `log_message` be split into smaller, more focused modules?**
  _Cohesion score 0.13793103448275862 - nodes in this community are weakly interconnected._
- **Why does `DynamicUniverseScreener` connect `DynamicUniverseScreener` to `trading_core.py`, `universe_screener.py`, `test_day_trader.py`?**
  _High betweenness centrality (0.040) - this node is a cross-community bridge._
- **Are the 13 inferred relationships involving `log_message()` (e.g. with `api_orders()` and `api_position_de_risk()`) actually correct?**
  _`log_message()` has 13 INFERRED edges - model-reasoned connections that need verification._
- **Should `MacroSentimentAgent` be split into smaller, more focused modules?**
  _Cohesion score 0.07400555041628122 - nodes in this community are weakly interconnected._
- **Why does `MacroSentimentAgent` connect `MacroSentimentAgent` to `QuantitativeTradingCore`, `get_config`, `quant_core.py`, `risk_limits`?**
  _High betweenness centrality (0.036) - this node is a cross-community bridge._