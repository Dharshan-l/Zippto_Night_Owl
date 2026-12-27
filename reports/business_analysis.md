# Zippto Night Owl — M2 Unit Economics & M3 Business Questions Report

**Dataset:** `zippto_night_owl_v1.1.zip` (16 weeks: 2026-08-03 to 2026-11-22 IST)  
**Launch date:** 2026-09-28 00:00 IST (Weeks 9–16 = 56 nights)  
**Night definition:** Orders placed 00:00–04:00 IST (`hour_ist IN (0, 1, 2, 3)`); **Day** = all other hours (04:00–23:59 IST; active hours observed are 06:00–23:59 IST)  
**Primary SQL artifact:** [`sql/business_queries.sql`](../sql/business_queries.sql)  
**Structured answers table:** [`reports/answers.csv`](answers.csv)  
**Python analysis & cross-check:** [`src/analyze.py`](../src/analyze.py)

---

## Executive Summary

- **Night delivery is currently unprofitable overall** at **₹-21.52 per order** (**₹-631,513.43** total loss over 8 weeks across 29,343 delivered night orders), compared with **₹+97.17 per order** during the day (**₹+14,030,313.76** total CM) — a **₹118.69/order gap**.
- **All 4 cities lose money at night on a blended basis:** **Hyderabad** is worst (**₹-52.14/order**), followed closely by **Gurugram** (**₹-50.65/order**), **Mumbai** (**₹-9.41/order**), and **Bengaluru** (**₹-1.77/order**). Across all 16 night-enabled stores, only **1 store (`SBEN01` in Bengaluru)** is slightly margin-positive (**₹+0.25/order**, 46.21 orders/store-night).
- **Root causes of the night loss:**
  1. **Fixed store-night overhead:** ₹2,300/store-night × 896 store-nights = **₹2,060,800** (**₹70.23/order** average; >₹98/order in Gurugram & Hyderabad).
  2. **Higher rider cost:** **₹58.00/order** at night vs **₹34.81/order** blended in day (**+₹23.19/order**).
  3. **Smaller baskets:** Night AOV is **₹475.08** vs Day **₹575.30** (**-₹100.22**, or **-17.4%**), yielding **-₹21.86** less goods margin (22%).
  4. **Free-delivery subsidy:** Experiment arm pays **₹0** delivery fee vs **₹25** in control, lowering blended night delivery fee to **₹11.58/order** (vs **₹15.00** in day).
- **Refund drag adds extra downside:** Night GMV refund rate is **2.72%** vs Day **1.81%** (1.50× higher). Deducting the 22% goods-margin clawback on refunded GMV pushes night CM to **₹-24.36/order** (total **₹-714,893.05**).
- **Free-delivery experiment (Q12) passed randomization checks** (SRM p = 0.3389, city balance p = 0.4953) and lifted night orders per assigned user by **+14.85%** (0.7467 vs 0.6501, Welch t = 6.39, p = 1.64 × 10⁻¹⁰) — while sacrificing ₹25/order in delivery fee on an already loss-making shift.

---

## Cleaning Funnel Recap (Input Basis for M2 & M3)

| Stage | Row Count | Change | Notes |
| --- | ---: | ---: | --- |
| Raw `orders.csv` | 340,249 | — | 16 weeks, 2 source systems (`app`, `legacy_pos`) |
| After deduplication (`order_id`) | 336,547 | -3,702 | All 3,702 duplicate pairs match 100% on business columns after city & UTC→IST normalization |
| After test order removal (`is_test = False`) | 335,647 | -900 | `customer_id = 'C_TEST_QA'`, `gmv = ₹1.00` (917 raw rows, 17 were dupes) |
| Clean `DELIVERED` orders | **316,981** | — | Used for order/GMV/AOV/SLA/CM/repeat/experiment metrics |
| Clean `REFUNDED` rows | 10,005 | — | 100% matched 1-to-1 to delivered orders via `order_id` without `-R` suffix |
| Clean `CANCELLED` rows | 8,661 | — | Excluded from delivered metrics; `delivered_minutes` is NULL |

