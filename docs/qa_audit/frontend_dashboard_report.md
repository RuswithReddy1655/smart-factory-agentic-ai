# Frontend & Dashboard Testing Report

- **Target:** Streamlit `1.68.0` (`frontend/dashboard.py`) on `http://127.0.0.1:8501`
- **Design:** Dark-navy industrial SCADA theme preserved unmodified.

| Test ID | Component | Test Objective | Test Steps | Expected Result | Actual Result | Status | Evidence | Issues Identified | Recommended Fixes |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :--- | :--- | :--- |
| `UI-01` | Live Service Health | Confirm Streamlit server running | `GET http://127.0.0.1:8501/_stcore/health` | `200 ok` | `200 ok` | **PASS** | Live probe | None | None |
| `UI-02` | Overview Page | KPIs, health gauge formula, non-overlapping donut, simulator | `AppTest` live sweep + `test_frontend_data.py` | 0 exceptions; `7.2%` explained; invalid `"critical"` excluded | Passed (`2` charts, `2` dataframes) | **PASS** | `AppTest` + unit tests | None | None |
| `UI-03` | Machine Monitoring | Machine/time filters, Temp/Vib/RPM trends, XSS escaping | `AppTest` live sweep + static audit | 0 exceptions; HTML escaped | Escaped `selected_machine` (F-06 fixed) | **PASS** | `AppTest` + code edit | Was missing `escape_html()` on line 117 | **Fixed:** Wrapped with `escape_html()` |
| `UI-04` | Predictive Maintenance | Rule-Based Official Assessment + NVIDIA Advisory section | `AppTest` live sweep | Displays `ai-4540e5a68498` cleanly separated from rule score | `has_ai_id=True`, `3` charts, `1` dataframe | **PASS** | Live `AppTest` | None | None |
| `UI-05` | Agent Intelligence | 6-node pipeline, 4 agent cards, NVIDIA KPI strip, filters | `AppTest` live sweep + populated filter test | Displays `ai-4540e5a68498`; status filter works | `has_ai_id=True`; filter verified | **PASS** | Live `AppTest` + `test_ai_insights.py` | None | None |
| `UI-06` | Human Approval | Pending queue, separated AI expander, 2-step confirmation | `AppTest` live + populated tests | 0 exceptions; clear separation; no auto-approval | Passed; Cancel dismisses cleanly | **PASS** | `AppTest` | None | None |
| `UI-07` | Execution History | Filters, status/priority charts, execution & audit tables | `AppTest` live sweep | 0 exceptions; matches DB counts | Passed (`2` charts, `2` dataframes) | **PASS** | Live `AppTest` | None | None |
| `UI-08` | Digital Twin | Interactive CNC schematic + Planned Omniverse label | `AppTest` live sweep | 0 exceptions; clearly labeled Simulated/Planned | Passed (`1` chart) | **PASS** | Live `AppTest` | None | None |
| `UI-09` | System Settings | Raw vs Validated DB counts, thresholds, integration matrix | `AppTest` live sweep + offline test | Accurate counts & status matrix | Passed (`3` dataframes) | **PASS** | Live `AppTest` | None | None |
| `UI-10` | Empty & Offline States | Render cleanly with empty AI history & backend unreachable | `test_streamlit_pages_render_with_empty_ai_history_and_backend_offline` | Graceful warnings/empty states, no tracebacks | Passed | **PASS** | `test_ai_insights.py` | None | None |
| `UI-11` | Browser Visual Screenshots | Visual inspection of rendered CSS/layout in Chrome | Delegate to browser subagent | Pixel-level check & screenshots | Chrome remote debugging unavailable (`DevToolsActivePort` missing) | **NOT TESTED** | Earlier browser tool message | Remote debugging not enabled | Enable `chrome://inspect/#remote-debugging` for screenshots |
