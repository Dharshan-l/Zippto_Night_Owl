# Zippto Night Owl — M7: AI Judgment & Validation Log

This document transparently evaluates **where AI helped**, **how every critical number was independently verified**, and **genuine mistakes AI made during this actual build** — including how each mistake was caught and corrected. Zero fabricated mistakes.

---

## 1. Where AI Helped Most

| Project Area | How AI Assisted | Value Delivered |
| --- | --- | --- |
| **Data Quality Discovery (M1)** | Generated profiling scripts inspecting schema, raw `repr()` values, duplicates across `source_system`, `order_id` suffix patterns (`-R`), `is_test` flags, and UTC→IST midnight flips. | Rapidly surfaced all 5 planted issues, including 2,569 *hidden* duplicates and 15,484 UTC boundary misclassifications. |
| **SQL & Python Pipeline (M2–M3)** | Built deterministic cleaning pipeline (`src/build_db.py`), indexed SQLite database (`data_clean/zippto.db`), 12 SQLite queries (`sql/business_queries.sql`), and automated 24-check SQL-vs-Python cross-validation (`src/analyze.py`). | Reproducible end-to-end build with 0 silent drops and sub-second query execution. |
| **Experiment Analysis & Stats (M4)** | Implemented SRM χ², city-balance χ², 8-metric pre-launch A/A check, Welch's t-tests, two-proportion z-tests, 2,000-resample bootstrap CIs, OLS novelty trend test, and city policy simulation (`src/experiment_m4.py`) — without requiring `scipy`/`statsmodels`. | Caught the massive novelty decay (+36.57% → −0.03% by W16) and quantified exact ₹−524k/8-wk variable CM loss. |
| **Forecasting, Dashboard & Memo (M5–M6, Bonuses)** | Built backtested 4-week forecast (`src/bonus_analysis.py`), 8-tab Streamlit + Plotly dashboard (`app/streamlit_app.py`), deterministic NLQ engine (`app/ask_engine.py`), and vector 1-page ReportLab PDF (`src/generate_cfo_memo.py`). | Clean executive presentation with verified numbers everywhere. |

---

## 2. How AI Outputs Were Independently Verified

Every AI-generated script and result was checked against strict ground-truth rules:

1. **Raw-to-Clean Assertions (`src/build_db.py`):** Hard assertions verified `unmapped_cities == 0`, `conflicting_duplicates == 0`, `orphan_refunds == 0`, `orphan_customers == 0`, `non_test_gmv_below_50 == 0`, and `order.city == store.city`.
2. **SQL vs Python Cross-Check (`outputs/sql_python_crosscheck.json`):** Executed all 12 business questions in **both** SQLite SQL and independent pandas code — **24/24 assertions passed** (`0` diff on counts; `≤ 0.05` on rounded ₹/%).
3. **Independent From-Scratch Audit (`src/audit_m2_m3.py`):** Re-read raw `orders.csv`, `stores.csv`, `experiment_assignment.csv`, `cost_rider_by_hour.csv`, and `cost_sheet.json` from scratch (without touching `data_clean/*.parquet`), confirming:
   - Exact Q5 numerators/denominators (`23,566/29,343` Night, `96,136/144,383` Day, 0 NULLs)
   - Exact calendar store-night grid (`16 × 56 = 896` store-nights, `0` zero-order nights, `₹2,060,800.00`)
   - Exact Q12 ITT denominator (`21,098` / `20,902`, all `42,000` assigned users including zero-order users)
   - Exact refund sum reconciliation (`₹-3,374,553.45`, diff = `0.000000`)
4. **Statistical Dual-Check (M4):** Analytical Welch 95% CIs cross-checked against 2,000-resample non-parametric bootstrap CIs (e.g., orders/user diff: analytical `[+0.0670, +0.1262]` vs bootstrap `[+0.0669, +0.1264]`).

---

## 3. Genuine Mistakes Made by AI During This Project (and Fixes)

These **4 actual errors** occurred during this session's build history and were caught before final delivery:

### Mistake 1 — Missed Trailing Whitespace in City Standardization *(Primary Data-Cleaning Error)*
- **What went wrong:** In the initial audit script, AI visually read `value_counts()` output and built `city_map` with exact keys `'bengaluru'`, `'hyderabad'`, etc. — without calling `.str.strip()` or printing `repr()`.
- **How it was caught:** The explicit validation print `Unmapped cities: 20665` fired immediately. Printing `repr()` exposed `'bengaluru '` (`11,624` rows) and `'hyderabad '` (`9,041` rows) with trailing spaces.
- **How it was fixed:** Replaced exact-string dictionary mapping with `orders["city"].str.strip().str.lower().map(city_map)` and added `assert orders["city_clean"].isna().sum() == 0`. Result: **0 unmapped rows** across all 340,249 records.