---

## Part 1: M2 — Unit Economics

### 1.1 Methodology & Exact Formulas

Sources: `cost_sheet.json` and `cost_rider_by_hour.csv`.

```text
Goods Value after Discount = GMV - Discount
Goods Margin (22%)         = 0.22 × (GMV - Discount)
Net Revenue                = Goods Margin + Delivery Fee
Variable CM (before store) = Net Revenue - Rider Cost - Packaging Cost (₹7.00)
Contribution Margin (CM)   = Variable CM - Night Store Cost Allocated
```

**Cost parameters:**
- Gross margin on goods: **22.0%**
- Packaging cost: **₹7.00 / order** (all hours)
- Rider cost per order by hour (`cost_rider_by_hour.csv`):
  - **00:00–03:59 IST (Night):** **₹58.00 / order**
  - **04:00–05:59 & 22:00–23:59 IST:** **₹42.00 / order** (note: no orders placed 04:00–05:59)
  - **06:00–21:59 IST:** **₹34.00 / order**
- Night store fixed cost: **₹2,300.00 / night-enabled store / night**
  - **16** night-enabled stores (`4 per city` in `stores.csv` where `night_enabled = True`) × **56** nights (`2026-09-28` to `2026-11-22`) = **896 store-nights**
  - Total fixed night store cost = **896 × ₹2,300 = ₹2,060,800.00**
  - **Zero-order store-night check:** Cross-joining all 16 night-enabled stores × 56 dates in SQL (`sql/business_queries.sql`) confirmed **0 zero-order store-nights** (minimum observed volume is 10 orders/store-night; maximum is 66; mean is 32.75). The cross-join logic still captures any zero-order store-night if the window or dataset changes.

### 1.2 Night vs Day P&L Bridge (Since Launch: Weeks 9–16)

| Component | Night (₹/order) | Night Total (₹) | Day (₹/order) | Day Total (₹) | Night vs Day (₹/order) |
| --- | ---: | ---: | ---: | ---: | ---: |
| **Delivered Orders** | **29,343** | — | **144,383** | — | **16.89% share** |
| Gross GMV | 475.08 | 13,940,154.26 | 575.30 | 83,063,651.18 | -100.22 |
| Less: Promo Discounts | -10.84 | -318,078.94 | -11.73 | -1,693,106.82 | +0.89 |
| Goods Value after Discounts | 464.24 | 13,622,075.32 | 563.57 | 81,370,544.36 | -99.33 |
| **Goods Margin (22%)** | **102.13** | **2,996,856.57** | **123.99** | **17,901,519.76** | **-21.86** |
| Plus: Delivery Fee | +11.58 | +339,725.00 | +15.00 | +2,165,745.00 | -3.42 |
| **Net Revenue** | **113.71** | **3,336,581.57** | **138.99** | **20,067,264.76** | **-25.28** |
| Less: Rider Cost | -58.00 | -1,701,894.00 | -34.81 | -5,026,270.00 | -23.19 |
| Less: Packaging Cost | -7.00 | -205,401.00 | -7.00 | -1,010,681.00 | 0.00 |
| **Variable CM (before store cost)** | **48.71** | **1,429,286.57** | **97.17** | **14,030,313.76** | **-48.46** |
| Less: Night Store Fixed Cost (896 SN) | -70.23 | -2,060,800.00 | 0.00 | 0.00 | -70.23 |
| **Contribution Margin (Base, Q6)** | **-21.52** | **-631,513.43** | **+97.17** | **+14,030,313.76** | **-118.69** |
| *CM as % of GMV* | *-4.53%* | — | *+16.89%* | — | *-21.42 pp* |
| *Sensitivity: Less 22% Refund Margin Hit* | *-2.84* | *-83,379.62* | *-2.29* | *-330,832.21* | *-0.55* |
| ***CM after Refund Margin Clawback*** | ***-24.36*** | ***-714,893.05*** | ***+94.88*** | ***+13,699,481.55*** | ***-119.24*** |
| *Sensitivity: Full 100% Refund GMV Clawback* | *-34.44* | *-1,010,511.71* | *+86.76* | *+12,526,531.01* | *-121.20* |

