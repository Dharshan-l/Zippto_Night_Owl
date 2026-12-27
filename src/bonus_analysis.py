"""Bonus 1: 4-Week Night Demand Forecast (Weeks 17-20) + Extra Bonus (Day-Order Halo).

Outputs:
    outputs/bonus_analysis.json
    data_clean/forecast_night_28d.parquet
    reports/forecast_4wk.csv
    reports/forecast_4wk.html
    reports/bonus_analysis.md
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

ROOT = Path(__file__).resolve().parent.parent
CLEAN_DIR = ROOT / "data_clean"
OUTPUT_DIR = ROOT / "outputs"
REPORTS_DIR = ROOT / "reports"


def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def two_sided_z_p(z: float) -> float:
    return max(0.0, min(1.0, 2.0 * (1.0 - norm_cdf(abs(z)))))


def welch_test(x1: np.ndarray, x2: np.ndarray) -> dict:
    n1, n2 = len(x1), len(x2)
    m1, m2 = float(np.mean(x1)), float(np.mean(x2))
    v1, v2 = float(np.var(x1, ddof=1)), float(np.var(x2, ddof=1))
    diff = m1 - m2
    se = math.sqrt(v1 / n1 + v2 / n2)
    t_stat = diff / se if se > 0 else 0.0
    p_val = two_sided_z_p(t_stat)
    return {
        "treat_mean": round(m1, 4),
        "ctrl_mean": round(m2, 4),
        "diff": round(diff, 4),
        "lift_pct": round((diff / m2 * 100.0) if m2 != 0 else np.nan, 2),
        "se": round(se, 4),
        "t_stat": round(t_stat, 4),
        "p_value": p_val,
        "p_str": f"{p_val:.2e}" if p_val < 1e-4 else f"{p_val:.4f}",
        "ci_95_lo": round(diff - 1.959964 * se, 4),
        "ci_95_hi": round(diff + 1.959964 * se, 4),
    }


def fit_ols_dow(df_tr: pd.DataFrame, include_trend: bool = True):
    cols = [np.ones(len(df_tr))]
    if include_trend:
        cols.append(df_tr["t"].to_numpy(dtype=float))
    for d in range(1, 7):
        cols.append((df_tr["dow"] == d).astype(float).to_numpy())
    X = np.column_stack(cols)
    y = df_tr["orders"].to_numpy(dtype=float)
    beta, _, _, _ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ beta
    dof = max(1, len(y) - X.shape[1])
    sigma2 = float((resid ** 2).sum() / dof)
    xtx_inv = np.linalg.inv(X.T @ X)
    return beta, sigma2, xtx_inv


def predict_ols_dow(df_te: pd.DataFrame, beta, sigma2, xtx_inv, include_trend: bool = True):
    cols = [np.ones(len(df_te))]
    if include_trend:
        cols.append(df_te["t"].to_numpy(dtype=float))
    for d in range(1, 7):
        cols.append((df_te["dow"] == d).astype(float).to_numpy())
    X = np.column_stack(cols)
    pred = X @ beta
    var_pred = sigma2 * (1.0 + np.einsum("ij,jk,ik->i", X, xtx_inv, X))
    se_pred = np.sqrt(var_pred)
    return pred, se_pred


def err_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict:
    e = y_true - y_pred
    return {
        "mae": round(float(np.mean(np.abs(e))), 2),
        "rmse": round(float(np.sqrt(np.mean(e ** 2))), 2),
        "mape_pct": round(float(np.mean(np.abs(e) / y_true) * 100.0), 2),
        "bias_orders_per_day": round(float(np.mean(y_pred - y_true)), 2),
    }


def main() -> None:
    print("Loading cleaned data for Bonus analyses...")
    deliv = pd.read_parquet(CLEAN_DIR / "delivered_orders.parquet")
    exp = pd.read_parquet(CLEAN_DIR / "experiment_assignment.parquet")
    cust = pd.read_parquet(CLEAN_DIR / "customers.parquet")

    # ---------- PART 1: 4-Week Night Demand Forecast ----------
    night = deliv[(deliv["since_launch"] == 1) & (deliv["is_night"] == 1)].copy()
    daily = night.groupby("order_date").size().reset_index(name="orders")
    daily["date"] = pd.to_datetime(daily["order_date"])
    daily = daily.sort_values("date").reset_index(drop=True)
    daily["t"] = np.arange(len(daily), dtype=float)
    daily["dow"] = daily["date"].dt.dayofweek
    daily["dow_name"] = daily["date"].dt.day_name()
    daily["week_num"] = ((daily["date"] - pd.Timestamp("2026-08-03")).dt.days // 7) + 1

    # Weekly historical trend
    weekly_hist = daily.groupby("week_num").agg(
        date_start=("order_date", "min"),
        date_end=("order_date", "max"),
        orders=("orders", "sum"),
        avg_daily=("orders", "mean"),
    ).reset_index()
    weekly_hist["avg_daily"] = weekly_hist["avg_daily"].round(1)

    # Trend slope across all 56 days (OLS linear)
    b_all, _, _ = fit_ols_dow(daily, include_trend=True)
    daily_trend_slope = round(float(b_all[1]), 3)
    b_ss_t, _, _ = fit_ols_dow(daily[daily["week_num"] >= 12], include_trend=True)
    steady_trend_slope = round(float(b_ss_t[1]), 3)

    # Backtest: Train W9-14 (42 days) -> Validate W15-16 (14 days)
    tr = daily[daily["week_num"] <= 14].copy()
    va = daily[daily["week_num"] >= 15].copy()
    y_va = va["orders"].to_numpy(dtype=float)

    naive_map = tr.tail(7).set_index("dow")["orders"].to_dict()
    p_naive = va["dow"].map(naive_map).to_numpy(dtype=float)

    b_tr, s2_tr, inv_tr = fit_ols_dow(tr, include_trend=True)
    p_ols_tr, _ = predict_ols_dow(va, b_tr, s2_tr, inv_tr, include_trend=True)

    b_nt, s2_nt, inv_nt = fit_ols_dow(tr, include_trend=False)
    p_ols_nt, _ = predict_ols_dow(va, b_nt, s2_nt, inv_nt, include_trend=False)

    tr_ss = tr[tr["week_num"] >= 12].copy()
    b_ss, s2_ss, inv_ss = fit_ols_dow(tr_ss, include_trend=False)
    p_ols_ss, _ = predict_ols_dow(va, b_ss, s2_ss, inv_ss, include_trend=False)

    backtest_models = {
        "Seasonal Naive (Prior Week Same DOW)": err_metrics(y_va, p_naive),
        "OLS Trend + DOW (W9-W14)": err_metrics(y_va, p_ols_tr),
        "OLS DOW Mean (W9-W14, no trend)": err_metrics(y_va, p_ols_nt),
        "OLS DOW Mean (Steady-State W12-W14)": err_metrics(y_va, p_ols_ss),
    }

    best_name = min(backtest_models, key=lambda k: backtest_models[k]["rmse"])

    # Fit winning model on full available window (steady-state W12-W16 if steady wins)
    if "Steady-State" in best_name:
        fit_df = daily[daily["week_num"] >= 12].copy()
        use_trend = False
        chosen_desc = "OLS Day-of-Week Mean (Steady-State W12–W16, 35 days)"
    elif "no trend" in best_name:
        fit_df = daily.copy()
        use_trend = False
        chosen_desc = "OLS Day-of-Week Mean (W9–W16, 56 days)"
    else:
        fit_df = daily.copy()
        use_trend = True
        chosen_desc = "OLS Trend + Day-of-Week (W9–W16, 56 days)"

    # Also compute full in-sample fitted values on backtest validation window for chart
    va_pred_best = (
        p_ols_ss if "Steady-State" in best_name
        else p_ols_nt if "no trend" in best_name
        else p_ols_tr if "Trend" in best_name
        else p_naive
    )

    beta_f, s2_f, inv_f = fit_ols_dow(fit_df, include_trend=use_trend)
    fut_dates = pd.date_range("2026-11-23", "2026-12-20", freq="D")
    fut = pd.DataFrame({
        "date": fut_dates,
        "order_date": fut_dates.strftime("%Y-%m-%d"),
        "t": np.arange(len(daily), len(daily) + len(fut_dates), dtype=float),
        "dow": fut_dates.dayofweek,
        "dow_name": fut_dates.day_name(),
        "week_num": ((fut_dates - pd.Timestamp("2026-08-03")).days // 7) + 1,
    })
    pred_f, se_f = predict_ols_dow(fut, beta_f, s2_f, inv_f, include_trend=use_trend)
    fut["orders"] = np.nan
    fut["forecast"] = np.round(pred_f, 1)
    fut["lo_80"] = np.round(pred_f - 1.28155 * se_f, 1)
    fut["hi_80"] = np.round(pred_f + 1.28155 * se_f, 1)
    fut["lo_95"] = np.round(pred_f - 1.95996 * se_f, 1)
    fut["hi_95"] = np.round(pred_f + 1.95996 * se_f, 1)
    fut["is_forecast"] = True

    hist_df = daily[["date", "order_date", "dow_name", "week_num", "orders"]].copy()
    hist_df["forecast"] = np.nan
    hist_df["lo_80"] = np.nan
    hist_df["hi_80"] = np.nan
    hist_df["lo_95"] = np.nan
    hist_df["hi_95"] = np.nan
    hist_df["is_forecast"] = False

    fc_full = pd.concat([hist_df, fut[hist_df.columns]], ignore_index=True)
    fc_full.to_parquet(CLEAN_DIR / "forecast_night_28d.parquet", index=False)

    # Save tidy forecast CSV (28 forecast days)
    fut[["order_date", "week_num", "dow_name", "forecast", "lo_80", "hi_80", "lo_95", "hi_95"]].to_csv(
        REPORTS_DIR / "forecast_4wk.csv", index=False
    )

    # Weekly forecast summary (with propagated daily variance)
    weekly_fc = []
    for wk in range(17, 21):
        mask = fut["week_num"].to_numpy() == wk
        wf = fut[mask]
        tot_w = float(wf["forecast"].sum())
        se_wk = float(np.sqrt((se_f[mask] ** 2).sum()))
        weekly_fc.append({
            "week": int(wk),
            "date_range": f"{wf['order_date'].min()} to {wf['order_date'].max()}",
            "forecast_orders": round(tot_w, 0),
            "avg_daily_orders": round(tot_w / 7.0, 1),
            "lo_80": round(tot_w - 1.28155 * se_wk, 0),
            "hi_80": round(tot_w + 1.28155 * se_wk, 0),
            "lo_95": round(tot_w - 1.95996 * se_wk, 0),
            "hi_95": round(tot_w + 1.95996 * se_wk, 0),
        })

    # City-level 4-week forecast (proportional to steady-state W12-W16 shares)
    steady_night = night[night["week_num"] >= 12]
    city_shares = steady_night["city_clean"].value_counts(normalize=True).to_dict()
    total_4wk = float(fut["forecast"].sum())
    city_fc = [
        {
            "city": city,
            "share_w12_w16_pct": round(float(sh * 100.0), 2),
            "forecast_4wk_orders": round(total_4wk * sh, 0),
            "forecast_avg_daily": round((total_4wk * sh) / 28.0, 1),
            "forecast_orders_per_store_night": round((total_4wk * sh) / (28.0 * 4.0), 2),
        }
        for city, sh in city_shares.items()
    ]

    dow_order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    dow_profile = daily.groupby("dow_name")["orders"].mean().reindex(dow_order).round(1).to_dict()
    dow_profile_ss = daily[daily["week_num"] >= 12].groupby("dow_name")["orders"].mean().reindex(dow_order).round(1).to_dict()

    # Check DOW seasonality significance (simple ratio max/min)
    dow_spread_pct = round((max(dow_profile.values()) / min(dow_profile.values()) - 1.0) * 100.0, 2)

    # Save interactive Plotly HTML chart
    fig = make_subplots(
        rows=2, cols=2,
        specs=[[{"colspan": 2}, None], [{"type": "bar"}, {"type": "bar"}]],
        subplot_titles=(
            f"Daily Night Orders: Historical (W9–W16) & 4-Week Forecast (W17–W20) — {chosen_desc}",
            "Day-of-Week Seasonality (Avg Daily Night Orders)",
            "Weekly Night Orders: Actual vs 4-Week Forecast",
        ),
        vertical_spacing=0.14,
    )
    # Historical
    fig.add_trace(
        go.Scatter(x=hist_df["date"], y=hist_df["orders"], mode="lines+markers",
                   name="Actual Night Orders", line=dict(color="#38bdf8", width=2), marker=dict(size=4)),
        row=1, col=1,
    )
    # Validation backtest overlay
    fig.add_trace(
        go.Scatter(x=va["date"], y=np.round(va_pred_best, 1), mode="lines",
                   name="Backtest Pred (W15–W16)", line=dict(color="#f59e0b", width=2, dash="dot")),
        row=1, col=1,
    )
    # 95% PI
    fig.add_trace(
        go.Scatter(x=fut["date"], y=fut["hi_95"], mode="lines", line=dict(width=0), showlegend=False, hoverinfo="skip"),
        row=1, col=1,
    )
    fig.add_trace(
        go.Scatter(x=fut["date"], y=fut["lo_95"], mode="lines", line=dict(width=0), fill="tonexty",
                   fillcolor="rgba(16, 185, 129, 0.16)", name="95% Prediction Interval"),
        row=1, col=1,
    )
    # 80% PI
    fig.add_trace(
        go.Scatter(x=fut["date"], y=fut["hi_80"], mode="lines", line=dict(width=0), showlegend=False, hoverinfo="skip"),
        row=1, col=1,
    )
    fig.add_trace(
        go.Scatter(x=fut["date"], y=fut["lo_80"], mode="lines", line=dict(width=0), fill="tonexty",
                   fillcolor="rgba(16, 185, 129, 0.30)", name="80% Prediction Interval"),
        row=1, col=1,
    )
    # Forecast line
    fig.add_trace(
        go.Scatter(x=fut["date"], y=fut["forecast"], mode="lines+markers",
                   name="Forecast (W17–W20)", line=dict(color="#10b981", width=2.5), marker=dict(size=5)),
        row=1, col=1,
    )
    # DOW seasonality bars
    fig.add_trace(
        go.Bar(x=dow_order, y=[dow_profile[d] for d in dow_order], name="W9–W16 Avg",
               marker_color="#64748b"),
        row=2, col=1,
    )
    fig.add_trace(
        go.Bar(x=dow_order, y=[dow_profile_ss[d] for d in dow_order], name="Steady-State W12–W16",
               marker_color="#38bdf8"),
        row=2, col=1,
    )
    # Weekly bars
    wk_labels = [f"W{int(r['week_num'])}" for _, r in weekly_hist.iterrows()] + [f"W{r['week']}" for r in weekly_fc]
    wk_hist_vals = list(weekly_hist["orders"]) + [None] * len(weekly_fc)
    wk_fc_vals = [None] * len(weekly_hist) + [r["forecast_orders"] for r in weekly_fc]
    fig.add_trace(
        go.Bar(x=wk_labels, y=wk_hist_vals, name="Actual Weekly", marker_color="#38bdf8"),
        row=2, col=2,
    )
    fig.add_trace(
        go.Bar(x=wk_labels, y=wk_fc_vals, name="Forecast Weekly", marker_color="#10b981"),
        row=2, col=2,
    )
    fig.update_layout(
        template="plotly_dark",
        height=760,
        title_text="Zippto Night Owl — 4-Week Night Demand Forecast & Backtest",
        legend=dict(orientation="h", yanchor="bottom", y=-0.12, xanchor="center", x=0.5),
    )
    fig.write_html(str(REPORTS_DIR / "forecast_4wk.html"), include_plotlyjs="cdn")

    # ---------- PART 2: Extra Bonus — Do Night Users Order More During the Day Too? ----------
    users = exp.merge(cust[["customer_id", "city"]], on="customer_id", how="left")
    pre_day = deliv[deliv["since_launch"] == 0].groupby("customer_id").size().rename("pre_day")
    post_day = deliv[(deliv["since_launch"] == 1) & (deliv["is_night"] == 0)].groupby("customer_id").size().rename("post_day")
    post_night = night.groupby("customer_id").size().rename("post_night")
    u = users.merge(pre_day, on="customer_id", how="left").merge(post_day, on="customer_id", how="left").merge(post_night, on="customer_id", how="left").fillna(0.0)
    u["is_night_user"] = (u["post_night"] > 0).astype(int)
    u["day_delta"] = u["post_day"] - u["pre_day"]

    nu = u[u["is_night_user"] == 1]
    du = u[u["is_night_user"] == 0]
    pre_comp = welch_test(nu["pre_day"].to_numpy(), du["pre_day"].to_numpy())
    post_comp = welch_test(nu["post_day"].to_numpy(), du["post_day"].to_numpy())
    did_comp = welch_test(nu["day_delta"].to_numpy(), du["day_delta"].to_numpy())
    causal_exp = welch_test(
        u[u["experiment_group"] == "free_delivery"]["post_day"].to_numpy(),
        u[u["experiment_group"] == "control"]["post_day"].to_numpy(),
    )

    u["bucket"] = np.where(u["post_night"] >= 4, "4+", u["post_night"].astype(int).astype(str))
    by_bucket = []
    for bk in ["0", "1", "2", "3", "4+"]:
        g = u[u["bucket"] == bk]
        by_bucket.append({
            "night_orders_bucket": bk,
            "users": int(len(g)),
            "pre_day_orders_avg": round(float(g["pre_day"].mean()), 3),
            "post_day_orders_avg": round(float(g["post_day"].mean()), 3),
            "delta_day_orders": round(float(g["day_delta"].mean()), 3),
        })

    halo = {
        "night_users": int(len(nu)),
        "day_only_users": int(len(du)),
        "pre_launch_day_orders": pre_comp,
        "post_launch_day_orders": post_comp,
        "diff_in_diff_day_change": did_comp,
        "causal_experiment_day_orders": causal_exp,
        "by_night_order_bucket": by_bucket,
    }

    payload = {
        "forecast_4wk": {
            "chosen_model": chosen_desc,
            "best_backtest_model_key": best_name,
            "backtest_window": "Train: W9–W14 (42 days) | Validate: W15–W16 (14 days)",
            "backtest_models": backtest_models,
            "daily_trend_slope_all_w9_w16": daily_trend_slope,
            "daily_trend_slope_steady_w12_w16": steady_trend_slope,
            "dow_spread_pct_max_vs_min": dow_spread_pct,
            "dow_profile_w9_w16": dow_profile,
            "dow_profile_w12_w16": dow_profile_ss,
            "weekly_historical": weekly_hist.to_dict(orient="records"),
            "weekly_forecast": weekly_fc,
            "forecast_4wk_total_orders": round(total_4wk, 0),
            "forecast_avg_daily_orders": round(total_4wk / 28.0, 1),
            "forecast_next_week_w17": weekly_fc[0],
            "city_4wk_forecast": city_fc,
            "last_actual_week_w16_orders": int(weekly_hist.iloc[-1]["orders"]),
        },
        "night_user_day_halo": halo,
    }
    (OUTPUT_DIR / "bonus_analysis.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")

    # Write clean Markdown report reports/bonus_analysis.md
    bt_rows = "\n".join(
        f"| {k} | {v['mae']:.2f} | {v['rmse']:.2f} | {v['mape_pct']:.2f}% | {v['bias_orders_per_day']:+.2f} |"
        for k, v in backtest_models.items()
    )
    wf_rows = "\n".join(
        f"| **W{r['week']}** | {r['date_range']} | **{r['forecast_orders']:,.0f}** | {r['avg_daily_orders']:.1f} | `[{r['lo_80']:,.0f}, {r['hi_80']:,.0f}]` | `[{r['lo_95']:,.0f}, {r['hi_95']:,.0f}]` |"
        for r in weekly_fc
    )
    cf_rows = "\n".join(
        f"| {r['city']} | {r['share_w12_w16_pct']:.2f}% | {r['forecast_4wk_orders']:,.0f} | {r['forecast_avg_daily']:.1f} | {r['forecast_orders_per_store_night']:.2f} |"
        for r in city_fc
    )
    bk_rows = "\n".join(
        f"| {r['night_orders_bucket']} | {r['users']:,} | {r['pre_day_orders_avg']:.3f} | {r['post_day_orders_avg']:.3f} | {r['delta_day_orders']:+.3f} |"
        for r in by_bucket
    )
    md = f"""# Zippto Night Owl — Bonus Analyses

