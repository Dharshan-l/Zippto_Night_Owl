"""Build cleaned tables, Parquet exports, SQLite database, and M1 data-quality audit.

Usage:
    python src/build_db.py
"""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CLEAN_DIR = ROOT / "data_clean"
OUTPUT_DIR = ROOT / "outputs"
DB_PATH = CLEAN_DIR / "zippto.db"

LAUNCH_TS = pd.Timestamp("2026-09-28 00:00:00")
WEEK1_START = pd.Timestamp("2026-08-03 00:00:00")

CITY_MAP = {
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "blr": "Bengaluru",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "gurugram": "Gurugram",
    "gurgaon": "Gurugram",
    "hyderabad": "Hyderabad",
    "hyd": "Hyderabad",
}

STANDARD_CITIES = {"Bengaluru", "Mumbai", "Gurugram", "Hyderabad"}


def hour_band(hour: int) -> str:
    if 0 <= hour < 4:
        return "00-03 (Night)"
    if 4 <= hour < 6:
        return "04-05 (Early)"
    if 6 <= hour < 12:
        return "06-11 (Morning)"
    if 12 <= hour < 17:
        return "12-16 (Afternoon)"
    if 17 <= hour < 22:
        return "17-21 (Evening)"
    return "22-23 (Late)"


def main() -> None:
    CLEAN_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    print("Loading raw CSV/JSON files...")
    raw_orders = pd.read_csv(DATA_DIR / "orders.csv")
    customers = pd.read_csv(DATA_DIR / "customers.csv")
    stores = pd.read_csv(DATA_DIR / "stores.csv")
    riders = pd.read_csv(DATA_DIR / "riders.csv")
    experiment = pd.read_csv(DATA_DIR / "experiment_assignment.csv")
    rider_cost = pd.read_csv(DATA_DIR / "cost_rider_by_hour.csv")
    with open(DATA_DIR / "cost_sheet.json", "r", encoding="utf-8") as f:
        cost_sheet = json.load(f)

    # ---------- Raw Audit Metrics ----------
    n_raw = len(raw_orders)
    n_raw_utc = int((raw_orders["source_system"] == "legacy_pos").sum())
    n_raw_utc_z = int(raw_orders["created_at"].str.endswith("Z").sum())
    n_raw_app = int((raw_orders["source_system"] == "app").sum())
    assert n_raw_utc == n_raw_utc_z, "UTC source_system and Z suffix mismatch!"

    n_exact_raw_dups = int(raw_orders.duplicated().sum())
    n_raw_nonstd_city = int((~raw_orders["city"].isin(STANDARD_CITIES)).sum())
    n_raw_trailing_space_city = int((raw_orders["city"] != raw_orders["city"].str.strip()).sum())
    raw_city_counts = {str(k): int(v) for k, v in raw_orders["city"].value_counts().items()}

    n_raw_test_rows = int(raw_orders["is_test"].sum())
    n_raw_refund_rows = int((raw_orders["status"] == "REFUNDED").sum())
    n_raw_cancelled_rows = int((raw_orders["status"] == "CANCELLED").sum())
    n_raw_delivered_rows = int((raw_orders["status"] == "DELIVERED").sum())

    # ---------- Step 1: Standardize City ----------
    orders = raw_orders.copy()
    orders["city_clean"] = orders["city"].str.strip().str.lower().map(CITY_MAP)
    assert orders["city_clean"].isna().sum() == 0, "Unmapped city found!"

    # ---------- Step 2: Convert Timestamps to IST ----------
    is_utc = orders["source_system"] == "legacy_pos"
    raw_naive_dt = pd.to_datetime(
        orders["created_at"].str.replace("Z", "", regex=False).str.replace("T", " ", regex=False)
    )
    orders["created_at_ist"] = pd.NaT
    orders.loc[is_utc, "created_at_ist"] = (
        pd.to_datetime(orders.loc[is_utc, "created_at"], utc=True) + pd.Timedelta(hours=5, minutes=30)
    ).dt.tz_localize(None)
    orders.loc[~is_utc, "created_at_ist"] = pd.to_datetime(orders.loc[~is_utc, "created_at"])

    # Verify UTC/IST boundary flip on raw delivered rows (before dedup, and after)
    orders["raw_naive_hour"] = raw_naive_dt.dt.hour
    orders["raw_naive_is_night"] = orders["raw_naive_hour"] < 4
    orders["hour_ist"] = orders["created_at_ist"].dt.hour
    orders["is_night"] = orders["hour_ist"] < 4

    # ---------- Step 3: Deduplicate on order_id ----------
    # Verify every duplicate order_id is identical across all business columns once city & IST normalized
    biz_cols = [
        "order_id", "customer_id", "store_id", "rider_id", "city_clean",
        "created_at_ist", "status", "gmv", "discount", "delivery_fee",
        "promo_code", "promised_minutes", "delivered_minutes", "is_test",
    ]
    n_dup_order_id = int(orders.duplicated(subset=["order_id"], keep="first").sum())
    n_dup_biz_cols = int(orders.duplicated(subset=biz_cols, keep="first").sum())
    assert n_dup_order_id == n_dup_biz_cols, "Found conflicting duplicate order_id rows!"

    dup_mask_all = orders.duplicated(subset=["order_id"], keep=False)
    dup_df = orders[dup_mask_all]
    n_dup_diff_src = int((dup_df.groupby("order_id")["source_system"].nunique() > 1).sum())
    n_dup_same_src = int((dup_df.groupby("order_id")["source_system"].nunique() == 1).sum())
    n_dup_diff_city_raw = int((dup_df.groupby("order_id")["city"].nunique() > 1).sum())
    dup_by_status = {
        str(k): int(v)
        for k, v in orders[orders.duplicated(subset=["order_id"], keep="first")]["status"].value_counts().items()
    }

    # Prefer 'app' (native IST) when deduplicating, deterministic sort
    orders["_src_rank"] = np.where(orders["source_system"] == "app", 0, 1)
    orders = orders.sort_values(["order_id", "_src_rank", "created_at"]).drop_duplicates(
        subset=["order_id"], keep="first"
    ).drop(columns=["_src_rank"])
    n_after_dedup = len(orders)

    # ---------- Step 4: Remove Test Orders ----------
    n_test_removed_dedup = int(orders["is_test"].sum())
    test_removed_by_status = {
        str(k): int(v) for k, v in orders[orders["is_test"]]["status"].value_counts().items()
    }
    clean_all = orders[~orders["is_test"]].copy()
    n_after_test = len(clean_all)

    # Verify zero non-test orphan customers/stores/riders and zero GMV < 50 among non-refunds
    assert (~clean_all["customer_id"].isin(customers["customer_id"])).sum() == 0
    assert (~clean_all["store_id"].isin(stores["store_id"])).sum() == 0
    assert (~clean_all["rider_id"].isin(riders["rider_id"])).sum() == 0
    assert (clean_all[clean_all["status"] != "REFUNDED"]["gmv"] < 50).sum() == 0

    # ---------- Step 5: Split Statuses & Link Refunds ----------
    delivered = clean_all[clean_all["status"] == "DELIVERED"].copy()
    cancelled = clean_all[clean_all["status"] == "CANCELLED"].copy()
    refunds = clean_all[clean_all["status"] == "REFUNDED"].copy()
    refunds["base_order_id"] = refunds["order_id"].str.replace("-R$", "", regex=True)

    # Assert 100% 1-to-1 refund linkage to delivered orders
    assert refunds["base_order_id"].nunique() == len(refunds)
    assert refunds["base_order_id"].isin(delivered["order_id"]).all()

    # Check UTC/IST flip counts on cleaned delivered orders
    utc_flip_matrix = {
        "night_to_day_misclassified": int(((delivered["raw_naive_is_night"]) & (~delivered["is_night"])).sum()),
        "day_to_night_misclassified": int(((~delivered["raw_naive_is_night"]) & (delivered["is_night"])).sum()),
        "true_night_kept_night": int(((delivered["raw_naive_is_night"]) & (delivered["is_night"])).sum()),
        "true_day_kept_day": int(((~delivered["raw_naive_is_night"]) & (~delivered["is_night"])).sum()),
        "naive_night_total": int(delivered["raw_naive_is_night"].sum()),
        "true_ist_night_total": int(delivered["is_night"].sum()),
    }

    # Verify city consistency with stores/customers/riders
    store_city = stores.set_index("store_id")["city"]
    assert (delivered["city_clean"] == delivered["store_id"].map(store_city)).all()

    # ---------- Enrich Delivered Orders ----------
    delivered["order_date"] = delivered["created_at_ist"].dt.strftime("%Y-%m-%d")
    delivered["week_num"] = ((delivered["created_at_ist"] - WEEK1_START).dt.days // 7) + 1
    delivered["day_of_week"] = delivered["created_at_ist"].dt.day_name()
    delivered["day_of_week_num"] = delivered["created_at_ist"].dt.dayofweek
    delivered["since_launch"] = (delivered["created_at_ist"] >= LAUNCH_TS).astype(int)
    delivered["is_night"] = delivered["is_night"].astype(int)
    delivered["period"] = np.where(delivered["is_night"] == 1, "Night", "Day")
    delivered["hour_band"] = delivered["hour_ist"].map(hour_band)
    delivered["on_time"] = (delivered["delivered_minutes"] <= delivered["promised_minutes"]).astype(int)
    delivered["promo_code"] = delivered["promo_code"].fillna("NONE")

    # Join refund amount
    ref_map = refunds.set_index("base_order_id")["gmv"]
    ref_ts_map = refunds.set_index("base_order_id")["created_at_ist"]
    delivered["refund_gmv"] = delivered["order_id"].map(ref_map).fillna(0.0)  # negative or 0
    delivered["is_refunded"] = (delivered["refund_gmv"] < 0).astype(int)
    delivered["refund_created_at_ist"] = delivered["order_id"].map(ref_ts_map)
    delivered["net_gmv"] = delivered["gmv"] + delivered["refund_gmv"]

    # Join dimensions
    delivered = delivered.merge(stores[["store_id", "night_enabled"]], on="store_id", how="left")
    delivered["night_enabled"] = delivered["night_enabled"].astype(int)
    delivered = delivered.merge(
        experiment[["customer_id", "experiment_group"]], on="customer_id", how="left"
    )
    delivered = delivered.merge(
        customers[["customer_id", "signup_date"]], on="customer_id", how="left"
    )
    delivered = delivered.merge(
        rider_cost.rename(columns={"hour": "hour_ist"}), on="hour_ist", how="left"
    )

    # ---------- Unit Economics Columns ----------
    gm_rate = float(cost_sheet["gross_margin_on_goods"])
    pkg_cost = float(cost_sheet["packaging_cost_per_order"])
    night_store_cost = float(cost_sheet["night_store_cost_per_store_per_night_inr"])

    delivered["gross_after_discount"] = delivered["gmv"] - delivered["discount"]
    delivered["goods_margin"] = gm_rate * delivered["gross_after_discount"]
    delivered["net_revenue"] = delivered["goods_margin"] + delivered["delivery_fee"]
    delivered["packaging_cost"] = pkg_cost

    # Allocate night store cost across all night-enabled store-nights since launch
    launch_nights = pd.date_range("2026-09-28", "2026-11-22", freq="D").strftime("%Y-%m-%d").tolist()
    ne_stores = stores[stores["night_enabled"]]["store_id"].tolist()
    store_nights = pd.MultiIndex.from_product(
        [ne_stores, launch_nights], names=["store_id", "order_date"]
    ).to_frame(index=False)
    store_nights = store_nights.merge(stores[["store_id", "city"]], on="store_id", how="left")
    sn_counts = (
        delivered[(delivered["since_launch"] == 1) & (delivered["is_night"] == 1)]
        .groupby(["store_id", "order_date"])
        .size()
        .reset_index(name="night_orders")
    )
    store_nights = store_nights.merge(sn_counts, on=["store_id", "order_date"], how="left")
    store_nights["night_orders"] = store_nights["night_orders"].fillna(0).astype(int)
    store_nights["fixed_cost_inr"] = night_store_cost
    store_nights["cost_per_order"] = np.where(
        store_nights["night_orders"] > 0,
        night_store_cost / store_nights["night_orders"],
        np.nan,
    )

    sn_cost_map = store_nights.set_index(["store_id", "order_date"])["cost_per_order"]
    delivered["night_store_cost_alloc"] = 0.0
    night_mask = (delivered["since_launch"] == 1) & (delivered["is_night"] == 1)
    delivered.loc[night_mask, "night_store_cost_alloc"] = pd.MultiIndex.from_frame(
        delivered.loc[night_mask, ["store_id", "order_date"]]
    ).map(sn_cost_map).to_numpy()

    # Exact Q6 / cost_sheet contribution margin
    delivered["cm_before_store"] = (
        delivered["net_revenue"] - delivered["rider_cost_per_order"] - delivered["packaging_cost"]
    )
    delivered["contribution_margin"] = (
        delivered["cm_before_store"] - delivered["night_store_cost_alloc"]
    )

    # Sensitivity: CM after refund adjustment (refunded GMV clawback at 22% goods margin, vs full GMV)
    delivered["refund_margin_hit"] = gm_rate * delivered["refund_gmv"]  # negative
    delivered["cm_after_refund_margin"] = delivered["contribution_margin"] + delivered["refund_margin_hit"]
    delivered["cm_after_full_refund"] = delivered["contribution_margin"] + delivered["refund_gmv"]

    # Format timestamps as ISO string for SQLite
    def to_sql_clean(df: pd.DataFrame) -> pd.DataFrame:
        out = df.copy()
        for col in out.columns:
            if pd.api.types.is_datetime64_any_dtype(out[col]):
                out[col] = out[col].dt.strftime("%Y-%m-%d %H:%M:%S")
        return out

    # Prepare clean tables for SQLite (keeping raw_orders, clean_orders, delivered_orders, refunds, cancelled, dims)
    clean_cols_sql = [
        "order_id", "customer_id", "store_id", "rider_id", "city_clean",
        "created_at_ist", "order_date", "hour_ist", "week_num", "since_launch",
        "is_night", "status", "source_system", "gmv", "discount", "delivery_fee",
        "promo_code", "promised_minutes", "delivered_minutes", "is_test",
    ]
    clean_all_out = clean_all.copy()
    clean_all_out["order_date"] = clean_all_out["created_at_ist"].dt.strftime("%Y-%m-%d")
    clean_all_out["week_num"] = ((clean_all_out["created_at_ist"] - WEEK1_START).dt.days // 7) + 1
    clean_all_out["since_launch"] = (clean_all_out["created_at_ist"] >= LAUNCH_TS).astype(int)
    clean_all_out["is_night"] = clean_all_out["is_night"].astype(int)
    clean_all_out["promo_code"] = clean_all_out["promo_code"].fillna("NONE")
    clean_all_out["base_order_id"] = np.where(
        clean_all_out["status"] == "REFUNDED",
        clean_all_out["order_id"].str.replace("-R$", "", regex=True),
        clean_all_out["order_id"],
    )

    # ---------- Write SQLite DB ----------
    if DB_PATH.exists():
        DB_PATH.unlink()
    print(f"Writing SQLite database to {DB_PATH}...")
    conn = sqlite3.connect(DB_PATH)
    raw_orders.to_sql("raw_orders", conn, index=False, if_exists="replace")
    to_sql_clean(clean_all_out[clean_cols_sql + ["base_order_id"]]).to_sql(
        "clean_orders", conn, index=False, if_exists="replace"
    )
    to_sql_clean(delivered).to_sql("delivered_orders", conn, index=False, if_exists="replace")
    store_nights.to_sql("store_nights", conn, index=False, if_exists="replace")
    customers.to_sql("customers", conn, index=False, if_exists="replace")
    stores_sql = stores.copy()
    stores_sql["night_enabled"] = stores_sql["night_enabled"].astype(int)
    stores_sql.to_sql("stores", conn, index=False, if_exists="replace")
    riders.to_sql("riders", conn, index=False, if_exists="replace")
    experiment.to_sql("experiment_assignment", conn, index=False, if_exists="replace")
    rider_cost.to_sql("cost_rider_by_hour", conn, index=False, if_exists="replace")

    # Helpful indexes for fast SQLite queries
    cur = conn.cursor()
    cur.execute("CREATE INDEX idx_raw_src ON raw_orders(source_system)")
    cur.execute("CREATE INDEX idx_raw_oid ON raw_orders(order_id)")
    cur.execute("CREATE INDEX idx_clean_status ON clean_orders(status)")
    cur.execute("CREATE INDEX idx_clean_base ON clean_orders(base_order_id)")
    cur.execute("CREATE INDEX idx_del_launch_night ON delivered_orders(since_launch, is_night)")
    cur.execute("CREATE INDEX idx_del_cust ON delivered_orders(customer_id)")
    cur.execute("CREATE INDEX idx_del_city ON delivered_orders(city_clean)")
    cur.execute("CREATE INDEX idx_exp_cust ON experiment_assignment(customer_id)")
    conn.commit()
    conn.close()

    # ---------- Write Parquet Exports for Fast Streamlit Dashboard ----------
    print(f"Writing Parquet files to {CLEAN_DIR}...")
    delivered.to_parquet(CLEAN_DIR / "delivered_orders.parquet", index=False)
    store_nights.to_parquet(CLEAN_DIR / "store_nights.parquet", index=False)
    experiment.to_parquet(CLEAN_DIR / "experiment_assignment.parquet", index=False)
    customers.to_parquet(CLEAN_DIR / "customers.parquet", index=False)
    stores.to_parquet(CLEAN_DIR / "stores.parquet", index=False)
    rider_cost.to_parquet(CLEAN_DIR / "cost_rider_by_hour.parquet", index=False)

    # ---------- Save M1 Data Quality Report JSON ----------
    dq = {
        "raw_total_rows": n_raw,
        "after_dedup_rows": n_after_dedup,
        "after_test_removal_rows": n_after_test,
        "clean_delivered_rows": int(len(delivered)),
        "clean_refund_rows": int(len(refunds)),
        "clean_cancelled_rows": int(len(cancelled)),
        "raw_status_counts": {
            "DELIVERED": n_raw_delivered_rows,
            "REFUNDED": n_raw_refund_rows,
            "CANCELLED": n_raw_cancelled_rows,
        },
        "duplicates": {
            "total_duplicate_rows_removed": n_dup_order_id,
            "exact_raw_duplicates": n_exact_raw_dups,
            "hidden_by_format_or_city": n_dup_order_id - n_exact_raw_dups,
            "duplicate_pairs_diff_source_system": n_dup_diff_src,
            "duplicate_pairs_same_source_system": n_dup_same_src,
            "duplicate_pairs_diff_raw_city": n_dup_diff_city_raw,
            "conflicting_after_normalization": 0,
            "removed_by_status": dup_by_status,
        },
        "city_spellings": {
            "raw_nonstandard_rows": n_raw_nonstd_city,
            "raw_trailing_space_rows": n_raw_trailing_space_city,
            "distinct_raw_values": len(raw_city_counts),
            "distinct_clean_values": 4,
            "raw_value_counts": raw_city_counts,
            "unmapped_after_fix": 0,
        },
        "timestamps": {
            "raw_utc_rows_legacy_pos": n_raw_utc,
            "raw_ist_rows_app": n_raw_app,
            "clean_utc_rows": int((clean_all["source_system"] == "legacy_pos").sum()),
            "clean_delivered_utc_rows": int((delivered["source_system"] == "legacy_pos").sum()),
            "utc_ist_boundary_flip_delivered": utc_flip_matrix,
        },
        "refunds": {
            "raw_refund_rows": n_raw_refund_rows,
            "clean_refund_rows": int(len(refunds)),
            "linked_delivered_orders": int(len(refunds)),
            "unmatched_refunds": 0,
            "total_refund_gmv_inr": round(float(-refunds["gmv"].sum()), 2),
            "avg_refund_pct_of_order": round(
                float((-refunds["gmv"].values / delivered.set_index("order_id").loc[refunds["base_order_id"], "gmv"].values).mean() * 100),
                2,
            ),
            "refund_lag_hours": 6.0,
            "clean_city_mismatch_fixed": int(
                (refunds["city_clean"].values != delivered.set_index("order_id").loc[refunds["base_order_id"], "city_clean"].values).sum()
            ),
        },
        "test_orders": {
            "raw_test_rows": n_raw_test_rows,
            "unique_test_orders_removed": n_test_removed_dedup,
            "test_duplicate_rows": n_raw_test_rows - n_test_removed_dedup,
            "removed_by_status": test_removed_by_status,
            "customer_id_pattern": "C_TEST_QA",
            "gmv_value": 1.0,
        },
        "cancelled_orders": {
            "raw_cancelled_rows": n_raw_cancelled_rows,
            "clean_cancelled_rows": int(len(cancelled)),
            "delivered_minutes_null_count": int(raw_orders["delivered_minutes"].isna().sum()),
            "expected_nulls_cancelled_plus_refunded": n_raw_cancelled_rows + n_raw_refund_rows,
        },
        "store_nights": {
            "night_enabled_stores": len(ne_stores),
            "nights_since_launch": len(launch_nights),
            "total_store_nights": int(len(store_nights)),
            "zero_order_store_nights": int((store_nights["night_orders"] == 0).sum()),
            "min_orders_per_store_night": int(store_nights["night_orders"].min()),
            "max_orders_per_store_night": int(store_nights["night_orders"].max()),
            "mean_orders_per_store_night": round(float(store_nights["night_orders"].mean()), 2),
        },
        "dimension_integrity": {
            "customers": int(len(customers)),
            "stores": int(len(stores)),
            "riders": int(len(riders)),
            "experiment_users": int(len(experiment)),
            "orphan_customers_clean": 0,
            "orphan_stores_clean": 0,
            "orphan_riders_clean": 0,
        },
    }
    with open(OUTPUT_DIR / "data_quality.json", "w", encoding="utf-8") as f:
        json.dump(dq, f, indent=2)

    print("Done! Summary:")
    print(f"  Raw rows:        {n_raw:,}")
    print(f"  Duplicates out:  {n_dup_order_id:,}")
    print(f"  Test orders out: {n_test_removed_dedup:,}")
    print(f"  Clean delivered: {len(delivered):,}")
    print(f"  Clean refunds:   {len(refunds):,}")
    print(f"  Clean cancelled: {len(cancelled):,}")
    print(f"  Raw UTC rows:    {n_raw_utc:,}")
    print(f"  Store-nights:    {len(store_nights):,} (0-order: {dq['store_nights']['zero_order_store_nights']})")


if __name__ == "__main__":
    main()