> **Are night orders profitable?** **No.** Under the official `cost_sheet.json` formula, night orders generate **+₹48.71/order** before fixed store cost, which covers only **69.4%** of the **₹70.23/order** fixed store-night cost — leaving a net loss of **₹-21.52/order** (**₹-631.5k** over 8 weeks, or **~₹-4.10M annualized** if run at the same volume/mix). Every night-enabled store averages **32.75 orders/night**, whereas **47.2 orders/night** are required to break even at the current blended economics.

### 1.3 Contribution Margin by Hour Band (Since Launch)

| Hour Band (IST) | Orders | GMV / Order (₹) | Net Rev / Order (₹) | Rider Cost (₹) | Packaging (₹) | Store Cost (₹) | CM / Order (₹) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **00–03 (Night)** | 29,343 | 475.08 | 113.71 | 58.00 | 7.00 | 70.23 | **-21.52** |
| 06–11 (Morning) | 30,545 | 573.51 | 138.61 | 34.00 | 7.00 | 0.00 | **+97.61** |
| 12–16 (Afternoon) | 39,435 | 579.37 | 139.88 | 34.00 | 7.00 | 0.00 | **+98.88** |
| 17–21 (Evening) | 59,747 | 573.48 | 138.58 | 34.00 | 7.00 | 0.00 | **+97.58** |
| 22–23 (Late) | 14,656 | 575.48 | 139.02 | 42.00 | 7.00 | 0.00 | **+90.02** |

*Note: 04–05 IST has zero delivered orders across the entire 16-week dataset.*

### 1.4 Individual Night Hours (00:00–03:59 IST)

Volume decays sharply after midnight, though fixed store cost allocated proportionally per order produces consistent per-order economics across all four night hours:

| Hour (IST) | Orders | Share of Night | GMV / Order (₹) | Delivery Fee (₹) | Net Rev (₹) | Rider Cost (₹) | CM / Order (₹) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 00:00–00:59 | 12,281 | 41.9% | 475.64 | 11.56 | 113.85 | 58.00 | -21.38 |
| 01:00–01:59 | 8,796 | 30.0% | 473.46 | 11.44 | 113.20 | 58.00 | -22.04 |
| 02:00–02:59 | 5,303 | 18.1% | 475.11 | 11.83 | 113.93 | 58.00 | -21.30 |
| 03:00–03:59 | 2,963 | 10.1% | 477.45 | 11.59 | 114.24 | 58.00 | -20.99 |

*Operational note: If stores closed at 02:00 instead of 04:00 without proportional fixed-cost savings, fixed store cost per remaining order would actually worsen; savings require lower staffing/shift hours.*

### 1.5 City-Wise Night Unit Economics (Ranked Worst to Best)

Each city operates **4 night-enabled stores × 56 nights = 224 store-nights** (₹515,200 fixed store cost per city over 8 weeks).

| City | Night Orders | Ord / Store-Night | Net Rev / Order (₹) | Rider (₹) | Pkg (₹) | Store Cost / Ord (₹) | Var CM (₹) | **CM / Order (₹)** | Total Night CM (₹) | Break-Even Ord / SN (Blended) | Break-Even Gap |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Hyderabad** | 5,061 | 22.59 | 114.65 | 58.00 | 7.00 | 101.80 | +49.65 | **-52.14** | -263,897.81 | 46.3 | -23.7 |
| **Gurugram** | 5,239 | 23.39 | 112.68 | 58.00 | 7.00 | 98.34 | +47.68 | **-50.65** | -265,375.95 | 48.2 | -24.8 |
| **Mumbai** | 8,973 | 40.06 | 113.01 | 58.00 | 7.00 | 57.42 | +48.01 | **-9.41** | -84,412.69 | 47.9 | -7.8 |
| **Bengaluru** | 10,070 | 44.96 | 114.39 | 58.00 | 7.00 | 51.16 | +49.39 | **-1.77** | -17,826.98 | 46.6 | -1.6 |