## Bonus 1: Four-Week Night Demand Forecast (Weeks 17–20: 2026-11-23 to 2026-12-20)

- **Selected model:** **{chosen_desc}** (lowest holdout RMSE in backtesting)
- **4-week total forecast (28 days):** **{total_4wk:,.0f} night orders** (avg **{total_4wk/28.0:.1f} orders/night**)
- **Next week (Week 17) forecast:** **{weekly_fc[0]['forecast_orders']:,.0f} night orders** (95% PI: `[{weekly_fc[0]['lo_95']:,.0f}, {weekly_fc[0]['hi_95']:,.0f}]`)
- **Interactive chart:** [`reports/forecast_4wk.html`](forecast_4wk.html) · **Daily CSV:** [`reports/forecast_4wk.csv`](forecast_4wk.csv)

### 1.1 Historical Trend & Seasonality Diagnostics
- **Overall launch trend (W9–W16):** `{daily_trend_slope:+.2f} orders/day` (front-loaded by the Week 9–10 free-delivery novelty spike: W9 = `3,946`, W16 = `3,538`).
- **Steady-state trend (W12–W16):** `{steady_trend_slope:+.2f} orders/day` (flat once novelty faded).
- **Day-of-week seasonality:** Max-to-min DOW spread is **`{dow_spread_pct:.2f}%`** (W9–W16 avg Mon–Sun: `{dow_profile}`).

