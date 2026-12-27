"""M2 Unit Economics & M3 All 12 Business Questions (SQLite + Python cross-checked).

Inputs:
    data/cost_sheet.json
    data/cost_rider_by_hour.csv
    data_clean/zippto.db
    data_clean/delivered_orders.parquet
    data_clean/store_nights.parquet
    data_clean/experiment_assignment.parquet
    data_clean/customers.parquet
    outputs/data_quality.json

Outputs:
    sql/business_queries.sql
    reports/answers.csv
    outputs/q12_answers.json
    outputs/unit_economics.json
    outputs/sql_python_crosscheck.json
"""
from __future__ import annotations

import json
import math
import sqlite3
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CLEAN_DIR = ROOT / "data_clean"
OUTPUT_DIR = ROOT / "outputs"
SQL_DIR = ROOT / "sql"
REPORTS_DIR = ROOT / "reports"
DB_PATH = CLEAN_DIR / "zippto.db"


# ---------- Statistical helpers (exact normal approximation for large n) ----------
def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def two_sided_z_p(z: float) -> float:
    return max(0.0, min(1.0, 2.0 * (1.0 - norm_cdf(abs(z)))))


def chi2_df1_p(chi2_stat: float) -> float:
    return two_sided_z_p(math.sqrt(max(0.0, chi2_stat)))


def welch_test(x1: np.ndarray, x2: np.ndarray) -> dict:
    n1, n2 = len(x1), len(x2)
    m1, m2 = float(np.mean(x1)), float(np.mean(x2))
    v1, v2 = float(np.var(x1, ddof=1)), float(np.var(x2, ddof=1))
    diff = m1 - m2
    se = math.sqrt(v1 / n1 + v2 / n2)
    t_stat = diff / se if se > 0 else 0.0
    p_val = two_sided_z_p(t_stat)
    return {
        "treat_mean": m1,
        "ctrl_mean": m2,
        "diff": diff,
        "lift_pct": (diff / m2 * 100.0) if m2 != 0 else np.nan,
        "se": se,
        "t_stat": t_stat,
        "p_value": p_val,
        "ci_95_lo": diff - 1.959964 * se,
        "ci_95_hi": diff + 1.959964 * se,
        "significant_05": bool(p_val < 0.05),
    }


def chi2_contingency_2xK(table: np.ndarray) -> dict:
    obs = table.astype(float)
    row_sums = obs.sum(axis=1, keepdims=True)
    col_sums = obs.sum(axis=0, keepdims=True)
    exp = row_sums @ col_sums / obs.sum()
    stat = float(((obs - exp) ** 2 / exp).sum())
    df = (obs.shape[0] - 1) * (obs.shape[1] - 1)
    if df == 1:
        p_val = chi2_df1_p(stat)
    else:
        z = ((stat / df) ** (1.0 / 3.0) - (1.0 - 2.0 / (9.0 * df))) / math.sqrt(2.0 / (9.0 * df))
        p_val = max(0.0, min(1.0, 1.0 - norm_cdf(z)))
    return {"chi2": stat, "df": int(df), "p_value": p_val}