> **Worst city:** **Hyderabad** has the most negative contribution margin per night order at **₹-52.14/order** (₹-263,897.81 total), slightly worse than **Gurugram** at **₹-50.65/order** (₹-265,375.95 total loss — marginally larger total rupee loss because Gurugram has 178 more orders). Together, Hyderabad and Gurugram drive **83.8%** of total night losses (`₹-529.3k` of `₹-631.5k`) because order density is barely **half** of Bengaluru/Mumbai.

### 1.6 Night Economics by Experiment Group, Promo Code & Break-Even Sensitivity

| Segment (Night Since Launch) | Orders | GMV / Order (₹) | Discount (₹) | Delivery Fee (₹) | Net Rev (₹) | Var CM (₹) | Store Cost (₹) | **CM / Order (₹)** | Break-Even Ord / SN |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `control` (₹25 fee) | 13,589 | 474.54 | 10.97 | 25.00 | 126.99 | +61.99 | 70.30 | **-8.31** | **37.1** |
| `free_delivery` (₹0 fee) | 15,754 | 475.54 | 10.74 | 0.00 | 102.26 | +37.26 | 70.17 | **-32.91** | **61.7** |
| Promo: `NIGHT15` | 5,317 | 472.33 | 59.82 | 11.46 | 102.41 | +37.41 | 70.32 | **-32.91** | 61.5 |
| Promo: `NONE` | 24,026 | 475.68 | 0.00 | 11.60 | 116.21 | +51.21 | 70.21 | **-19.00** | 44.9 |

**Store-level extremes (out of 16 night-enabled stores):**
- **Only profitable store:** `SBEN01` (Bengaluru) — 2,588 orders (46.21/store-night), **₹+0.25/order** (₹+636.62 total CM).
- **Next best:** `SBEN03` (**₹-2.28/order**), `SBEN00` (**₹-2.36/order**), `SBEN02` (**₹-2.75/order**).
- **Worst stores:** `SHYD02` (**₹-54.05/order**), `SHYD00` (**₹-53.82/order**), `SGUR00` (**₹-53.13/order**), `SHYD01` (**₹-52.31/order**).

**Fee-normalized thought experiment (holding current volume constant, ₹25 fee):**
- If all night orders paid the ₹25 control fee (ignoring the ~13% volume drop observed when removing free delivery), break-even drops to **~37.1 orders/store-night**:
  - **Bengaluru** (44.96 ord/sn) → ~**₹+11.48/order**
  - **Mumbai** (40.06 ord/sn) → ~**₹+4.26/order**
  - **Gurugram** (23.39 ord/sn) → ~**₹-37.03/order**
  - **Hyderabad** (22.59 ord/sn) → ~**₹-39.03/order**
- *Note: M4 will properly evaluate the exact fee-vs-volume tradeoff using the randomized experiment arms.*

---

## Part 2: M3 — All 12 Business Questions

All queries are saved verbatim in [`sql/business_queries.sql`](../sql/business_queries.sql) and executed directly against `data_clean/zippto.db`.

### Summary Table