### Mistake 2 — Hardcoded Prose Numbers Diverged From Computed Outputs
- **What went wrong:** While drafting `csv_rows` (the `business_interpretation` text column for `reports/answers.csv`) inside `src/analyze.py` *before* running the final SQL outputs, AI wrote placeholder estimates in prose (e.g., `55.00%` night repeat rate instead of actual **`85.72%`**, `₹-25.19` night CM instead of **`₹-21.52`**, `₹34.4M` Bengaluru GMV instead of **`₹32.12M`**, `₹-55.02` Hyderabad instead of **`₹-52.14`**). Similarly, in the initial `src/bonus_analysis.py` markdown template, AI pre-wrote a hypothesis ("heavy users self-select into night delivery") before seeing the actual null result (`p = 0.9602` post-launch, DiD `p = 0.0889`).
- **How it was caught:** Human-in-the-loop review comparing every printed SQL/Python result table against the prose descriptions immediately flagged every mismatch.
- **How it was fixed:** Rewrote `csv_rows` in `src/analyze.py` to **dynamically interpolate every single number** via Python f-strings directly from `sql_map`, `dq`, and `q12_validation`, updated `src/bonus_analysis.py` and `reports/bonus_analysis.md` to state the verified null halo result, and generated `reports/CFO_Memo.pdf` entirely from JSON outputs — zero hardcoded metrics in narrative text.

### Mistake 3 — Unindexed SQLite Join Hung on Full Table Scan
- **What went wrong:** Initial `src/build_db.py` indexed `clean_orders(base_order_id)` and `delivered_orders(customer_id)`, but **forgot** to index `delivered_orders(order_id)`. As a result, Q2's `JOIN delivered_orders d ON r.base_order_id = d.order_id` triggered a nested-loop scan (`10,005 × 316,981 ≈ 3.17 billion` comparisons), causing `src/analyze.py` to hang.
- **How it was caught:** Task execution stalled past expected runtime while Q1 had returned instantly; checking the query plan immediately pointed to the missing join-key index.
- **How it was fixed:** Added `ensure_indexes()` (`idx_del_oid`, `idx_clean_status_base`, `idx_del_store_date`). Total runtime for all 12 SQL queries dropped from hanging indefinitely to **~1.2 seconds total**.

### Mistake 4 — Rounded p-Value Masked Exact Statistical Significance
- **What went wrong:** `experiment_m4.py` / `analyze.py` initially rounded `p_value` to 6 decimals (`round(v, 6)`), displaying `0.0` for Q12 (`p = 1.6436e-10`) — poor statistical reporting practice (p-values are never literally zero).
- **How it was caught:** Reviewing printed JSON output immediately caught `p_value: 0.0`.
- **How it was fixed:** Added `fmt_p()` formatting (`< 1e-4` in scientific notation, e.g., `1.64e-10`) across all outputs, reports, and dashboard tables.

---

## 4. Limitations of AI-Generated Analysis

1. **Over-confident narrative generation:** LLMs readily draft fluent executive prose containing plausible-sounding but unverified figures if narrative is written *before* code outputs are inspected. Always generate prose *after* computation and bind numbers programmatically.
2. **Domain & business nuance:** AI initially framed night on-time % (`80.31%` vs `66.58%`) positively until comparing `promised_minutes` (`15` vs `10`). Business judgment is required to catch SLA-definition shifts.
3. **Hidden experimental pitfalls:** Without explicit prompting for novelty decay, SUTVA, and pre-launch A/A checks, automated scripts often stop at the misleading headline lift (`+14.85%`, `p = 1.64e-10`).
4. **No causal awareness beyond the data:** AI cannot observe real-world rider congestion, competitor pricing, or customer sentiment outside the provided CSVs.

---

## 5. Human Validation & Final Governance

- All analytical definitions (`Night = 00:00–04:00 IST`, `Since Launch = 2026-09-28 00:00 IST`, `ITT = 42,000 assigned users`, `cost_sheet.json` formula) were anchored strictly to `questions.md` and confirmed at every stage gate (M2/M3 independent audit approved before M4; M4 readout reviewed before M5–M7).
- The final CFO recommendation (**Modify: kill ₹0 fee, keep Bengaluru, optimize Mumbai, pause/consolidate Hyderabad & Gurugram**) reflects verified P&L and novelty evidence combined with business risk trade-offs — AI accelerated execution, while disciplined verification ensured accuracy.