# ---------- M3 SQL Queries (SQLite) ----------
Q12_SQL = [
    {
        "id": "Q1",
        "title": "Total Delivered Orders (All 16 Weeks)",
        "question": "How many delivered orders are there after cleaning (all 16 weeks)?",
        "sql": """SELECT COUNT(*) AS delivered_orders
FROM delivered_orders;""",
    },
    {
        "id": "Q2",
        "title": "Net GMV by City Since Launch (Ranked)",
        "question": "What is the net GMV (GMV minus refunds) by city since launch? Rank the cities.",
        "sql": """WITH del AS (
    SELECT city_clean AS city, SUM(gmv) AS gross_gmv, COUNT(*) AS orders
    FROM delivered_orders
    WHERE since_launch = 1
    GROUP BY city_clean
),
ref AS (
    SELECT d.city_clean AS city, SUM(r.gmv) AS refund_gmv
    FROM clean_orders r
    JOIN delivered_orders d ON r.base_order_id = d.order_id
    WHERE r.status = 'REFUNDED' AND d.since_launch = 1
    GROUP BY d.city_clean
)
SELECT
    RANK() OVER (ORDER BY (del.gross_gmv + COALESCE(ref.refund_gmv, 0)) DESC) AS city_rank,
    del.city,
    del.orders,
    ROUND(del.gross_gmv, 2) AS gross_gmv_inr,
    ROUND(COALESCE(ref.refund_gmv, 0), 2) AS refund_gmv_inr,
    ROUND(del.gross_gmv + COALESCE(ref.refund_gmv, 0), 2) AS net_gmv_inr
FROM del
LEFT JOIN ref ON del.city = ref.city
ORDER BY city_rank;""",
    },
    {
        "id": "Q3",
        "title": "Night Order Share Since Launch (%)",
        "question": "What share of orders since launch are night orders (%)?",
        "sql": """SELECT
    SUM(CASE WHEN is_night = 1 THEN 1 ELSE 0 END) AS night_orders,
    COUNT(*) AS total_orders_since_launch,
    ROUND(100.0 * SUM(CASE WHEN is_night = 1 THEN 1 ELSE 0 END) / COUNT(*), 4) AS night_share_pct
FROM delivered_orders
WHERE since_launch = 1;""",
    },
    {
        "id": "Q4",
        "title": "Average Order Value (GMV) - Night vs Day",
        "question": "What is the average order value (GMV) of night orders and of day orders since launch?",
        "sql": """SELECT
    period,
    COUNT(*) AS orders,
    ROUND(SUM(gmv), 2) AS total_gmv_inr,
    ROUND(AVG(gmv), 2) AS aov_gmv_inr
FROM delivered_orders
WHERE since_launch = 1
GROUP BY period
ORDER BY period DESC;""",
    },
    {
        "id": "Q5",
        "title": "On-Time Delivery % - Night vs Day",
        "question": "What is the on-time % (delivered within the promised minutes) for night and for day orders since launch?",
        "sql": """SELECT
    period,
    COUNT(*) AS orders,
    SUM(CASE WHEN delivered_minutes <= promised_minutes THEN 1 ELSE 0 END) AS on_time_orders,
    ROUND(100.0 * AVG(CASE WHEN delivered_minutes <= promised_minutes THEN 1.0 ELSE 0.0 END), 2) AS on_time_pct,
    ROUND(AVG(promised_minutes), 2) AS avg_promised_min,
    ROUND(AVG(delivered_minutes), 2) AS avg_delivered_min
FROM delivered_orders
WHERE since_launch = 1
GROUP BY period
ORDER BY period DESC;""",
    },
    {
        "id": "Q6",
        "title": "Contribution Margin per Order - Night vs Day",
        "question": "What is the contribution margin per order for night and for day orders since launch (net revenue after discounts, minus rider cost, packaging and night store cost, including store-nights with no orders)?",
        "sql": """WITH all_nights AS (
    -- Calendar cross-join guarantees zero-order store-nights are included in fixed cost
    SELECT DISTINCT order_date
    FROM delivered_orders
    WHERE since_launch = 1
),
store_night_grid AS (
    SELECT
        s.store_id,
        s.city,
        n.order_date,
        2300.0 AS fixed_cost_inr,
        COALESCE(o.night_orders, 0) AS night_orders
    FROM stores s
    CROSS JOIN all_nights n
    LEFT JOIN (
        SELECT store_id, order_date, COUNT(*) AS night_orders
        FROM delivered_orders
        WHERE since_launch = 1 AND is_night = 1
        GROUP BY store_id, order_date
    ) o ON s.store_id = o.store_id AND n.order_date = o.order_date
    WHERE s.night_enabled = 1
),
fixed_night AS (
    SELECT
        COUNT(*) AS total_store_nights,
        SUM(CASE WHEN night_orders = 0 THEN 1 ELSE 0 END) AS zero_order_store_nights,
        SUM(fixed_cost_inr) AS total_night_store_cost
    FROM store_night_grid
),
order_pnl AS (
    SELECT
        d.period,
        d.is_night,
        COUNT(*) AS orders,
        SUM(d.gmv) AS gmv,
        SUM(d.discount) AS discounts,
        SUM(0.22 * (d.gmv - d.discount) + d.delivery_fee) AS net_revenue,
        SUM(r.rider_cost_per_order) AS rider_cost,
        SUM(7.0) AS packaging_cost
    FROM delivered_orders d
    JOIN cost_rider_by_hour r ON d.hour_ist = r.hour
    WHERE d.since_launch = 1
    GROUP BY d.period, d.is_night
)
SELECT
    p.period,
    p.orders,
    ROUND(p.gmv / p.orders, 2) AS gmv_per_order,
    ROUND(p.discounts / p.orders, 2) AS discount_per_order,
    ROUND(p.net_revenue / p.orders, 2) AS net_rev_per_order,
    ROUND(p.rider_cost / p.orders, 2) AS rider_cost_per_order,
    ROUND(p.packaging_cost / p.orders, 2) AS packaging_per_order,
    ROUND(CASE WHEN p.is_night = 1 THEN f.total_night_store_cost / p.orders ELSE 0.0 END, 2) AS night_store_cost_per_order,
    ROUND((p.net_revenue - p.rider_cost - p.packaging_cost
        - CASE WHEN p.is_night = 1 THEN f.total_night_store_cost ELSE 0.0 END) / p.orders, 2) AS cm_per_order_inr,
    f.total_store_nights,
    f.zero_order_store_nights
FROM order_pnl p
CROSS JOIN fixed_night f
ORDER BY p.is_night DESC;""",
    },
    {
        "id": "Q7",
        "title": "City with Most Negative Night CM per Order",
        "question": "Which city has the most negative contribution margin per night order?",
        "sql": """WITH all_nights AS (
    SELECT DISTINCT order_date
    FROM delivered_orders
    WHERE since_launch = 1
),
city_store_cost AS (
    SELECT
        s.city,
        COUNT(*) AS store_nights,
        SUM(2300.0) AS night_store_cost
    FROM stores s
    CROSS JOIN all_nights n
    WHERE s.night_enabled = 1
    GROUP BY s.city
),
city_night AS (
    SELECT
        d.city_clean AS city,
        COUNT(*) AS night_orders,
        SUM(0.22 * (d.gmv - d.discount) + d.delivery_fee) AS net_revenue,
        SUM(r.rider_cost_per_order) AS rider_cost,
        SUM(7.0) AS packaging_cost
    FROM delivered_orders d
    JOIN cost_rider_by_hour r ON d.hour_ist = r.hour
    WHERE d.since_launch = 1 AND d.is_night = 1
    GROUP BY d.city_clean
)
SELECT
    n.city,
    n.night_orders,
    s.store_nights,
    ROUND(n.night_orders * 1.0 / s.store_nights, 2) AS orders_per_store_night,
    ROUND(n.net_revenue / n.night_orders, 2) AS net_rev_per_order,
    ROUND(n.rider_cost / n.night_orders, 2) AS rider_cost_per_order,
    ROUND(n.packaging_cost / n.night_orders, 2) AS packaging_per_order,
    ROUND(s.night_store_cost / n.night_orders, 2) AS store_cost_per_order,
    ROUND((n.net_revenue - n.rider_cost - n.packaging_cost - s.night_store_cost) / n.night_orders, 2) AS cm_per_night_order_inr
FROM city_night n
JOIN city_store_cost s ON n.city = s.city
ORDER BY cm_per_night_order_inr ASC;""",
    },
    {
        "id": "Q8",
        "title": "Night Repeat Rate (%)",
        "question": "What is the night repeat rate: of customers with at least one night order since launch, what % placed 2 or more?",
        "sql": """WITH cust_night AS (
    SELECT customer_id, COUNT(*) AS night_orders
    FROM delivered_orders
    WHERE since_launch = 1 AND is_night = 1
    GROUP BY customer_id
)
SELECT
    COUNT(*) AS night_customers,
    SUM(CASE WHEN night_orders >= 2 THEN 1 ELSE 0 END) AS repeat_customers,
    ROUND(100.0 * SUM(CASE WHEN night_orders >= 2 THEN 1 ELSE 0 END) / COUNT(*), 2) AS night_repeat_rate_pct
FROM cust_night;""",
    },
    {
        "id": "Q9",
        "title": "Refund Rate (Refunded GMV % of GMV) - Night vs Day",
        "question": "What is the refund rate (refunded GMV as % of GMV) for night and for day orders since launch?",
        "sql": """WITH ref_by_order AS (
    SELECT base_order_id AS order_id, SUM(gmv) AS refund_gmv
    FROM clean_orders
    WHERE status = 'REFUNDED'
    GROUP BY base_order_id
)
SELECT
    d.period,
    COUNT(*) AS delivered_orders,
    SUM(CASE WHEN COALESCE(r.refund_gmv, 0) < 0 THEN 1 ELSE 0 END) AS refunded_orders,
    ROUND(100.0 * SUM(CASE WHEN COALESCE(r.refund_gmv, 0) < 0 THEN 1 ELSE 0 END) / COUNT(*), 2) AS order_refund_rate_pct,
    ROUND(SUM(d.gmv), 2) AS gross_gmv_inr,
    ROUND(-SUM(COALESCE(r.refund_gmv, 0)), 2) AS refunded_gmv_inr,
    ROUND(100.0 * (-SUM(COALESCE(r.refund_gmv, 0))) / SUM(d.gmv), 2) AS gmv_refund_rate_pct
FROM delivered_orders d
LEFT JOIN ref_by_order r ON d.order_id = r.order_id
WHERE d.since_launch = 1
GROUP BY d.period
ORDER BY d.is_night DESC;""",
    },
    {
        "id": "Q10",
        "title": "Duplicate Order Rows Removed",
        "question": "How many duplicate order rows did you remove?",
        "sql": """SELECT
    COUNT(*) AS raw_rows,
    COUNT(DISTINCT order_id) AS unique_order_ids,
    COUNT(*) - COUNT(DISTINCT order_id) AS duplicate_rows_removed
FROM raw_orders;""",
    },
    {
        "id": "Q11",
        "title": "Raw Rows Stamped in UTC",
        "question": "How many raw rows have timestamps stamped in UTC?",
        "sql": """SELECT
    COUNT(*) AS raw_utc_rows,
    COUNT(*) * 100.0 / (SELECT COUNT(*) FROM raw_orders) AS pct_of_raw
FROM raw_orders
WHERE source_system = 'legacy_pos' AND created_at LIKE '%Z';""",
    },
    {
        "id": "Q12",
        "title": "Free-Delivery Experiment: Night Orders per Assigned User & Lift %",
        "question": "Experiment: how many night orders per assigned user did the free-delivery group and the control group place since launch, and what is the % lift?",
        "sql": """WITH night_per_cust AS (
    SELECT customer_id, COUNT(*) AS night_orders
    FROM delivered_orders
    WHERE since_launch = 1 AND is_night = 1
    GROUP BY customer_id
),
grp AS (
    SELECT
        e.experiment_group,
        COUNT(*) AS assigned_users,
        SUM(COALESCE(n.night_orders, 0)) AS total_night_orders,
        AVG(COALESCE(n.night_orders, 0) * 1.0) AS night_orders_per_user
    FROM experiment_assignment e
    LEFT JOIN night_per_cust n ON e.customer_id = n.customer_id
    GROUP BY e.experiment_group
)
SELECT
    g.experiment_group,
    g.assigned_users,
    g.total_night_orders,
    ROUND(g.night_orders_per_user, 4) AS night_orders_per_user,
    ROUND(100.0 * (
        (SELECT night_orders_per_user FROM grp WHERE experiment_group = 'free_delivery')
        / (SELECT night_orders_per_user FROM grp WHERE experiment_group = 'control') - 1.0
    ), 2) AS lift_pct_vs_control
FROM grp g
ORDER BY g.experiment_group DESC;""",
    },
]