| # | Question | Exact Answer | SQL Ref | Cross-Check |
| --- | --- | --- | --- | :---: |
| **Q1** | Delivered orders after cleaning (16 weeks) | **316,981** | `Q1` | PASS |
| **Q2** | Net GMV by city since launch (ranked) | **#1 Bengaluru:** ₹32,123,771.74 · **#2 Mumbai:** ₹29,164,027.49 · **#3 Gurugram:** ₹17,017,372.66 · **#4 Hyderabad:** ₹16,815,852.52 | `Q2` | PASS |
| **Q3** | Night order share since launch (%) | **16.89%** (`16.8904%`; 29,343 / 173,726) | `Q3` | PASS |
| **Q4** | AOV (GMV), Night vs Day since launch | **Night:** ₹475.08 · **Day:** ₹575.30 | `Q4` | PASS |
| **Q5** | On-time % (≤ promised min), Night vs Day | **Night:** 80.31% (12.51 / 15 min) · **Day:** 66.58% (9.12 / 10 min) | `Q5` | PASS |
| **Q6** | CM per order, Night vs Day (incl. 0-order SN) | **Night:** ₹-21.52 · **Day:** ₹+97.17 | `Q6` | PASS |
| **Q7** | Most negative night CM/order city | **Hyderabad** (**₹-52.14 / order**; 22.59 ord/store-night) | `Q7` | PASS |
| **Q8** | Night repeat rate (≥2 orders among buyers) | **85.72%** (7,687 / 8,968 night customers) | `Q8` | PASS |
| **Q9** | Refund rate (refunded GMV % of GMV) | **Night:** 2.72% (₹378,998.28) · **Day:** 1.81% (₹1,503,782.75) | `Q9` | PASS |
| **Q10** | Duplicate order rows removed | **3,702** | `Q10` | PASS |
| **Q11** | Raw rows stamped in UTC | **102,224** (30.04% of raw rows) | `Q11` | PASS |
| **Q12** | Experiment: night orders/user & % lift | **Free Delivery:** 0.7467 · **Control:** 0.6501 · **Lift:** **+14.85%** (p = 1.64 × 10⁻¹⁰) | `Q12` | PASS |

### Detailed Question-by-Question Notes

- **Q1 — Total Delivered Orders (`316,981`):** After deduplicating on `order_id` (-3,702) and removing `is_test = True` (-900 unique), 335,647 unique non-test records remain: **316,981 `DELIVERED`**, 10,005 `REFUNDED`, and 8,661 `CANCELLED`.
- **Q2 — Net GMV by City Since Launch (Ranked):**
  - Formula: `Net GMV = SUM(delivered GMV) + SUM(negative refund GMV linked via base_order_id)`.
  - Total net GMV across all 4 cities since launch = **₹95,121,024.41** (gross ₹97,003,805.44 minus refunds ₹1,882,781.03).
  - Bengaluru (₹32.12M) and Mumbai (₹29.16M) together generate **64.4%** of total net GMV.
- **Q3 — Night Order Share (`16.89%`):** `29,343 / 173,726 × 100 = 16.8904%`. Nearly 1 in 6 post-launch orders occurs between 00:00 and 04:00 IST.
- **Q4 — Average Order Value (`Night: ₹475.08 | Day: ₹575.30`):** Night baskets are **₹100.22 (-17.4%)** smaller than day baskets, consistent with late-night convenience/snack missions rather than planned grocery fills.
- **Q5 — On-Time Delivery % (`Night: 80.31% | Day: 66.58%`):** **Important nuance:** Headline SLA appears *better* at night only because the promised SLA was widened by 50% (**15 min** at night vs **10 min** in day). Actual average delivery time is **12.51 min** at night vs **9.12 min** in day (**+3.39 min, or +37.2% slower**).
- **Q6 — Contribution Margin per Order (`Night: ₹-21.52 | Day: ₹+97.17`):** See full P&L waterfall in Part 1.2. Verified with explicit `stores CROSS JOIN all_nights` grid (896 store-nights, 0 zero-order store-nights, ₹2,060,800 fixed cost).
- **Q7 — Most Negative City (`Hyderabad: ₹-52.14/order`):** Full ranking: Hyderabad (-₹52.14) < Gurugram (-₹50.65) < Mumbai (-₹9.41) < Bengaluru (-₹1.77). Driven almost entirely by low orders/store-night (22.59 in Hyderabad vs 44.96 in Bengaluru) failing to dilute the ₹2,300 fixed store-night cost.
- **Q8 — Night Repeat Rate (`85.72%`):** Of **8,968** distinct customers with ≥1 delivered night order since launch, **7,687** placed ≥2 night orders. Strong repeat engagement confirms genuine demand — making unit-economics repair critical so repeat growth creates profit rather than magnifying losses.
- **Q9 — Refund Rate (`Night: 2.72% | Day: 1.81%`):**
  - Order-level refund incidence: Night **4.62%** (1,357 / 29,343) vs Day **2.99%** (4,320 / 144,383).
  - GMV refund rate: Night **2.72%** (₹378,998.28 / ₹13,940,154.26) vs Day **1.81%** (₹1,503,782.75 / ₹83,063,651.18) — **1.50× higher** at night.
  - Note: Every refund row in the dataset occurs **exactly 6.0 hours** after the delivered order timestamp and refunds between 20% and 100% of original GMV (mean 60.0%).
