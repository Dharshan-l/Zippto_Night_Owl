"""M4: Comprehensive Free-Delivery Experiment Readout.

Covers:
1. Randomization integrity: SRM, city balance, pre-launch A/A balance (W1-W8).
2. Post-launch effects (W9-W16): conversion, frequency (ITT + buyer conditional),
   AOV, GMV/user, variable & full CM/order & CM/user, refund-adjusted CM,
   day-order spillover/cannibalization, total (Night+Day) CM/user, guardrails.
3. Statistical rigor: Welch's t-test, two-proportion z-test, analytical 95% CIs,
   non-parametric bootstrap 95% CIs (2,000 resamples).
4. Novelty effect: week-by-week lift (W9-W16), OLS trend test, early vs late
   comparison, new vs returning night buyers per week.
5. Heterogeneous effects by city + rollout economics (roll out vs revert to ₹25).
6. Saves SQL queries to sql/experiment_queries.sql and report outputs to JSON/CSV.
"""
from __future__ import annotations

import json
import math
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
CLEAN_DIR = ROOT / "data_clean"
OUTPUT_DIR = ROOT / "outputs"
SQL_DIR = ROOT / "sql"
REPORTS_DIR = ROOT / "reports"
DB_PATH = CLEAN_DIR / "zippto.db"


# ---------- Statistical Helpers (exact normal approx for large n) ----------
def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def two_sided_z_p(z: float) -> float:
    return max(0.0, min(1.0, 2.0 * (1.0 - norm_cdf(abs(z)))))


def chi2_df1_p(chi2_stat: float) -> float:
    return two_sided_z_p(math.sqrt(max(0.0, chi2_stat)))


def fmt_p(p: float) -> str:
    if p < 1e-4:
        return f"{p:.2e}"
    return f"{p:.4f}"


def two_prop_z_test(k1: int, n1: int, k2: int, n2: int) -> dict:
    p1, p2 = k1 / n1, k2 / n2
    diff = p1 - p2
    se_u = math.sqrt(p1 * (1 - p1) / n1 + p2 * (1 - p2) / n2)
    p_pool = (k1 + k2) / (n1 + n2)
    se_p = math.sqrt(p_pool * (1 - p_pool) * (1 / n1 + 1 / n2))
    z = diff / se_p if se_p > 0 else 0.0
    p_val = two_sided_z_p(z)
    return {
        "treat_mean": round(p1, 6),
        "ctrl_mean": round(p2, 6),
        "diff": round(diff, 6),
        "lift_pct": round((diff / p2 * 100.0) if p2 != 0 else np.nan, 2),
        "se": round(se_u, 6),
        "stat_name": "z",
        "stat": round(z, 4),
        "p_value": p_val,
        "p_str": fmt_p(p_val),
        "ci_95_lo": round(diff - 1.959964 * se_u, 6),
        "ci_95_hi": round(diff + 1.959964 * se_u, 6),
        "significant_05": bool(p_val < 0.05),
    }


def welch_test(x1: np.ndarray, x2: np.ndarray) -> dict:
    n1, n2 = len(x1), len(x2)
    m1, m2 = float(np.mean(x1)), float(np.mean(x2))
    v1, v2 = float(np.var(x1, ddof=1)), float(np.var(x2, ddof=1))
    diff = m1 - m2
    se = math.sqrt(v1 / n1 + v2 / n2)
    t_stat = diff / se if se > 0 else 0.0
    denom = (v1 / n1) ** 2 / (n1 - 1) + (v2 / n2) ** 2 / (n2 - 1)
    df = (v1 / n1 + v2 / n2) ** 2 / denom if denom > 0 else float(n1 + n2 - 2)
    p_val = two_sided_z_p(t_stat)
    return {
        "treat_mean": round(m1, 6),
        "ctrl_mean": round(m2, 6),
        "diff": round(diff, 6),
        "lift_pct": round((diff / m2 * 100.0) if m2 != 0 else np.nan, 2),
        "se": round(se, 6),
        "stat_name": "t",
        "stat": round(t_stat, 4),
        "df": round(df, 1),
        "p_value": p_val,
        "p_str": fmt_p(p_val),
        "ci_95_lo": round(diff - 1.959964 * se, 6),
        "ci_95_hi": round(diff + 1.959964 * se, 6),
        "significant_05": bool(p_val < 0.05),
    }


def bootstrap_diff_ci(x1: np.ndarray, x2: np.ndarray, n_boot: int = 2000, seed: int = 42) -> list[float]:
    rng = np.random.default_rng(seed)
    n1, n2 = len(x1), len(x2)
    diffs = np.empty(n_boot, dtype=np.float64)
    for i in range(n_boot):
        diffs[i] = x1[rng.integers(0, n1, size=n1)].mean() - x2[rng.integers(0, n2, size=n2)].mean()
    return [round(float(np.percentile(diffs, 2.5)), 5), round(float(np.percentile(diffs, 97.5)), 5)]