# Additional M2 Unit Economics SQL queries saved to sql/business_queries.sql
M2_SQL = """
-- ============================================================================
-- M2: UNIT ECONOMICS BY HOUR BAND (SINCE LAUNCH)
-- ============================================================================
WITH all_nights AS (
    SELECT DISTINCT order_date FROM delivered_orders WHERE since_launch = 1
),
fixed_night AS (
    SELECT COUNT(*) * 2300.0 AS total_night_store_cost
    FROM stores s CROSS JOIN all_nights n
    WHERE s.night_enabled = 1
),
hb AS (
    SELECT
        d.hour_band,
        MAX(d.is_night) AS is_night,
        COUNT(*) AS orders,
        SUM(d.gmv) AS gmv,
        SUM(d.discount) AS discounts,
        SUM(0.22 * (d.gmv - d.discount) + d.delivery_fee) AS net_revenue,
        SUM(r.rider_cost_per_order) AS rider_cost,
        SUM(7.0) AS packaging_cost
    FROM delivered_orders d
    JOIN cost_rider_by_hour r ON d.hour_ist = r.hour
    WHERE d.since_launch = 1
    GROUP BY d.hour_band
)
SELECT
    hb.hour_band,
    hb.orders,
    ROUND(hb.gmv / hb.orders, 2) AS gmv_per_order,
    ROUND(hb.discounts / hb.orders, 2) AS discount_per_order,
    ROUND(hb.net_revenue / hb.orders, 2) AS net_rev_per_order,
    ROUND(hb.rider_cost / hb.orders, 2) AS rider_cost_per_order,
    ROUND(hb.packaging_cost / hb.orders, 2) AS packaging_per_order,
    ROUND(CASE WHEN hb.is_night = 1 THEN f.total_night_store_cost / hb.orders ELSE 0.0 END, 2) AS night_store_cost_per_order,
    ROUND((hb.net_revenue - hb.rider_cost - hb.packaging_cost
        - CASE WHEN hb.is_night = 1 THEN f.total_night_store_cost ELSE 0.0 END) / hb.orders, 2) AS cm_per_order_inr
FROM hb
CROSS JOIN fixed_night f
ORDER BY hb.hour_band;

-- ============================================================================
-- M2: STORE-NIGHT ZERO-ORDER CHECK & COST ALLOCATION (16 STORES x 56 NIGHTS)
-- ============================================================================
WITH all_nights AS (
    SELECT DISTINCT order_date FROM delivered_orders WHERE since_launch = 1
)
SELECT
    s.city,
    s.store_id,
    COUNT(*) AS total_nights,
    SUM(CASE WHEN COALESCE(o.cnt, 0) = 0 THEN 1 ELSE 0 END) AS zero_order_nights,
    SUM(COALESCE(o.cnt, 0)) AS total_night_orders,
    ROUND(AVG(COALESCE(o.cnt, 0) * 1.0), 2) AS avg_orders_per_night,
    SUM(2300.0) AS total_fixed_store_cost_inr,
    ROUND(SUM(2300.0) / SUM(COALESCE(o.cnt, 0)), 2) AS store_cost_per_order_inr
FROM stores s
CROSS JOIN all_nights n
LEFT JOIN (
    SELECT store_id, order_date, COUNT(*) AS cnt
    FROM delivered_orders
    WHERE since_launch = 1 AND is_night = 1
    GROUP BY store_id, order_date
) o ON s.store_id = o.store_id AND n.order_date = o.order_date
WHERE s.night_enabled = 1
GROUP BY s.city, s.store_id
ORDER BY s.city, s.store_id;
"""


def ensure_indexes(conn: sqlite3.Connection) -> None:
    cur = conn.cursor()
    cur.execute("CREATE INDEX IF NOT EXISTS idx_del_oid ON delivered_orders(order_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_clean_status_base ON clean_orders(status, base_order_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_del_store_date ON delivered_orders(store_id, order_date)")
    conn.commit()