- **Q10 — Duplicate Order Rows Removed (`3,702`):**
  - **Methodology:** Before deduplication, we standardized city spellings (including trailing spaces on `'bengaluru '` and `'hyderabad '`) and converted `legacy_pos` UTC timestamps to IST. We then verified that all 3,702 duplicate `order_id` pairs (group size = 2 for every pair) matched identically across **every business column** (`customer_id`, `store_id`, `rider_id`, `city_clean`, `created_at_ist`, `status`, `gmv`, `discount`, `delivery_fee`, `promo_code`, `promised_minutes`, `delivered_minutes`, `is_test`).
  - Only **1,133** appeared as exact duplicates on raw columns; **2,569 hidden duplicates** differed only in `source_system` (1,547 pairs spanning `app` vs `legacy_pos`) and/or raw `city` spelling (1,794 pairs). Breakdown of removed rows: 3,477 `DELIVERED`, 123 `REFUNDED`, 102 `CANCELLED` (17 were also `is_test = True`).
  - We kept the `app` (native IST) record deterministically when both systems emitted the same order.
- **Q11 — Raw Rows Stamped in UTC (`102,224`):**
  - Identified by `source_system = 'legacy_pos' AND created_at LIKE '%Z'` (exact 100% agreement between `source_system` and `Z` suffix; **30.04%** of raw rows).
  - After cleaning, 95,320 delivered rows originated in UTC. **Impact of missing +05:30 conversion:** **15,484** cleaned delivered orders would be misclassified across the midnight night/day boundary (8,769 true night orders wrongly labeled day; 6,715 true day orders wrongly labeled night).
- **Q12 — Free-Delivery Experiment (`+14.85%` Lift):**
  - **Denominator:** All 42,000 assigned users in `experiment_assignment.csv` (Intention-to-Treat, zero missing/duplicate user IDs, 100% overlap with `customers.csv`).
  - `free_delivery`: **15,754** night orders / **21,098** assigned users = **0.7467 orders/user**.
  - `control`: **13,589** night orders / **20,902** assigned users = **0.6501 orders/user**.
  - **Absolute diff:** **+0.0966 orders/user** (95% CI: `[+0.0670, +0.1262]`, SE = `0.0151`).
  - **Relative lift:** `((0.746706 - 0.650129) / 0.650129) × 100 = +14.85%`.
  - **Validation:**
    - **SRM check** (50/50 expected): χ² = **0.9147**, p = **0.3389** → **PASS** (no sample ratio mismatch).
    - **City balance:** χ² = **2.4062** (df = 3), p = **0.4953** → **PASS**.
    - **Welch's two-sample t-test:** t = **6.3914**, **p = 1.64 × 10⁻¹⁰** → **Highly statistically significant**.
  - *Note:* Full experiment readout (pre-launch A/A check, conversion, AOV, CM/user, novelty decay across weeks 9–16, subgroup effects, and SUTVA/interference risks) awaits approval for **M4**.

---

## Part 3: Final Validation Matrix

### SQL vs Python Cross-Check (`outputs/sql_python_crosscheck.json`)
- **24 / 24 assertions PASSED** (0 failures), tolerance `0` on integer counts and `≤ 0.05` on rounded INR/percentage metrics.