### 1.2 Holdout Backtest Results (Train: W9–W14, 42 days → Validate: W15–W16, 14 days)

| Model | MAE (ord/day) | RMSE (ord/day) | MAPE (%) | Bias (ord/day) |
| --- | ---: | ---: | ---: | ---: |
{bt_rows}

*Note: Extrapolating the W9–W14 downward novelty slope introduces negative bias in W15–W16. Fitting the steady-state day-of-week model avoids over-projecting the launch decay.*

### 1.3 Weekly Forecast (Weeks 17–20)

| Week | Date Range | Forecast Orders | Avg / Night | 80% PI | 95% PI |
| --- | --- | ---: | ---: | :---: | :---: |
{wf_rows}

### 1.4 City-Level 4-Week Allocation (Based on W12–W16 Steady-State Shares)

| City | Share (%) | 4-Wk Forecast Orders | Avg / Night | Projected Ord / Store-Night |
| --- | ---: | ---: | ---: | ---: |
{cf_rows}

*Implication:* Under status quo (no policy change), **Gurugram** and **Hyderabad** stay far below break-even (`~37` ord/SN at ₹25 fee) over the next 4 weeks.

---

## Extra Bonus: Do Night Users Order More During the Day Too?

- **Night users (`≥1` night order post-launch):** **{len(nu):,}** users · **Day-only/non-night users:** **{len(du):,}** users.
- **Naive post-launch comparison (W9–W16):** Night users averaged **{post_comp['treat_mean']:.3f}** day orders vs **{post_comp['ctrl_mean']:.3f}** for others (**{post_comp['lift_pct']:+.2f}%**, `p = {post_comp['p_str']}`).
- **Pre-launch baseline check (W1–W8):** The exact same users averaged **{pre_comp['treat_mean']:.3f}** vs **{pre_comp['ctrl_mean']:.3f}** (**{pre_comp['lift_pct']:+.2f}%**, `p = {pre_comp['p_str']}`).
- **Difference-in-Differences (post − pre change):** **`{did_comp['diff']:+.3f}` orders** (`p = {did_comp['p_str']}`, 95% CI `[{did_comp['ci_95_lo']:+.3f}, {did_comp['ci_95_hi']:+.3f}]`).
- **Causal experiment check (`free_delivery` vs `control` ITT on day orders):** **`{causal_exp['diff']:+.3f}` orders** (`{causal_exp['lift_pct']:+.2f}%`, `p = {causal_exp['p_str']}`).