def summarize_ue(df: pd.DataFrame, total_store_cost: float = 0.0) -> dict:
    n = len(df)
    gmv = float(df["gmv"].sum())
    disc = float(df["discount"].sum())
    goods_after_disc = gmv - disc
    goods_margin = float(df["goods_margin"].sum())
    dfee = float(df["delivery_fee"].sum())
    net_rev = float(df["net_revenue"].sum())
    rider = float(df["rider_cost_per_order"].sum())
    pkg = float(df["packaging_cost"].sum())
    ref_gmv = float(-df["refund_gmv"].sum())  # positive magnitude
    ref_margin_hit = 0.22 * ref_gmv
    cm_before_store = net_rev - rider - pkg
    cm = cm_before_store - total_store_cost
    cm_after_ref_margin = cm - ref_margin_hit
    cm_after_full_ref = cm - ref_gmv
    return {
        "orders": int(n),
        "gmv_total": round(gmv, 2),
        "discount_total": round(disc, 2),
        "goods_after_disc_total": round(goods_after_disc, 2),
        "goods_margin_22_total": round(goods_margin, 2),
        "delivery_fee_total": round(dfee, 2),
        "net_rev_total": round(net_rev, 2),
        "rider_cost_total": round(rider, 2),
        "packaging_total": round(pkg, 2),
        "store_cost_total": round(total_store_cost, 2),
        "cm_before_store_total": round(cm_before_store, 2),
        "cm_total": round(cm, 2),
        "refund_gmv_total": round(ref_gmv, 2),
        "cm_after_refund_margin_total": round(cm_after_ref_margin, 2),
        "cm_after_full_refund_total": round(cm_after_full_ref, 2),
        # Per-order breakdown
        "gmv_per_order": round(gmv / n, 2),
        "discount_per_order": round(disc / n, 2),
        "goods_after_disc_per_order": round(goods_after_disc / n, 2),
        "goods_margin_22_per_order": round(goods_margin / n, 2),
        "delivery_fee_per_order": round(dfee / n, 2),
        "net_rev_per_order": round(net_rev / n, 2),
        "rider_cost_per_order": round(rider / n, 2),
        "packaging_per_order": round(pkg / n, 2),
        "store_cost_per_order": round(total_store_cost / n, 2),
        "cm_before_store_per_order": round(cm_before_store / n, 2),
        "cm_per_order": round(cm / n, 2),
        "cm_pct_of_gmv": round(cm / gmv * 100.0, 2),
        "refund_gmv_per_order": round(ref_gmv / n, 2),
        "refund_margin_hit_per_order": round(ref_margin_hit / n, 2),
        "cm_after_refund_margin_per_order": round(cm_after_ref_margin / n, 2),
        "cm_after_full_refund_per_order": round(cm_after_full_ref / n, 2),
        "on_time_pct": round(float(df["on_time"].mean() * 100.0), 2),
        "avg_delivered_min": round(float(df["delivered_minutes"].mean()), 2),
        "avg_promised_min": round(float(df["promised_minutes"].mean()), 2),
        "refund_rate_pct": round(ref_gmv / gmv * 100.0, 2),
        "order_refund_rate_pct": round(float(df["is_refunded"].mean() * 100.0), 2),
    }


