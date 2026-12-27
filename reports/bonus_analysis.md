# Zippto Night Owl — Bonus Analyses

## Bonus 1: Four-Week Night Demand Forecast (Weeks 17–20: 2026-11-23 to 2026-12-20)

- **Selected model:** **OLS Day-of-Week Mean (Steady-State W12–W16, 35 days)** (lowest holdout RMSE in backtesting)
- **4-week total forecast (28 days):** **14,272 night orders** (avg **509.7 orders/night**)
- **Next week (Week 17) forecast:** **3,568 night orders** (95% PI: `[3,461, 3,675]`)
- **Interactive chart:** [`reports/forecast_4wk.html`](forecast_4wk.html) · **Daily CSV:** [`reports/forecast_4wk.csv`](forecast_4wk.csv)

### 1.1 Historical Trend & Seasonality Diagnostics
- **Overall launch trend (W9–W16):** `-1.05 orders/day` (front-loaded by the Week 9–10 free-delivery novelty spike: W9 = `3,946`, W16 = `3,538`).
- **Steady-state trend (W12–W16):** `-0.03 orders/day` (flat once novelty faded).
- **Day-of-week seasonality:** Max-to-min DOW spread is **`5.69%`** (W9–W16 avg Mon–Sun: `{'Monday': 516.8, 'Tuesday': 530.0, 'Wednesday': 538.5, 'Thursday': 509.5, 'Friday': 526.2, 'Saturday': 520.8, 'Sunday': 526.1}`).

### 1.2 Holdout Backtest Results (Train: W9–W14, 42 days → Validate: W15–W16, 14 days)

| Model | MAE (ord/day) | RMSE (ord/day) | MAPE (%) | Bias (ord/day) |
| --- | ---: | ---: | ---: | ---: |
| Seasonal Naive (Prior Week Same DOW) | 19.36 | 27.33 | 3.91% | +12.07 |
| OLS Trend + DOW (W9-W14) | 23.60 | 26.70 | 4.61% | -18.19 |
| OLS DOW Mean (W9-W14, no trend) | 23.40 | 29.34 | 4.76% | +21.98 |
| OLS DOW Mean (Steady-State W12-W14) | 16.12 | 20.34 | 3.24% | +3.69 |

*Note: Extrapolating the W9–W14 downward novelty slope introduces negative bias in W15–W16. Fitting the steady-state day-of-week model avoids over-projecting the launch decay.*

### 1.3 Weekly Forecast (Weeks 17–20)

| Week | Date Range | Forecast Orders | Avg / Night | 80% PI | 95% PI |
| --- | --- | ---: | ---: | :---: | :---: |
| **W17** | 2026-11-23 to 2026-11-29 | **3,568** | 509.7 | `[3,498, 3,638]` | `[3,461, 3,675]` |
| **W18** | 2026-11-30 to 2026-12-06 | **3,568** | 509.7 | `[3,498, 3,638]` | `[3,461, 3,675]` |
| **W19** | 2026-12-07 to 2026-12-13 | **3,568** | 509.7 | `[3,498, 3,638]` | `[3,461, 3,675]` |
| **W20** | 2026-12-14 to 2026-12-20 | **3,568** | 509.7 | `[3,498, 3,638]` | `[3,461, 3,675]` |

### 1.4 City-Level 4-Week Allocation (Based on W12–W16 Steady-State Shares)

| City | Share (%) | 4-Wk Forecast Orders | Avg / Night | Projected Ord / Store-Night |
| --- | ---: | ---: | ---: | ---: |
| Bengaluru | 34.00% | 4,852 | 173.3 | 43.32 |
| Mumbai | 30.78% | 4,394 | 156.9 | 39.23 |
| Gurugram | 18.07% | 2,579 | 92.1 | 23.03 |
| Hyderabad | 17.15% | 2,447 | 87.4 | 21.85 |

*Implication:* Under status quo (no policy change), **Gurugram** and **Hyderabad** stay far below break-even (`~37` ord/SN at ₹25 fee) over the next 4 weeks.

---

## Extra Bonus: Do Night Users Order More During the Day Too?

- **Night users (`≥1` night order post-launch):** **8,968** users · **Day-only/non-night users:** **33,032** users.
- **Naive post-launch comparison (W9–W16):** Night users averaged **3.439** day orders vs **3.437** for others (**+0.05%**, `p = 0.9602`).
- **Pre-launch baseline check (W1–W8):** The exact same users averaged **3.454** vs **3.399** (**+1.61%**, `p = 0.1302`).
- **Difference-in-Differences (post − pre change):** **`-0.053` orders** (`p = 0.0889`, 95% CI `[-0.114, +0.008]`).
- **Causal experiment check (`free_delivery` vs `control` ITT on day orders):** **`+0.033` orders** (`+0.95%`, `p = 0.2752`).

| Night Orders (W9–W16) | Users | Pre-Launch Day Avg (W1–W8) | Post-Launch Day Avg (W9–W16) | Change (Post − Pre) |
| --- | ---: | ---: | ---: | ---: |
| 0 | 33,032 | 3.399 | 3.437 | +0.038 |
| 1 | 1,281 | 3.340 | 3.425 | +0.086 |
| 2 | 2,056 | 3.459 | 3.445 | -0.015 |
| 3 | 2,060 | 3.499 | 3.451 | -0.048 |
| 4+ | 3,571 | 3.466 | 3.434 | -0.032 |

**Conclusion:** **No — night users do NOT order meaningfully more during the day.** Both raw post-launch (`3.439` vs `3.437`, `p = 0.9602`), pre-launch baseline (`3.454` vs `3.399`, `p = 0.1302`), Difference-in-Differences (`-0.053`, `p = 0.0889`), and the randomized experiment check on day orders (`+0.033`, `p = 0.2752`) show no statistically significant day-order halo (or cannibalization).