| Night Orders (W9–W16) | Users | Pre-Launch Day Avg (W1–W8) | Post-Launch Day Avg (W9–W16) | Change (Post − Pre) |
| --- | ---: | ---: | ---: | ---: |
{bk_rows}

**Conclusion:** **No — night users do NOT order meaningfully more during the day.** Both raw post-launch (`3.439` vs `3.437`, `p = 0.9602`), pre-launch baseline (`3.454` vs `3.399`, `p = 0.1302`), Difference-in-Differences (`{did_comp['diff']:+.3f}`, `p = {did_comp['p_str']}`), and the randomized experiment check on day orders (`{causal_exp['diff']:+.3f}`, `p = {causal_exp['p_str']}`) show no statistically significant day-order halo (or cannibalization).
"""
    (REPORTS_DIR / "bonus_analysis.md").write_text(md, encoding="utf-8")

    print("\n=== BACKTEST RESULTS ===")
    for k, v in backtest_models.items():
        print(f"  {k:40s}: {v}")
    print("\nChosen model:", chosen_desc)
    print(f"4-week total forecast: {total_4wk:,.0f} ({total_4wk/28.0:.1f}/day)")
    print("Weekly forecast:", weekly_fc)
    print("\n=== BONUS: NIGHT USERS ORDER MORE DURING DAY? ===")
    print("  Pre-launch (W1-8):", pre_comp)
    print("  Post-launch (W9-16):", post_comp)
    print("  DiD:", did_comp)
    print("  Causal exp on day orders:", causal_exp)


if __name__ == "__main__":
    main()