def run_unit_economics(deliv: pd.DataFrame, sn: pd.DataFrame) -> dict:
    post = deliv[deliv["since_launch"] == 1].copy()
    night = post[post["is_night"] == 1]
    day = post[post["is_night"] == 0]
    total_night_sc = float(sn["fixed_cost_inr"].sum())  # 896 * 2300 = 2,060,800

    by_period = {
        "Night": summarize_ue(night, total_night_sc),
        "Day": summarize_ue(day, 0.0),
        "All_Since_Launch": summarize_ue(post, total_night_sc),
    }

    band_order = [
        "00-03 (Night)", "04-05 (Early)", "06-11 (Morning)",
        "12-16 (Afternoon)", "17-21 (Evening)", "22-23 (Late)",
    ]
    by_hour_band = []
    for hb in band_order:
        g = post[post["hour_band"] == hb]
        if len(g) == 0:
            continue
        sc = total_night_sc if hb == "00-03 (Night)" else 0.0
        row = summarize_ue(g, sc)
        row["hour_band"] = hb
        by_hour_band.append(row)

    by_hour = []
    for hr in sorted(post["hour_ist"].unique()):
        g = post[post["hour_ist"] == hr]
        sc = total_night_sc * (len(g) / len(night)) if hr < 4 else 0.0
        row = summarize_ue(g, sc)
        row["hour_ist"] = int(hr)
        row["rider_rate"] = float(g["rider_cost_per_order"].iloc[0])
        by_hour.append(row)

    by_city_night = []
    by_city_day = []
    for city in ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]:
        gn = night[night["city_clean"] == city]
        gd = day[day["city_clean"] == city]
        sc_city = float(sn[sn["city"] == city]["fixed_cost_inr"].sum())
        n_sn = int((sn["city"] == city).sum())
        zero_sn = int(((sn["city"] == city) & (sn["night_orders"] == 0)).sum())
        rn = summarize_ue(gn, sc_city)
        rn["city"] = city
        rn["store_nights"] = n_sn
        rn["zero_order_store_nights"] = zero_sn
        rn["orders_per_store_night"] = round(len(gn) / n_sn, 2)
        var_cm = rn["cm_before_store_per_order"]
        rn["breakeven_orders_per_store_night"] = round(2300.0 / var_cm, 1) if var_cm > 0 else None
        rn["breakeven_gap_orders"] = (
            round(rn["breakeven_orders_per_store_night"] - rn["orders_per_store_night"], 1)
            if rn["breakeven_orders_per_store_night"] is not None else None
        )
        by_city_night.append(rn)

        rd = summarize_ue(gd, 0.0)
        rd["city"] = city
        by_city_day.append(rd)

    by_city_night_sorted = sorted(by_city_night, key=lambda x: x["cm_per_order"])

    # By experiment group (night since launch)
    by_exp_night = []
    for grp in ["free_delivery", "control"]:
        g = night[night["experiment_group"] == grp]
        sc_g = float(g["night_store_cost_alloc"].sum())
        r = summarize_ue(g, sc_g)
        r["experiment_group"] = grp
        by_exp_night.append(r)

    # By promo code (night since launch)
    by_promo_night = []
    for pc in ["NIGHT15", "NONE"]:
        g = night[night["promo_code"] == pc]
        r = summarize_ue(g, float(g["night_store_cost_alloc"].sum()))
        r["promo_code"] = pc
        by_promo_night.append(r)

    # By store (16 night-enabled stores)
    by_store_night = []
    for sid, gs in sn.groupby("store_id"):
        g = night[night["store_id"] == sid]
        sc_s = float(gs["fixed_cost_inr"].sum())
        r = summarize_ue(g, sc_s)
        r["store_id"] = sid
        r["city"] = gs["city"].iloc[0]
        r["store_nights"] = int(len(gs))
        r["zero_order_nights"] = int((gs["night_orders"] == 0).sum())
        r["orders_per_store_night"] = round(len(g) / len(gs), 2)
        by_store_night.append(r)
    by_store_night.sort(key=lambda x: x["cm_per_order"])

    # Break-even summary
    ov_var = by_period["Night"]["cm_before_store_per_order"]
    ct_var = next(x["cm_before_store_per_order"] for x in by_exp_night if x["experiment_group"] == "control")
    fd_var = next(x["cm_before_store_per_order"] for x in by_exp_night if x["experiment_group"] == "free_delivery")
    breakeven = {
        "fixed_cost_per_store_night_inr": 2300.0,
        "total_night_enabled_stores": int(sn["store_id"].nunique()),
        "total_nights_since_launch": int(sn["order_date"].nunique()),
        "total_store_nights": int(len(sn)),
        "zero_order_store_nights": int((sn["night_orders"] == 0).sum()),
        "total_fixed_night_store_cost_inr": total_night_sc,
        "overall_orders_per_store_night": round(len(night) / len(sn), 2),
        "overall_var_cm_per_order": ov_var,
        "overall_breakeven_orders_per_store_night": round(2300.0 / ov_var, 1) if ov_var > 0 else None,
        "control_var_cm_per_order": ct_var,
        "control_breakeven_orders_per_store_night": round(2300.0 / ct_var, 1) if ct_var > 0 else None,
        "free_delivery_var_cm_per_order": fd_var,
        "free_delivery_breakeven_orders_per_store_night": round(2300.0 / fd_var, 1) if fd_var > 0 else None,
    }

    res = {
        "by_period": by_period,
        "by_hour_band": by_hour_band,
        "by_hour": by_hour,
        "by_city_night": by_city_night_sorted,
        "by_city_day": by_city_day,
        "by_experiment_night": by_exp_night,
        "by_promo_night": by_promo_night,
        "by_store_night": by_store_night,
        "breakeven": breakeven,
        "pre_launch_day": summarize_ue(deliv[deliv["since_launch"] == 0], 0.0),
    }
    (OUTPUT_DIR / "unit_economics.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    return res


def run_q12_and_crosscheck(
    deliv: pd.DataFrame,
    sn: pd.DataFrame,
    exp: pd.DataFrame,
    cust: pd.DataFrame,
    dq: dict,
    ue: dict,
) -> tuple[list[dict], list[dict], dict]:
    conn = sqlite3.connect(DB_PATH)
    ensure_indexes(conn)

    # Run SQL queries
    results = []
    sql_parts = [
        "-- ============================================================================",
        "-- Zippto Night Owl: M3 (All 12 Business Questions) + M2 (Unit Economics)",
        "-- Dialect: SQLite 3 (executed directly against data_clean/zippto.db)",
        "-- Definitions:",
        "--   Night        = 00:00 to 04:00 IST (hour_ist IN (0,1,2,3))",
        "--   Day          = All other hours (04:00 to 23:59 IST)",
        "--   Since launch = created_at_ist >= '2026-09-28 00:00:00' (Weeks 9-16)",
        "--   Refunds      = Separate negative rows with status='REFUNDED', linked by order_id - '-R'",
        "-- ============================================================================\n",
    ]
    for item in Q12_SQL:
        t0 = time.time()
        df = pd.read_sql_query(item["sql"], conn)
        elapsed = round(time.time() - t0, 3)
        results.append({
            "id": item["id"],
            "title": item["title"],
            "question": item["question"],
            "sql": item["sql"],
            "elapsed_sec": elapsed,
            "rows": df.to_dict(orient="records"),
        })
        sql_parts.append(f"-- {item['id']}: {item['title']}")
        sql_parts.append(f"-- {item['question']}")
        sql_parts.append(item["sql"] + "\n")
    conn.close()

    sql_parts.append(M2_SQL.strip() + "\n")
    SQL_DIR.mkdir(parents=True, exist_ok=True)
    (SQL_DIR / "business_queries.sql").write_text("\n".join(sql_parts), encoding="utf-8")
    (OUTPUT_DIR / "q12_answers.json").write_text(json.dumps(results, indent=2), encoding="utf-8")

    # ---------- Independent Python calculations & exact SQL vs Python cross-check ----------
    post = deliv[deliv["since_launch"] == 1]
    night = post[post["is_night"] == 1]
    day = post[post["is_night"] == 0]
    sql_map = {r["id"]: r["rows"] for r in results}

    # Q12 experiment stats
    u_night = exp.merge(
        night.groupby("customer_id").size().reset_index(name="night_orders"),
        on="customer_id", how="left"
    ).fillna({"night_orders": 0})
    t_arr = u_night[u_night["experiment_group"] == "free_delivery"]["night_orders"].to_numpy()
    c_arr = u_night[u_night["experiment_group"] == "control"]["night_orders"].to_numpy()
    q12_welch = welch_test(t_arr, c_arr)

    # SRM check + city balance
    n_t, n_c = len(t_arr), len(c_arr)
    exp_half = (n_t + n_c) / 2.0
    srm_chi2 = (n_t - exp_half) ** 2 / exp_half + (n_c - exp_half) ** 2 / exp_half
    users_city = exp.merge(cust[["customer_id", "city"]], on="customer_id", how="left")
    city_ct = pd.crosstab(users_city["experiment_group"], users_city["city"])
    city_chi2 = chi2_contingency_2xK(city_ct.to_numpy())
    q12_validation = {
        "free_delivery_users": n_t,
        "control_users": n_c,
        "total_users": n_t + n_c,
        "srm_chi2": round(srm_chi2, 4),
        "srm_p_value": round(chi2_df1_p(srm_chi2), 4),
        "srm_pass_01": bool(chi2_df1_p(srm_chi2) >= 0.01),
        "city_balance_chi2": round(city_chi2["chi2"], 4),
        "city_balance_df": city_chi2["df"],
        "city_balance_p_value": round(city_chi2["p_value"], 4),
        "city_balance_pass_05": bool(city_chi2["p_value"] >= 0.05),
        "welch_test": {
            k: (float(f"{v:.4e}") if k == "p_value" else round(v, 6)) if isinstance(v, float) else v
            for k, v in q12_welch.items()
        },
    }

    checks = []

    def add_check(qid: str, metric: str, sql_val: float, py_val: float, tol: float = 0.01):
        diff = abs(float(sql_val) - float(py_val))
        checks.append({
            "question": qid,
            "metric": metric,
            "sql_value": round(float(sql_val), 4),
            "python_value": round(float(py_val), 4),
            "abs_diff": round(diff, 6),
            "status": "PASS" if diff <= tol else "FAIL",
        })

    # Q1
    add_check("Q1", "delivered_orders", sql_map["Q1"][0]["delivered_orders"], len(deliv), tol=0)
    # Q2
    py_q2 = post.groupby("city_clean")["net_gmv"].sum().sort_values(ascending=False)
    for row in sql_map["Q2"]:
        add_check("Q2", f"net_gmv_{row['city']}", row["net_gmv_inr"], py_q2[row["city"]], tol=0.05)
    # Q3
    py_share = len(night) / len(post) * 100.0
    add_check("Q3", "night_share_pct", sql_map["Q3"][0]["night_share_pct"], py_share, tol=0.001)
    # Q4
    for row in sql_map["Q4"]:
        py_aov = (night if row["period"] == "Night" else day)["gmv"].mean()
        add_check("Q4", f"aov_{row['period']}", row["aov_gmv_inr"], py_aov, tol=0.01)
    # Q5
    for row in sql_map["Q5"]:
        py_ot = (night if row["period"] == "Night" else day)["on_time"].mean() * 100.0
        add_check("Q5", f"on_time_pct_{row['period']}", row["on_time_pct"], py_ot, tol=0.01)
    # Q6
    for row in sql_map["Q6"]:
        py_cm = ue["by_period"][row["period"]]["cm_per_order"]
        add_check("Q6", f"cm_per_order_{row['period']}", row["cm_per_order_inr"], py_cm, tol=0.01)
    # Q7
    py_q7_map = {r["city"]: r["cm_per_order"] for r in ue["by_city_night"]}
    for row in sql_map["Q7"]:
        add_check("Q7", f"night_cm_{row['city']}", row["cm_per_night_order_inr"], py_q7_map[row["city"]], tol=0.01)
    # Q8
    nc_counts = night.groupby("customer_id").size()
    py_rep = (nc_counts >= 2).mean() * 100.0
    add_check("Q8", "night_repeat_rate_pct", sql_map["Q8"][0]["night_repeat_rate_pct"], py_rep, tol=0.01)
    # Q9
    for row in sql_map["Q9"]:
        sub = night if row["period"] == "Night" else day
        py_rr = (-sub["refund_gmv"].sum()) / sub["gmv"].sum() * 100.0
        add_check("Q9", f"gmv_refund_rate_pct_{row['period']}", row["gmv_refund_rate_pct"], py_rr, tol=0.01)
    # Q10
    add_check("Q10", "duplicate_rows_removed", sql_map["Q10"][0]["duplicate_rows_removed"], dq["duplicates"]["total_duplicate_rows_removed"], tol=0)
    # Q11
    add_check("Q11", "raw_utc_rows", sql_map["Q11"][0]["raw_utc_rows"], dq["timestamps"]["raw_utc_rows_legacy_pos"], tol=0)
    # Q12
    sql_q12_t = next(r for r in sql_map["Q12"] if r["experiment_group"] == "free_delivery")
    sql_q12_c = next(r for r in sql_map["Q12"] if r["experiment_group"] == "control")
    add_check("Q12", "free_delivery_orders_per_user", sql_q12_t["night_orders_per_user"], q12_welch["treat_mean"], tol=0.0005)
    add_check("Q12", "control_orders_per_user", sql_q12_c["night_orders_per_user"], q12_welch["ctrl_mean"], tol=0.0005)
    add_check("Q12", "lift_pct", sql_q12_t["lift_pct_vs_control"], q12_welch["lift_pct"], tol=0.05)

    n_fail = sum(1 for c in checks if c["status"] != "PASS")
    assert n_fail == 0, f"SQL vs Python cross-check failed on {n_fail} metrics!"

    xc_payload = {
        "total_checks": len(checks),
        "passed": len(checks) - n_fail,
        "failed": n_fail,
        "q12_validation": q12_validation,
        "checks": checks,
    }
    (OUTPUT_DIR / "sql_python_crosscheck.json").write_text(json.dumps(xc_payload, indent=2), encoding="utf-8")

    # ---------- Build reports/answers.csv ----------
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    q2_list = sql_map["Q2"]
    q2_str = " | ".join(
        f"#{r['city_rank']} {r['city']}: INR {r['net_gmv_inr']:,.2f}" for r in q2_list
    )
    q4_n = next(r for r in sql_map["Q4"] if r["period"] == "Night")
    q4_d = next(r for r in sql_map["Q4"] if r["period"] == "Day")
    q5_n = next(r for r in sql_map["Q5"] if r["period"] == "Night")
    q5_d = next(r for r in sql_map["Q5"] if r["period"] == "Day")
    q6_n = next(r for r in sql_map["Q6"] if r["period"] == "Night")
    q6_d = next(r for r in sql_map["Q6"] if r["period"] == "Day")
    q7_worst = sql_map["Q7"][0]
    q7_second = sql_map["Q7"][1]
    q8_row = sql_map["Q8"][0]
    q9_n = next(r for r in sql_map["Q9"] if r["period"] == "Night")
    q9_d = next(r for r in sql_map["Q9"] if r["period"] == "Day")

    aov_gap = q4_d["aov_gmv_inr"] - q4_n["aov_gmv_inr"]
    aov_gap_pct = (aov_gap / q4_d["aov_gmv_inr"]) * 100.0
    del_gap_min = q5_n["avg_delivered_min"] - q5_d["avg_delivered_min"]
    del_gap_pct = (del_gap_min / q5_d["avg_delivered_min"]) * 100.0
    cm_swing = q6_d["cm_per_order_inr"] - q6_n["cm_per_order_inr"]
    rider_gap = q6_n["rider_cost_per_order"] - q6_d["rider_cost_per_order"]
    hidden_dups = dq["duplicates"]["hidden_by_format_or_city"]
    exact_dups = dq["duplicates"]["exact_raw_duplicates"]
    flip_total = (
        dq["timestamps"]["utc_ist_boundary_flip_delivered"]["night_to_day_misclassified"]
        + dq["timestamps"]["utc_ist_boundary_flip_delivered"]["day_to_night_misclassified"]
    )
    refund_ratio = q9_n["gmv_refund_rate_pct"] / q9_d["gmv_refund_rate_pct"]
    t_exact = q12_welch["t_stat"]
    p_exact_str = f"{q12_welch['p_value']:.2e}"

    csv_rows = [
        {
            "question_id": "Q1",
            "question": Q12_SQL[0]["question"],
            "answer": f"{sql_map['Q1'][0]['delivered_orders']:,}",
            "sql_reference": "sql/business_queries.sql (Q1)",
            "formula_or_method": "COUNT(*) on cleaned DELIVERED orders (deduped on order_id, is_test=False, excluding CANCELLED & REFUNDED rows)",
            "sql_python_match": "PASS",
            "business_interpretation": f"{sql_map['Q1'][0]['delivered_orders']:,} valid delivered orders across 16 weeks (from {dq['raw_total_rows']:,} raw rows), establishing a clean baseline for all KPIs.",
        },
        {
            "question_id": "Q2",
            "question": Q12_SQL[1]["question"],
            "answer": q2_str,
            "sql_reference": "sql/business_queries.sql (Q2)",
            "formula_or_method": "SUM(delivered GMV) + SUM(negative refund GMV linked via base_order_id) by standardized city, since 2026-09-28 00:00 IST",
            "sql_python_match": "PASS",
            "business_interpretation": f"{q2_list[0]['city']} leads net GMV (INR {q2_list[0]['net_gmv_inr']/1e6:.2f}M), followed by {q2_list[1]['city']} (INR {q2_list[1]['net_gmv_inr']/1e6:.2f}M); {q2_list[2]['city']} (INR {q2_list[2]['net_gmv_inr']/1e6:.2f}M) and {q2_list[3]['city']} (INR {q2_list[3]['net_gmv_inr']/1e6:.2f}M) are each about half the size of Bengaluru.",
        },
        {
            "question_id": "Q3",
            "question": Q12_SQL[2]["question"],
            "answer": f"{sql_map['Q3'][0]['night_share_pct']:.2f}% ({sql_map['Q3'][0]['night_orders']:,} / {sql_map['Q3'][0]['total_orders_since_launch']:,})",
            "sql_reference": "sql/business_queries.sql (Q3)",
            "formula_or_method": "(Night Orders / Total Orders Since Launch) * 100; Night = 00:00-04:00 IST",
            "sql_python_match": "PASS",
            "business_interpretation": f"About 1 in 6 post-launch orders ({sql_map['Q3'][0]['night_share_pct']:.2f}%) falls in the 00:00-04:00 IST night window — substantial top-line demand.",
        },
        {
            "question_id": "Q4",
            "question": Q12_SQL[3]["question"],
            "answer": f"Night: INR {q4_n['aov_gmv_inr']:.2f} | Day: INR {q4_d['aov_gmv_inr']:.2f}",
            "sql_reference": "sql/business_queries.sql (Q4)",
            "formula_or_method": "AVG(gmv) on cleaned delivered orders since launch, grouped by Night vs Day",
            "sql_python_match": "PASS",
            "business_interpretation": f"Night baskets are INR {aov_gap:.2f} (-{aov_gap_pct:.1f}%) smaller than day baskets, shrinking gross margin INR per order right when fulfillment costs peak.",
        },
        {
            "question_id": "Q5",
            "question": Q12_SQL[4]["question"],
            "answer": f"Night: {q5_n['on_time_pct']:.2f}% (avg {q5_n['avg_delivered_min']:.2f}/{q5_n['avg_promised_min']:.0f} min) | Day: {q5_d['on_time_pct']:.2f}% (avg {q5_d['avg_delivered_min']:.2f}/{q5_d['avg_promised_min']:.0f} min)",
            "sql_reference": "sql/business_queries.sql (Q5)",
            "formula_or_method": "AVG(delivered_minutes <= promised_minutes) * 100",
            "sql_python_match": "PASS",
            "business_interpretation": f"Night looks higher on headline SLA only because the promised SLA was widened to {q5_n['avg_promised_min']:.0f} min vs {q5_d['avg_promised_min']:.0f} min in day; actual night delivery is {del_gap_min:.2f} min slower (+{del_gap_pct:.1f}%).",
        },
        {
            "question_id": "Q6",
            "question": Q12_SQL[5]["question"],
            "answer": f"Night: INR {q6_n['cm_per_order_inr']:.2f} | Day: INR {q6_d['cm_per_order_inr']:.2f} ({q6_n['total_store_nights']} store-nights, {q6_n['zero_order_store_nights']} zero-order nights)",
            "sql_reference": "sql/business_queries.sql (Q6)",
            "formula_or_method": "(0.22*(GMV-Discount) + DeliveryFee - RiderCost - Packaging(7) - NightStoreCost(2300/store-night)) / Orders",
            "sql_python_match": "PASS",
            "business_interpretation": f"Night is unprofitable (INR {q6_n['cm_per_order_inr']:.2f}/order) vs profitable Day (INR +{q6_d['cm_per_order_inr']:.2f}/order) — a INR {cm_swing:.2f}/order swing driven by smaller baskets, higher rider cost (+INR {rider_gap:.2f}), lower net delivery fee, and INR {q6_n['night_store_cost_per_order']:.2f} fixed store-night cost.",
        },
        {
            "question_id": "Q7",
            "question": Q12_SQL[6]["question"],
            "answer": f"{q7_worst['city']} (INR {q7_worst['cm_per_night_order_inr']:.2f}/order; {q7_worst['orders_per_store_night']:.2f} orders/store-night)",
            "sql_reference": "sql/business_queries.sql (Q7)",
            "formula_or_method": "Same Q6 CM formula aggregated per city across 4 night-enabled stores * 56 nights = 224 store-nights each",
            "sql_python_match": "PASS",
            "business_interpretation": f"{q7_worst['city']} loses INR {q7_worst['cm_per_night_order_inr']:.2f} per night order (closely followed by {q7_second['city']} at INR {q7_second['cm_per_night_order_inr']:.2f}) because {q7_worst['orders_per_store_night']:.2f} orders/store-night fails to amortize INR 2,300/night fixed store cost (INR {q7_worst['store_cost_per_order']:.2f}/order).",
        },
        {
            "question_id": "Q8",
            "question": Q12_SQL[7]["question"],
            "answer": f"{q8_row['night_repeat_rate_pct']:.2f}% ({q8_row['repeat_customers']:,} / {q8_row['night_customers']:,})",
            "sql_reference": "sql/business_queries.sql (Q8)",
            "formula_or_method": "(Customers with >=2 night orders / Customers with >=1 night order) * 100 since launch",
            "sql_python_match": "PASS",
            "business_interpretation": f"Very strong repeat habit: {q8_row['night_repeat_rate_pct']:.2f}% of night customers ordered 2+ times within 8 weeks, showing real retention — but repeat orders multiply losses until unit economics turn positive.",
        },
        {
            "question_id": "Q9",
            "question": Q12_SQL[8]["question"],
            "answer": f"Night: {q9_n['gmv_refund_rate_pct']:.2f}% (INR {q9_n['refunded_gmv_inr']:,.2f}) | Day: {q9_d['gmv_refund_rate_pct']:.2f}% (INR {q9_d['refunded_gmv_inr']:,.2f})",
            "sql_reference": "sql/business_queries.sql (Q9)",
            "formula_or_method": "(-SUM(refund_gmv) / SUM(delivered_gmv)) * 100, refunds linked by base order_id",
            "sql_python_match": "PASS",
            "business_interpretation": f"Night GMV refund rate ({q9_n['gmv_refund_rate_pct']:.2f}%) is {refund_ratio:.2f}x Day ({q9_d['gmv_refund_rate_pct']:.2f}%), adding margin drag beyond the base cost_sheet formula.",
        },
        {
            "question_id": "Q10",
            "question": Q12_SQL[9]["question"],
            "answer": f"{sql_map['Q10'][0]['duplicate_rows_removed']:,}",
            "sql_reference": "sql/business_queries.sql (Q10)",
            "formula_or_method": "COUNT(*) - COUNT(DISTINCT order_id) on raw_orders; confirmed 100% match on all business columns post city/UTC normalization",
            "sql_python_match": "PASS",
            "business_interpretation": f"Only {exact_dups:,} rows looked like exact raw duplicates; normalizing city spellings and UTC->IST exposed {hidden_dups:,} hidden duplicates (total {sql_map['Q10'][0]['duplicate_rows_removed']:,} removed).",
        },
        {
            "question_id": "Q11",
            "question": Q12_SQL[10]["question"],
            "answer": f"{sql_map['Q11'][0]['raw_utc_rows']:,} ({sql_map['Q11'][0]['pct_of_raw']:.2f}% of raw rows)",
            "sql_reference": "sql/business_queries.sql (Q11)",
            "formula_or_method": "COUNT(*) WHERE source_system = 'legacy_pos' AND created_at LIKE '%Z'",
            "sql_python_match": "PASS",
            "business_interpretation": f"{sql_map['Q11'][0]['pct_of_raw']:.2f}% of raw rows are UTC-stamped; skipping +05:30 conversion misclassifies {flip_total:,} delivered orders across the midnight night/day boundary.",
        },
        {
            "question_id": "Q12",
            "question": Q12_SQL[11]["question"],
            "answer": f"Free Delivery: {sql_q12_t['night_orders_per_user']:.4f} | Control: {sql_q12_c['night_orders_per_user']:.4f} | Lift: +{sql_q12_t['lift_pct_vs_control']:.2f}% (t={t_exact:.2f}, p={p_exact_str})",
            "sql_reference": "sql/business_queries.sql (Q12)",
            "formula_or_method": "ITT: total night orders / all assigned users per arm; Lift% = (Treat - Ctrl) / Ctrl * 100; Welch t-test",
            "sql_python_match": "PASS",
            "business_interpretation": f"Free delivery lifts night orders/user by +{sql_q12_t['lift_pct_vs_control']:.2f}% (SRM p={q12_validation['srm_p_value']:.4f}, city balance p={q12_validation['city_balance_p_value']:.4f}), yet forfeits INR 25/order delivery fee on already-negative night orders.",
        },
    ]
    pd.DataFrame(csv_rows).to_csv(REPORTS_DIR / "answers.csv", index=False)

    return results, checks, q12_validation


def main() -> None:
    print("Loading cleaned parquet datasets...")
    deliv = pd.read_parquet(CLEAN_DIR / "delivered_orders.parquet")
    sn = pd.read_parquet(CLEAN_DIR / "store_nights.parquet")
    exp = pd.read_parquet(CLEAN_DIR / "experiment_assignment.parquet")
    cust = pd.read_parquet(CLEAN_DIR / "customers.parquet")
    dq = json.loads((OUTPUT_DIR / "data_quality.json").read_text(encoding="utf-8"))

    print("Running M2: Unit Economics...")
    ue = run_unit_economics(deliv, sn)

    print("Running M3: 12 SQL Questions + Python Cross-Check + reports/answers.csv...")
    q12, checks, q12_val = run_q12_and_crosscheck(deliv, sn, exp, cust, dq, ue)

    print(f"\nALL {len(checks)} SQL-vs-Python cross-checks PASSED!\n")
    print("========== M3: ALL 12 ANSWERS ==========")
    for item in q12:
        print(f"\n[{item['id']}] {item['title']} ({item['elapsed_sec']}s)")
        for r in item["rows"]:
            print("  ", r)

    print("\n========== M2: NIGHT vs DAY UNIT ECONOMICS ==========")
    for k in ["Night", "Day", "All_Since_Launch"]:
        d = ue["by_period"][k]
        print(
            f"{k:18s} | Orders={d['orders']:7,d} | GMV={d['gmv_per_order']:7.2f} | Disc={d['discount_per_order']:5.2f} "
            f"| GM22%={d['goods_margin_22_per_order']:6.2f} | DFee={d['delivery_fee_per_order']:5.2f} "
            f"| NetRev={d['net_rev_per_order']:6.2f} | Rider={d['rider_cost_per_order']:5.2f} "
            f"| Pkg={d['packaging_per_order']:4.2f} | Store={d['store_cost_per_order']:6.2f} "
            f"| CM={d['cm_per_order']:7.2f} | CM_AfterRefM={d['cm_after_refund_margin_per_order']:7.2f}"
        )

    print("\n========== M2: CITY-WISE NIGHT UNIT ECONOMICS ==========")
    for r in ue["by_city_night"]:
        print(
            f"{r['city']:10s} | Orders={r['orders']:5,d} | Ord/SN={r['orders_per_store_night']:5.2f} "
            f"| NetRev={r['net_rev_per_order']:6.2f} | Rider={r['rider_cost_per_order']:5.2f} "
            f"| Pkg={r['packaging_per_order']:4.2f} | Store={r['store_cost_per_order']:6.2f} "
            f"| CM={r['cm_per_order']:7.2f} | BE_Ord/SN={r['breakeven_orders_per_store_night']}"
        )

    print("\n========== M2: BY HOUR BAND ==========")
    for r in ue["by_hour_band"]:
        print(
            f"{r['hour_band']:18s} | Orders={r['orders']:6,d} | GMV={r['gmv_per_order']:6.2f} "
            f"| NetRev={r['net_rev_per_order']:6.2f} | Rider={r['rider_cost_per_order']:5.2f} "
            f"| Store={r['store_cost_per_order']:6.2f} | CM={r['cm_per_order']:7.2f}"
        )

    print("\n========== M2: BY EXPERIMENT GROUP (NIGHT) ==========")
    for r in ue["by_experiment_night"]:
        print(
            f"{r['experiment_group']:14s} | Orders={r['orders']:6,d} | GMV={r['gmv_per_order']:6.2f} "
            f"| DFee={r['delivery_fee_per_order']:5.2f} | NetRev={r['net_rev_per_order']:6.2f} "
            f"| VarCM={r['cm_before_store_per_order']:6.2f} | Store={r['store_cost_per_order']:6.2f} "
            f"| CM={r['cm_per_order']:7.2f}"
        )

    print("\n========== M2: BY PROMO CODE (NIGHT) ==========")
    for r in ue["by_promo_night"]:
        print(
            f"{r['promo_code']:8s} | Orders={r['orders']:6,d} | GMV={r['gmv_per_order']:6.2f} "
            f"| Disc={r['discount_per_order']:5.2f} | NetRev={r['net_rev_per_order']:6.2f} "
            f"| VarCM={r['cm_before_store_per_order']:6.2f} | CM={r['cm_per_order']:7.2f}"
        )

    print("\n========== M2: BREAK-EVEN ==========")
    print(json.dumps(ue["breakeven"], indent=2))

    print("\n========== Q12 VALIDATION ==========")
    print(json.dumps(q12_val, indent=2))


if __name__ == "__main__":
    main()