| Check Group | SQL Value | Python Value | Status |
| --- | ---: | ---: | :---: |
| Q1 Delivered orders | 316,981 | 316,981 | PASS |
| Q2 Net GMV (all 4 cities) | 32,123,771.74 / 29,164,027.49 / 17,017,372.66 / 16,815,852.52 | Exact match | PASS |
| Q3 Night share (%) | 16.8904 | 16.8904 | PASS |
| Q4 AOV Night / Day (₹) | 475.08 / 575.30 | 475.08 / 575.30 | PASS |
| Q5 On-time % Night / Day | 80.31 / 66.58 | 80.31 / 66.58 | PASS |
| Q6 CM/order Night / Day (₹) | -21.52 / +97.17 | -21.52 / +97.17 | PASS |
| Q7 Night CM/order (4 cities, ₹) | -52.14 / -50.65 / -9.41 / -1.77 | Exact match | PASS |
| Q8 Night repeat rate (%) | 85.72 | 85.72 | PASS |
| Q9 Refund rate Night / Day (%) | 2.72 / 1.81 | 2.72 / 1.81 | PASS |
| Q10 Duplicates removed | 3,702 | 3,702 | PASS |
| Q11 Raw UTC rows | 102,224 | 102,224 | PASS |
| Q12 Treat / Ctrl / Lift % | 0.7467 / 0.6501 / +14.85% | Exact match | PASS |

### Reconciliation Checks
- Q3 Night orders (**29,343**) = Q12 Treat (**15,754**) + Q12 Control (**13,589**) = **29,343** ✅
- Q2 City order counts (**58,749 + 53,326 + 31,009 + 30,642**) = **173,726** = Q3 denominator ✅
- Q2 Total Net GMV (**₹95,121,024.41**) = Post-launch GMV (**₹97,003,805.44**) − Refunds (**₹1,882,781.03**) ✅
- Fixed night store cost: **16 stores × 56 nights × ₹2,300 = ₹2,060,800.00** (0 zero-order store-nights) ✅
- Refund linkage: **10,005 / 10,005** refund rows linked 1-to-1 to delivered orders; 0 unmatched, 0 linked to cancelled ✅
- City referential consistency: **0** mismatches between cleaned `orders.city_clean` and `stores.city` ✅

---

## Part 4: Assumptions & Limitations

1. **Refunds in Contribution Margin:** The official `cost_sheet.json` note specifies `Net revenue = 22% of (GMV - discount) + delivery fee` without deducting refunds. We follow that exact formula for Q6/Q7 to align with `questions.md`, and report refund-adjusted sensitivities alongside it (**₹-24.36/order** after 22% goods-margin clawback; **₹-34.44/order** if 100% of refunded GMV were absorbed).
2. **Night Store Fixed Cost Allocation:** Fixed ₹2,300/store-night is allocated across all 16 night-enabled stores × 56 nights (`2026-09-28` to `2026-11-22`). When sliced by hour (00–03), experiment arm, or promo code, fixed cost is allocated proportionally to order share because the store stays open for all orders in the shift.
3. **Rider Cost Assumptions:** Uses `cost_rider_by_hour.csv` flat per-order cost by IST hour of order placement (₹58 at 00–03, ₹42 at 22–23, ₹34 at 06–21). Does not model idle rider guarantees, batching, or surge variance.
4. **No Cancelled-Order Cost:** Cancelled orders (8,661 cleaned, 2.66% of non-refunded) are excluded per `questions.md` definitions; any pick/pack or cancellation penalty cost is not modeled.
5. **Q12 Is Intention-to-Treat Headline Only:** The Q12 readout checks assignment balance (SRM + city) and overall order-frequency lift, but does **not** yet assess novelty decay over weeks 9–16, day-order cannibalization, AOV/CM impact, or SUTVA interference — those belong to **M4** upon approval.
6. **Raw Data Preserved:** Original files under `data/` are untouched; all cleaned artifacts reside in `data_clean/`.

---

*End of M2 & M3 deliverable. Awaiting approval before proceeding to M4 (Experiment Readout) and M5 (Dashboard).*