def chi2_2xK(table: np.ndarray) -> dict:
    obs = table.astype(float)
    exp = (obs.sum(axis=1, keepdims=True) @ obs.sum(axis=0, keepdims=True)) / obs.sum()
    stat = float(((obs - exp) ** 2 / exp).sum())
    df = (obs.shape[0] - 1) * (obs.shape[1] - 1)
    if df == 1:
        p_val = chi2_df1_p(stat)
    else:
        z = ((stat / df) ** (1.0 / 3.0) - (1.0 - 2.0 / (9.0 * df))) / math.sqrt(2.0 / (9.0 * df))
        p_val = max(0.0, min(1.0, 1.0 - norm_cdf(z)))
    return {"chi2": round(stat, 4), "df": int(df), "p_value": round(p_val, 4), "passed_05": bool(p_val >= 0.05)}


EXPERIMENT_SQL = """-- ============================================================================
-- Zippto Night Owl: M4 Experiment Readout Verification Queries (SQLite 3)
-- ============================================================================

-- 1. Sample Ratio Mismatch (SRM) check on experiment_assignment
SELECT
    experiment_group,
    COUNT(*) AS assigned_users,
    ROUND(100.0 * COUNT(*) / (SELECT COUNT(*) FROM experiment_assignment), 3) AS pct_share
FROM experiment_assignment
GROUP BY experiment_group;

-- 2. City balance across experiment arms
SELECT
    c.city,
    SUM(CASE WHEN e.experiment_group = 'free_delivery' THEN 1 ELSE 0 END) AS free_delivery_users,
    SUM(CASE WHEN e.experiment_group = 'control' THEN 1 ELSE 0 END) AS control_users
FROM experiment_assignment e
JOIN customers c ON e.customer_id = c.customer_id
GROUP BY c.city
ORDER BY c.city;

-- 3. Pre-launch A/A check (Weeks 1-8)
WITH pre_u AS (
    SELECT customer_id, COUNT(*) AS orders, SUM(gmv) AS gmv, SUM(contribution_margin) AS cm
    FROM delivered_orders
    WHERE since_launch = 0
    GROUP BY customer_id
)
SELECT
    e.experiment_group,
    COUNT(*) AS assigned_users,
    ROUND(AVG(CASE WHEN COALESCE(p.orders, 0) > 0 THEN 100.0 ELSE 0.0 END), 2) AS pre_conv_pct,
    ROUND(AVG(COALESCE(p.orders, 0) * 1.0), 4) AS pre_orders_per_user,
    ROUND(AVG(COALESCE(p.gmv, 0.0)), 2) AS pre_gmv_per_user,
    ROUND(AVG(COALESCE(p.cm, 0.0)), 2) AS pre_cm_per_user
FROM experiment_assignment e
LEFT JOIN pre_u p ON e.customer_id = p.customer_id
GROUP BY e.experiment_group;

-- 4. Post-launch ITT summary (Weeks 9-16)
WITH night_u AS (
    SELECT
        customer_id,
        COUNT(*) AS orders,
        SUM(gmv) AS gmv,
        SUM(cm_before_store) AS var_cm,
        SUM(contribution_margin) AS full_cm
    FROM delivered_orders
    WHERE since_launch = 1 AND is_night = 1
    GROUP BY customer_id
)
SELECT
    e.experiment_group,
    COUNT(*) AS assigned_users,
    SUM(CASE WHEN COALESCE(n.orders, 0) > 0 THEN 1 ELSE 0 END) AS night_buyers,
    ROUND(100.0 * AVG(CASE WHEN COALESCE(n.orders, 0) > 0 THEN 1.0 ELSE 0.0 END), 3) AS conv_pct,
    SUM(COALESCE(n.orders, 0)) AS night_orders,
    ROUND(AVG(COALESCE(n.orders, 0) * 1.0), 4) AS orders_per_user,
    ROUND(AVG(COALESCE(n.gmv, 0.0)), 2) AS gmv_per_user,
    ROUND(AVG(COALESCE(n.var_cm, 0.0)), 2) AS var_cm_per_user,
    ROUND(AVG(COALESCE(n.full_cm, 0.0)), 2) AS full_cm_per_user
FROM experiment_assignment e
LEFT JOIN night_u n ON e.customer_id = n.customer_id
GROUP BY e.experiment_group
ORDER BY e.experiment_group DESC;

-- 5. Weekly novelty trend (Weeks 9-16)
SELECT
    d.week_num,
    d.experiment_group,
    COUNT(*) AS night_orders,
    COUNT(DISTINCT d.customer_id) AS active_night_buyers,
    ROUND(AVG(d.gmv), 2) AS aov_inr,
    ROUND(AVG(d.cm_before_store), 2) AS var_cm_per_order
FROM delivered_orders d
WHERE d.since_launch = 1 AND d.is_night = 1
GROUP BY d.week_num, d.experiment_group
ORDER BY d.week_num, d.experiment_group DESC;
"""


def main() -> None:
    print("Loading cleaned datasets for M4...")
    deliv = pd.read_parquet(CLEAN_DIR / "delivered_orders.parquet")
    exp = pd.read_parquet(CLEAN_DIR / "experiment_assignment.parquet")
    cust = pd.read_parquet(CLEAN_DIR / "customers.parquet")

    # Save & run SQL verification queries
    SQL_DIR.mkdir(parents=True, exist_ok=True)
    (SQL_DIR / "experiment_queries.sql").write_text(EXPERIMENT_SQL, encoding="utf-8")

    conn = sqlite3.connect(DB_PATH)
    sql_itt = pd.read_sql_query("""
        WITH night_u AS (
            SELECT customer_id, COUNT(*) AS orders, SUM(gmv) AS gmv,
                   SUM(cm_before_store) AS var_cm, SUM(contribution_margin) AS full_cm
            FROM delivered_orders WHERE since_launch = 1 AND is_night = 1 GROUP BY customer_id
        )
        SELECT e.experiment_group, COUNT(*) AS assigned_users,
               SUM(COALESCE(n.orders, 0)) AS night_orders,
               ROUND(AVG(COALESCE(n.orders, 0) * 1.0), 4) AS orders_per_user,
               ROUND(AVG(COALESCE(n.gmv, 0.0)), 2) AS gmv_per_user,
               ROUND(AVG(COALESCE(n.var_cm, 0.0)), 2) AS var_cm_per_user,
               ROUND(AVG(COALESCE(n.full_cm, 0.0)), 2) AS full_cm_per_user
        FROM experiment_assignment e
        LEFT JOIN night_u n ON e.customer_id = n.customer_id
        GROUP BY e.experiment_group ORDER BY e.experiment_group DESC;
    """, conn)
    conn.close()

    # Build user-level panel (all 42,000 assigned users)
    users = exp.merge(cust[["customer_id", "city", "signup_date"]], on="customer_id", how="left")
    users["tenure_days"] = (pd.Timestamp("2026-09-28") - pd.to_datetime(users["signup_date"])).dt.days

    pre = deliv[deliv["since_launch"] == 0]
    post_n = deliv[(deliv["since_launch"] == 1) & (deliv["is_night"] == 1)]
    post_d = deliv[(deliv["since_launch"] == 1) & (deliv["is_night"] == 0)]
    post_a = deliv[deliv["since_launch"] == 1]

    def agg_u(df_sub: pd.DataFrame, pfx: str) -> pd.DataFrame:
        return (
            df_sub.groupby("customer_id")
            .agg(
                **{
                    f"{pfx}_orders": ("order_id", "count"),
                    f"{pfx}_gmv": ("gmv", "sum"),
                    f"{pfx}_var_cm": ("cm_before_store", "sum"),
                    f"{pfx}_cm": ("contribution_margin", "sum"),
                    f"{pfx}_cm_ref": ("cm_after_refund_margin", "sum"),
                }
            )
            .reset_index()
        )

    u = users.copy()
    for df_sub, pfx in [(pre, "pre"), (post_n, "pn"), (post_d, "pd"), (post_a, "pa")]:
        u = u.merge(agg_u(df_sub, pfx), on="customer_id", how="left")
    fcols = [c for c in u.columns if any(c.startswith(p) for p in ("pre_", "pn_", "pd_", "pa_"))]
    u[fcols] = u[fcols].fillna(0.0)
    u["pre_conv"] = (u["pre_orders"] > 0).astype(int)
    u["pn_conv"] = (u["pn_orders"] > 0).astype(int)
    u["pd_conv"] = (u["pd_orders"] > 0).astype(int)
    u["pn_repeat"] = (u["pn_orders"] >= 2).astype(int)

    t = u[u["experiment_group"] == "free_delivery"]
    c = u[u["experiment_group"] == "control"]
    n_t, n_c = len(t), len(c)

    # ---------- 1. Randomization & Balance Checks ----------
    expected = len(u) / 2.0
    srm_chi2 = (n_t - expected) ** 2 / expected + (n_c - expected) ** 2 / expected
    srm = {
        "free_delivery_users": n_t,
        "control_users": n_c,
        "total_users": len(u),
        "treat_share_pct": round(n_t / len(u) * 100.0, 3),
        "expected_each": expected,
        "chi2": round(srm_chi2, 4),
        "p_value": round(chi2_df1_p(srm_chi2), 4),
        "passed_01": bool(chi2_df1_p(srm_chi2) >= 0.01),
    }

    city_ct = pd.crosstab(u["experiment_group"], u["city"])
    city_bal = {"counts": city_ct.to_dict(), **chi2_2xK(city_ct.to_numpy())}

    pre_t_ord = pre[pre["experiment_group"] == "free_delivery"]
    pre_c_ord = pre[pre["experiment_group"] == "control"]
    aa_checks = {
        "signup_tenure_days": welch_test(t["tenure_days"].to_numpy(), c["tenure_days"].to_numpy()),
        "pre_day_conversion_rate": two_prop_z_test(int(t["pre_conv"].sum()), n_t, int(c["pre_conv"].sum()), n_c),
        "pre_orders_per_user": welch_test(t["pre_orders"].to_numpy(), c["pre_orders"].to_numpy()),
        "pre_gmv_per_user": welch_test(t["pre_gmv"].to_numpy(), c["pre_gmv"].to_numpy()),
        "pre_cm_per_user": welch_test(t["pre_cm"].to_numpy(), c["pre_cm"].to_numpy()),
        "pre_aov_per_order": welch_test(pre_t_ord["gmv"].to_numpy(), pre_c_ord["gmv"].to_numpy()),
        "pre_on_time_rate": two_prop_z_test(int(pre_t_ord["on_time"].sum()), len(pre_t_ord), int(pre_c_ord["on_time"].sum()), len(pre_c_ord)),
        "pre_order_refund_rate": two_prop_z_test(int(pre_t_ord["is_refunded"].sum()), len(pre_t_ord), int(pre_c_ord["is_refunded"].sum()), len(pre_c_ord)),
    }

    # Verify duplicate/multi-assignment check & assignment date
    assignment_integrity = {
        "duplicate_customer_ids": int(exp["customer_id"].duplicated().sum()),
        "distinct_assigned_dates": exp["assigned_at"].unique().tolist(),
        "customers_missing_assignment": int((~cust["customer_id"].isin(exp["customer_id"])).sum()),
        "pre_launch_free_delivery_leakage_orders": int((pre["delivery_fee"] == 0).sum()),
        "post_night_ctrl_paid_25_pct": round(float((post_n[post_n["experiment_group"] == "control"]["delivery_fee"] == 25).mean() * 100), 2),
        "post_night_treat_paid_0_pct": round(float((post_n[post_n["experiment_group"] == "free_delivery"]["delivery_fee"] == 0).mean() * 100), 2),
        "post_day_treat_paid_15_pct": round(float((post_d[post_d["experiment_group"] == "free_delivery"]["delivery_fee"] == 15).mean() * 100), 2),
    }

    # ---------- 2. Post-Launch Treatment Effects ----------
    pn_t_ord = post_n[post_n["experiment_group"] == "free_delivery"]
    pn_c_ord = post_n[post_n["experiment_group"] == "control"]
    t_buy = t[t["pn_orders"] > 0]
    c_buy = c[c["pn_orders"] > 0]

    effects = {
        # Primary funnel & volume (ITT)
        "night_conversion_rate": two_prop_z_test(int(t["pn_conv"].sum()), n_t, int(c["pn_conv"].sum()), n_c),
        "night_orders_per_assigned_user": welch_test(t["pn_orders"].to_numpy(), c["pn_orders"].to_numpy()),
        "night_gmv_per_assigned_user": welch_test(t["pn_gmv"].to_numpy(), c["pn_gmv"].to_numpy()),
        # Conditional buyer-level (NOT pure ITT — noted clearly!)
        "night_orders_per_night_buyer_cond": welch_test(t_buy["pn_orders"].to_numpy(), c_buy["pn_orders"].to_numpy()),
        "night_repeat_rate_among_buyers_cond": two_prop_z_test(int(t_buy["pn_repeat"].sum()), len(t_buy), int(c_buy["pn_repeat"].sum()), len(c_buy)),
        # Order-level economics
        "night_aov_per_order": welch_test(pn_t_ord["gmv"].to_numpy(), pn_c_ord["gmv"].to_numpy()),
        "night_discount_per_order": welch_test(pn_t_ord["discount"].to_numpy(), pn_c_ord["discount"].to_numpy()),
        "night_net_revenue_per_order": welch_test(pn_t_ord["net_revenue"].to_numpy(), pn_c_ord["net_revenue"].to_numpy()),
        "night_var_cm_per_order": welch_test(pn_t_ord["cm_before_store"].to_numpy(), pn_c_ord["cm_before_store"].to_numpy()),
        "night_full_cm_per_order": welch_test(pn_t_ord["contribution_margin"].to_numpy(), pn_c_ord["contribution_margin"].to_numpy()),
        "night_cm_after_ref_margin_per_order": welch_test(pn_t_ord["cm_after_refund_margin"].to_numpy(), pn_c_ord["cm_after_refund_margin"].to_numpy()),
        # User-level margin (ITT — key CFO metric!)
        "night_var_cm_per_assigned_user": welch_test(t["pn_var_cm"].to_numpy(), c["pn_var_cm"].to_numpy()),
        "night_full_cm_per_assigned_user": welch_test(t["pn_cm"].to_numpy(), c["pn_cm"].to_numpy()),
        "night_cm_after_ref_margin_per_user": welch_test(t["pn_cm_ref"].to_numpy(), c["pn_cm_ref"].to_numpy()),
        # Spillover / Day cannibalization & Total
        "day_conversion_rate": two_prop_z_test(int(t["pd_conv"].sum()), n_t, int(c["pd_conv"].sum()), n_c),
        "day_orders_per_assigned_user": welch_test(t["pd_orders"].to_numpy(), c["pd_orders"].to_numpy()),
        "day_gmv_per_assigned_user": welch_test(t["pd_gmv"].to_numpy(), c["pd_gmv"].to_numpy()),
        "day_cm_per_assigned_user": welch_test(t["pd_cm"].to_numpy(), c["pd_cm"].to_numpy()),
        "total_orders_per_assigned_user": welch_test(t["pa_orders"].to_numpy(), c["pa_orders"].to_numpy()),
        "total_cm_per_assigned_user": welch_test(t["pa_cm"].to_numpy(), c["pa_cm"].to_numpy()),
        # Operational guardrails (night orders)
        "night_order_refund_rate": two_prop_z_test(int(pn_t_ord["is_refunded"].sum()), len(pn_t_ord), int(pn_c_ord["is_refunded"].sum()), len(pn_c_ord)),
        "night_on_time_rate": two_prop_z_test(int(pn_t_ord["on_time"].sum()), len(pn_t_ord), int(pn_c_ord["on_time"].sum()), len(pn_c_ord)),
        "night_delivered_minutes": welch_test(pn_t_ord["delivered_minutes"].to_numpy(), pn_c_ord["delivered_minutes"].to_numpy()),
        "night_promo_usage_rate": two_prop_z_test(int((pn_t_ord["promo_code"] != "NONE").sum()), len(pn_t_ord), int((pn_c_ord["promo_code"] != "NONE").sum()), len(pn_c_ord)),
    }

    # Bootstrap CIs (2,000 resamples) to verify skewed count/margin metrics
    print("Computing 2,000-resample bootstrap 95% CIs...")
    boot_cis = {
        "night_orders_per_assigned_user": bootstrap_diff_ci(t["pn_orders"].to_numpy(), c["pn_orders"].to_numpy(), 2000, 42),
        "night_aov_per_order": bootstrap_diff_ci(pn_t_ord["gmv"].to_numpy(), pn_c_ord["gmv"].to_numpy(), 2000, 43),
        "night_var_cm_per_assigned_user": bootstrap_diff_ci(t["pn_var_cm"].to_numpy(), c["pn_var_cm"].to_numpy(), 2000, 44),
        "night_full_cm_per_assigned_user": bootstrap_diff_ci(t["pn_cm"].to_numpy(), c["pn_cm"].to_numpy(), 2000, 45),
        "total_cm_per_assigned_user": bootstrap_diff_ci(t["pa_cm"].to_numpy(), c["pa_cm"].to_numpy(), 2000, 46),
    }

    # ---------- 3. Novelty Effect (Week-by-Week Weeks 9–16) ----------
    # Track cumulative first-time night buyers to separate trial vs repeat novelty!
    first_wk = post_n.groupby("customer_id")["week_num"].min().rename("first_night_wk")
    post_n_ft = post_n.merge(first_wk, on="customer_id", how="left")
    post_n_ft["is_first_wk"] = (post_n_ft["week_num"] == post_n_ft["first_night_wk"]).astype(int)

    weekly_novelty = []
    for wk in range(9, 17):
        w_df = post_n_ft[post_n_ft["week_num"] == wk]
        wu = u[["customer_id", "experiment_group"]].merge(
            w_df.groupby("customer_id").agg(
                orders=("order_id", "count"),
                gmv=("gmv", "sum"),
                var_cm=("cm_before_store", "sum"),
                full_cm=("contribution_margin", "sum"),
                new_buyer=("is_first_wk", "max"),
            ).reset_index(),
            on="customer_id", how="left"
        ).fillna(0.0)
        wu["conv"] = (wu["orders"] > 0).astype(int)
        wu["ret_buyer"] = ((wu["orders"] > 0) & (wu["new_buyer"] == 0)).astype(int)
        wt = wu[wu["experiment_group"] == "free_delivery"]
        wc = wu[wu["experiment_group"] == "control"]

        w_ord = welch_test(wt["orders"].to_numpy(), wc["orders"].to_numpy())
        w_conv = two_prop_z_test(int(wt["conv"].sum()), n_t, int(wc["conv"].sum()), n_c)
        w_aov = welch_test(
            w_df[w_df["experiment_group"] == "free_delivery"]["gmv"].to_numpy(),
            w_df[w_df["experiment_group"] == "control"]["gmv"].to_numpy(),
        )
        w_var_cm = welch_test(wt["var_cm"].to_numpy(), wc["var_cm"].to_numpy())
        w_full_cm = welch_test(wt["full_cm"].to_numpy(), wc["full_cm"].to_numpy())
        w_ret = two_prop_z_test(int(wt["ret_buyer"].sum()), n_t, int(wc["ret_buyer"].sum()), n_c)
        w_new = two_prop_z_test(int(wt["new_buyer"].sum()), n_t, int(wc["new_buyer"].sum()), n_c)

        # Approximate relative lift 95% CI (delta method holding ctrl_mean fixed)
        rel_ci_lo = round(w_ord["ci_95_lo"] / w_ord["ctrl_mean"] * 100.0, 2)
        rel_ci_hi = round(w_ord["ci_95_hi"] / w_ord["ctrl_mean"] * 100.0, 2)

        weekly_novelty.append({
            "calendar_week": wk,
            "week_since_launch": wk - 8,
            "treat_orders": int(wt["orders"].sum()),
            "ctrl_orders": int(wc["orders"].sum()),
            "treat_orders_per_user": round(w_ord["treat_mean"], 5),
            "ctrl_orders_per_user": round(w_ord["ctrl_mean"], 5),
            "orders_lift_pct": w_ord["lift_pct"],
            "orders_lift_ci_lo": rel_ci_lo,
            "orders_lift_ci_hi": rel_ci_hi,
            "orders_p_value": w_ord["p_str"],
            "treat_conv_pct": round(w_conv["treat_mean"] * 100.0, 3),
            "ctrl_conv_pct": round(w_conv["ctrl_mean"] * 100.0, 3),
            "conv_lift_pct": w_conv["lift_pct"],
            "treat_aov": round(w_aov["treat_mean"], 2),
            "ctrl_aov": round(w_aov["ctrl_mean"], 2),
            "aov_lift_pct": w_aov["lift_pct"],
            "var_cm_per_user_diff": round(w_var_cm["diff"], 3),
            "full_cm_per_user_diff": round(w_full_cm["diff"], 3),
            "new_buyers_treat": int(wt["new_buyer"].sum()),
            "new_buyers_ctrl": int(wc["new_buyer"].sum()),
            "new_buyer_lift_pct": w_new["lift_pct"],
            "ret_buyer_lift_pct": w_ret["lift_pct"],
        })

    # OLS trend test on weekly orders_lift_pct
    xs = np.array([r["week_since_launch"] for r in weekly_novelty], dtype=float)
    ys = np.array([r["orders_lift_pct"] for r in weekly_novelty], dtype=float)
    slope, intercept = np.polyfit(xs, ys, 1)
    y_hat = slope * xs + intercept
    sse = float(((ys - y_hat) ** 2).sum())
    sxx = float(((xs - xs.mean()) ** 2).sum())
    se_slope = math.sqrt((sse / (len(xs) - 2)) / sxx)
    t_slope = slope / se_slope
    # Compare early (W9-10) vs late (W13-16) total orders/user directly (user-level!)
    early_ord = post_n[post_n["week_num"].isin([9, 10])].groupby("customer_id").size().rename("o")
    late_ord = post_n[post_n["week_num"].isin([13, 14, 15, 16])].groupby("customer_id").size().rename("o")
    ue = u[["customer_id", "experiment_group"]].merge(early_ord, on="customer_id", how="left").fillna(0.0)
    ul = u[["customer_id", "experiment_group"]].merge(late_ord, on="customer_id", how="left").fillna(0.0)
    early_test = welch_test(ue[ue["experiment_group"] == "free_delivery"]["o"].to_numpy(), ue[ue["experiment_group"] == "control"]["o"].to_numpy())
    late_test = welch_test(ul[ul["experiment_group"] == "free_delivery"]["o"].to_numpy(), ul[ul["experiment_group"] == "control"]["o"].to_numpy())

    # Same early vs late for per-week total orders volume (shows launch spike in both arms!)
    novelty_summary = {
        "ols_slope_pp_per_week": round(float(slope), 3),
        "ols_intercept_pct": round(float(intercept), 3),
        "ols_se": round(float(se_slope), 3),
        "ols_t_stat": round(float(t_slope), 3),
        "ols_p_value": round(two_sided_z_p(t_slope), 4),
        "early_w9_w10_lift_pct": early_test["lift_pct"],
        "late_w13_w16_lift_pct": late_test["lift_pct"],
        "decay_pp": round(early_test["lift_pct"] - late_test["lift_pct"], 2),
        "early_w9_w10_ci_abs": [early_test["ci_95_lo"], early_test["ci_95_hi"]],
        "late_w13_w16_ci_abs": [late_test["ci_95_lo"], late_test["ci_95_hi"]],
        "avg_weekly_orders_w9_w10": round(float(np.mean([r["treat_orders"] + r["ctrl_orders"] for r in weekly_novelty[:2]])), 1),
        "avg_weekly_orders_w13_w16": round(float(np.mean([r["treat_orders"] + r["ctrl_orders"] for r in weekly_novelty[4:]])), 1),
        "total_vol_drop_pct": round(
            (np.mean([r["treat_orders"] + r["ctrl_orders"] for r in weekly_novelty[4:]])
             / np.mean([r["treat_orders"] + r["ctrl_orders"] for r in weekly_novelty[:2]]) - 1.0) * 100.0,
            2,
        ),
        "verdict": (
            "Check OLS p-value! Relative lift is evaluated separately from overall category launch decay."
        ),
    }

    # ---------- 4. City-Level Heterogeneous Treatment Effects ----------
    by_city = []
    for city in ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]:
        uc = u[u["city"] == city]
        tc = uc[uc["experiment_group"] == "free_delivery"]
        cc = uc[uc["experiment_group"] == "control"]
        r_ord = welch_test(tc["pn_orders"].to_numpy(), cc["pn_orders"].to_numpy())
        r_conv = two_prop_z_test(int(tc["pn_conv"].sum()), len(tc), int(cc["pn_conv"].sum()), len(cc))
        r_vcm = welch_test(tc["pn_var_cm"].to_numpy(), cc["pn_var_cm"].to_numpy())
        r_aov = welch_test(
            pn_t_ord[pn_t_ord["city_clean"] == city]["gmv"].to_numpy(),
            pn_c_ord[pn_c_ord["city_clean"] == city]["gmv"].to_numpy(),
        )
        # Note: fixed store-night cost does NOT change per user if free_delivery rolled out to existing stores!
        by_city.append({
            "city": city,
            "treat_users": len(tc),
            "ctrl_users": len(cc),
            "treat_orders_per_user": round(r_ord["treat_mean"], 4),
            "ctrl_orders_per_user": round(r_ord["ctrl_mean"], 4),
            "orders_lift_pct": r_ord["lift_pct"],
            "orders_p_str": r_ord["p_str"],
            "conv_lift_pct": r_conv["lift_pct"],
            "aov_diff": round(r_aov["diff"], 2),
            "var_cm_per_user_diff": round(r_vcm["diff"], 2),
            "var_cm_diff_p_str": r_vcm["p_str"],
            "incremental_var_cm_if_100pct_rollout_8wk": round(r_vcm["diff"] * len(uc), 2),
            "treat_var_cm_per_order": round(float(pn_t_ord[pn_t_ord["city_clean"] == city]["cm_before_store"].mean()), 2),
            "ctrl_var_cm_per_order": round(float(pn_c_ord[pn_c_ord["city_clean"] == city]["cm_before_store"].mean()), 2),
        })

    # ---------- 5. Rollout Economics (Fixed store cost constant!) ----------
    # Crucial CFO insight: rolling out free delivery adds variable CM (NOT extra fixed store cost!)
    # Compare 100% Free Delivery vs 100% Control (INR 25 fee) across ALL 42,000 users!
    var_cm_diff_per_user = effects["night_var_cm_per_assigned_user"]["diff"]
    var_cm_ci_lo = effects["night_var_cm_per_assigned_user"]["ci_95_lo"]
    var_cm_ci_hi = effects["night_var_cm_per_assigned_user"]["ci_95_hi"]
    ord_diff_per_user = effects["night_orders_per_assigned_user"]["diff"]
    total_fixed_8wk = 16 * 56 * 2300.0  # 2,060,800

    all_ctrl_var_cm = effects["night_var_cm_per_assigned_user"]["ctrl_mean"] * len(u)
    all_treat_var_cm = effects["night_var_cm_per_assigned_user"]["treat_mean"] * len(u)
    all_ctrl_orders = effects["night_orders_per_assigned_user"]["ctrl_mean"] * len(u)
    all_treat_orders = effects["night_orders_per_assigned_user"]["treat_mean"] * len(u)

    rollout = {
        "note": "Because all 16 night-enabled stores are already open (fixed ₹2,060,800 / 8 wks), the TRUE incremental profit decision for free delivery vs ₹25 fee depends on VARIABLE CM (before fixed store cost)!",
        "all_control_8wk_orders": round(all_ctrl_orders, 0),
        "all_free_delivery_8wk_orders": round(all_treat_orders, 0),
        "incremental_orders_8wk": round(ord_diff_per_user * len(u), 0),
        "all_control_8wk_var_cm_inr": round(all_ctrl_var_cm, 2),
        "all_free_delivery_8wk_var_cm_inr": round(all_treat_var_cm, 2),
        "incremental_var_cm_8wk_inr": round(var_cm_diff_per_user * len(u), 2),
        "incremental_var_cm_8wk_ci_95": [round(var_cm_ci_lo * len(u), 2), round(var_cm_ci_hi * len(u), 2)],
        "annualized_incremental_var_cm_inr": round(var_cm_diff_per_user * len(u) * (52.0 / 8.0), 2),
        "all_control_8wk_full_cm_inr": round(all_ctrl_var_cm - total_fixed_8wk, 2),
        "all_free_delivery_8wk_full_cm_inr": round(all_treat_var_cm - total_fixed_8wk, 2),
        "all_control_full_cm_per_order": round((all_ctrl_var_cm - total_fixed_8wk) / all_ctrl_orders, 2),
        "all_free_delivery_full_cm_per_order": round((all_treat_var_cm - total_fixed_8wk) / all_treat_orders, 2),
        "breakeven_lift_pct_needed_for_free_delivery": round(
            (effects["night_var_cm_per_order"]["ctrl_mean"] / effects["night_var_cm_per_order"]["treat_mean"] - 1.0) * 100.0,
            2,
        ),
    }

    # Verify City-level Control-Only (all 42k users paying ₹25) vs Free Delivery full CM!
    city_policy_sim = []
    for city in ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]:
        uc = u[u["city"] == city]
        n_uc = len(uc)
        sc_city = 4 * 56 * 2300.0  # 515,200
        ctrl_ord_city = effects_c = float(uc[uc["experiment_group"] == "control"]["pn_orders"].mean()) * n_uc
        treat_ord_city = float(uc[uc["experiment_group"] == "free_delivery"]["pn_orders"].mean()) * n_uc
        ctrl_vcm_city = float(uc[uc["experiment_group"] == "control"]["pn_var_cm"].mean()) * n_uc
        treat_vcm_city = float(uc[uc["experiment_group"] == "free_delivery"]["pn_var_cm"].mean()) * n_uc
        city_policy_sim.append({
            "city": city,
            "fixed_store_cost_8wk": sc_city,
            "ctrl_projected_orders": round(ctrl_ord_city, 0),
            "ctrl_projected_ord_per_sn": round(ctrl_ord_city / 224.0, 2),
            "ctrl_projected_full_cm_8wk": round(ctrl_vcm_city - sc_city, 2),
            "ctrl_projected_cm_per_order": round((ctrl_vcm_city - sc_city) / ctrl_ord_city, 2),
            "fd_projected_orders": round(treat_ord_city, 0),
            "fd_projected_ord_per_sn": round(treat_ord_city / 224.0, 2),
            "fd_projected_full_cm_8wk": round(treat_vcm_city - sc_city, 2),
            "fd_projected_cm_per_order": round((treat_vcm_city - sc_city) / treat_ord_city, 2),
            "best_policy": (
                "Keep Night @ ₹25 fee" if (ctrl_vcm_city - sc_city) > 0
                else "Shut / Restructure Night"
            ),
        })

    # Verify SQL vs Python ITT match
    sql_fd = sql_itt[sql_itt["experiment_group"] == "free_delivery"].iloc[0]
    sql_ct = sql_itt[sql_itt["experiment_group"] == "control"].iloc[0]
    assert abs(sql_fd["orders_per_user"] - effects["night_orders_per_assigned_user"]["treat_mean"]) < 0.0005
    assert abs(sql_ct["orders_per_user"] - effects["night_orders_per_assigned_user"]["ctrl_mean"]) < 0.0005

    payload = {
        "srm_check": srm,
        "city_balance": city_bal,
        "assignment_integrity": assignment_integrity,
        "pre_launch_aa_checks": aa_checks,
        "treatment_effects": effects,
        "bootstrap_cis_2000": boot_cis,
        "weekly_novelty": weekly_novelty,
        "novelty_summary": novelty_summary,
        "by_city": by_city,
        "rollout_economics": rollout,
        "city_policy_simulation": city_policy_sim,
    }
    (OUTPUT_DIR / "experiment_readout.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")

    # Save tidy CSV tables for dashboard & report reuse
    pd.DataFrame(weekly_novelty).to_csv(REPORTS_DIR / "m4_weekly_novelty.csv", index=False)
    pd.DataFrame(by_city).to_csv(REPORTS_DIR / "m4_city_effects.csv", index=False)

    # ---------- Console Print Summary ----------
    print("\n=== 1. RANDOMIZATION & INTEGRITY ===")
    print("SRM:", srm)
    print("City balance:", {k: v for k, v in city_bal.items() if k != "counts"})
    print("Integrity:", assignment_integrity)
    print("\nPre-Launch A/A Balance (W1-W8):")
    for k, v in aa_checks.items():
        print(f"  {k:26s}: Treat={v['treat_mean']:9.4f} | Ctrl={v['ctrl_mean']:9.4f} | diff={v['diff']:+8.4f} | p={v['p_str']}")

    print("\n=== 2. POST-LAUNCH EFFECTS (W9-W16) ===")
    for k, v in effects.items():
        b_str = f" | boot95={boot_cis[k]}" if k in boot_cis else ""
        print(f"  {k:36s}: T={v['treat_mean']:9.4f} | C={v['ctrl_mean']:9.4f} | lift={v['lift_pct']:+6.2f}% | p={v['p_str']}{b_str}")

    print("\n=== 3. WEEKLY NOVELTY (W9-W16) ===")
    print(pd.DataFrame(weekly_novelty)[[
        "calendar_week", "treat_orders", "ctrl_orders", "orders_lift_pct",
        "orders_lift_ci_lo", "orders_lift_ci_hi", "orders_p_value", "conv_lift_pct", "aov_lift_pct", "var_cm_per_user_diff"
    ]].to_string(index=False))
    print("\nNovelty trend summary:", novelty_summary)

    print("\n=== 4. CITY HETEROGENEITY ===")
    print(pd.DataFrame(by_city).to_string(index=False))

    print("\n=== 5. ROLLOUT ECONOMICS (WHOLE-FLEET 42K USERS) ===")
    print(json.dumps(rollout, indent=2))

    print("\n=== 6. CITY POLICY SIMULATION (₹25 vs ₹0 vs SHUT) ===")
    print(pd.DataFrame(city_policy_sim).to_string(index=False))


if __name__ == "__main__":
    main()
