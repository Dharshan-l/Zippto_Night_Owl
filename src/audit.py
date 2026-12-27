import os
import pandas as pd
import numpy as np

DATA_DIR = r"C:\Users\HP\.gemini\antigravity\scratch\zippto_night_owl\data"

orders = pd.read_csv(os.path.join(DATA_DIR, "orders.csv"))
cust = pd.read_csv(os.path.join(DATA_DIR, "customers.csv"))
exp = pd.read_csv(os.path.join(DATA_DIR, "experiment_assignment.csv"))
riders = pd.read_csv(os.path.join(DATA_DIR, "riders.csv"))
stores = pd.read_csv(os.path.join(DATA_DIR, "stores.csv"))

is_utc = orders["source_system"] == "legacy_pos"
orders["created_at_ist"] = pd.NaT
orders.loc[is_utc, "created_at_ist"] = (
    pd.to_datetime(orders.loc[is_utc, "created_at"], utc=True) + pd.Timedelta(hours=5, minutes=30)
).dt.tz_localize(None)
orders.loc[~is_utc, "created_at_ist"] = pd.to_datetime(orders.loc[~is_utc, "created_at"])

city_map = {
    "bengaluru": "Bengaluru", "bangalore": "Bengaluru", "blr": "Bengaluru",
    "mumbai": "Mumbai", "bombay": "Mumbai",
    "gurugram": "Gurugram", "gurgaon": "Gurugram",
    "hyderabad": "Hyderabad", "hyd": "Hyderabad",
}
orders["city_clean"] = orders["city"].str.strip().str.lower().map(city_map)
print("Unmapped cities after strip+lower:", orders["city_clean"].isna().sum())

# City non-standard count
std_cities = {"Bengaluru", "Mumbai", "Gurugram", "Hyderabad"}
print("Raw rows with non-standard city spelling:", (~orders["city"].isin(std_cities)).sum())

# Duplicates check
biz_cols = [
    "order_id", "customer_id", "store_id", "rider_id", "city_clean",
    "created_at_ist", "status", "gmv", "discount", "delivery_fee",
    "promo_code", "promised_minutes", "delivered_minutes", "is_test"
]
print("Total raw rows:", len(orders))
print("Total dupes on order_id:", orders.duplicated("order_id").sum())
print("Total dupes on ALL biz_cols:", orders.duplicated(biz_cols).sum())
print("Exact raw dupes (all 15 cols):", orders.duplicated().sum())

# Breakdown of dupes
d = orders[orders.duplicated("order_id", keep=False)]
print("Duplicate groups count:", d["order_id"].nunique())
print("Group size distribution:", d.groupby("order_id").size().value_counts().to_dict())
same_src = (d.groupby("order_id")["source_system"].nunique() == 1).sum()
diff_src = (d.groupby("order_id")["source_system"].nunique() > 1).sum()
print(f"Duplicate groups same source_system: {same_src}, diff source_system: {diff_src}")

# Clean
dedup = orders.drop_duplicates("order_id", keep="first").copy()
clean = dedup[~dedup["is_test"]].copy()
deliv = clean[clean["status"] == "DELIVERED"].copy()
deliv["hour"] = deliv["created_at_ist"].dt.hour
deliv["date"] = deliv["created_at_ist"].dt.date
deliv["is_night"] = deliv["hour"] < 4
deliv["since_launch"] = deliv["created_at_ist"] >= pd.Timestamp("2026-09-28 00:00:00")

print("\n--- CLEANING FUNNEL ---")
print("Raw rows:", len(orders))
print("After dedup (order_id):", len(dedup), f"(removed {len(orders)-len(dedup)})")
print("After removing test orders:", len(clean), f"(removed {len(dedup)-len(clean)})")
print("By status in clean:", clean["status"].value_counts().to_dict())

print("\n--- RAW UTC COUNT BREAKDOWN ---")
print("Raw rows legacy_pos (UTC):", (orders["source_system"] == "legacy_pos").sum())
print("Raw rows ending in Z:", orders["created_at"].str.endswith("Z").sum())
print("Clean rows legacy_pos (UTC):", (clean["source_system"] == "legacy_pos").sum())
print("Clean delivered rows legacy_pos (UTC):", (deliv["source_system"] == "legacy_pos").sum())

print("\n--- DAY ORDER DATES ---")
day_dates = sorted(deliv[~deliv["is_night"]]["date"].unique())
print(f"Count: {len(day_dates)}, min={day_dates[0]}, max={day_dates[-1]}")

print("\n--- NIGHT ORDER DATES ---")
night_dates = sorted(deliv[deliv["is_night"]]["date"].unique())
print(f"Count: {len(night_dates)}, min={night_dates[0]}, max={night_dates[-1]}")
print("First 5 night dates counts:", {str(k): v for k, v in deliv[deliv["is_night"]].groupby("date").size().head(5).items()})
print("Last 5 night dates counts:", {str(k): v for k, v in deliv[deliv["is_night"]].groupby("date").size().tail(5).items()})

print("\n--- NIGHT ORDERS ON 2026-09-28 vs 2026-11-23 ---")
print("2026-09-27 night orders:", len(deliv[(deliv["date"].astype(str) == "2026-09-27") & deliv["is_night"]]))
print("2026-09-28 night orders:", len(deliv[(deliv["date"].astype(str) == "2026-09-28") & deliv["is_night"]]))
print("2026-11-22 night orders:", len(deliv[(deliv["date"].astype(str) == "2026-11-22") & deliv["is_night"]]))
print("2026-11-23 night orders:", len(deliv[(deliv["date"].astype(str) == "2026-11-23") & deliv["is_night"]]))

# Check all store-nights!
ns_stores = stores[stores["night_enabled"]]["store_id"].tolist()
all_idx = pd.MultiIndex.from_product([ns_stores, night_dates], names=["store_id", "date"])
counts = deliv[deliv["is_night"]].groupby(["store_id", "date"]).size().reindex(all_idx, fill_value=0)
print(f"\nTotal store-nights ({len(ns_stores)} stores x {len(night_dates)} nights = {len(counts)}):")
print("Store-nights with 0 orders:", (counts == 0).sum())
print("Distribution of orders per store-night:", counts.describe().to_dict())
cs = counts.reset_index(name="n").merge(stores, on="store_id")
print("Mean orders per store-night by city:")
print(cs.groupby("city")["n"].agg(["count", "sum", "mean", "min", "max"]).to_string())

print("\n--- CHECK 2026-09-28 to 2026-11-22 (56 nights) ---")
all_56 = pd.date_range("2026-09-28", "2026-11-22", freq="D").date
print("2026-09-28..2026-11-22 has", len(all_56), "nights;", len(ns_stores) * len(all_56), "store-nights")
print("2026-09-29..2026-11-23 has", len(night_dates), "nights;", len(ns_stores) * len(night_dates), "store-nights")
print("Notice: 56 nights! Launch day 2026-09-28 operational day starts 06:00 and its night is 2026-09-29 00:00-04:00!")

print("\n--- MAX IST DATE BY STATUS ---")
for st in ["DELIVERED", "CANCELLED", "REFUNDED"]:
    sub = clean[clean["status"] == st]
    print(st, "min:", sub["created_at_ist"].min(), "max:", sub["created_at_ist"].max(), "count:", len(sub))

print("\n--- ON-TIME & DELIVERY TIME ---")
for (sl, nt), g in deliv.groupby(["since_launch", "is_night"]):
    print(
        f"since_launch={sl}, is_night={nt}: n={len(g)}, "
        f"on_time(<=)={(g['delivered_minutes']<=g['promised_minutes']).mean()*100:.4f}%, "
        f"on_time(<)={(g['delivered_minutes']<g['promised_minutes']).mean()*100:.4f}%, "
        f"mean_prom={g['promised_minutes'].mean():.3f}, mean_del={g['delivered_minutes'].mean():.3f}"
    )

print("\n--- CHECK REFUNDS ON NIGHT vs DAY (SINCE LAUNCH) ---")
ref = clean[clean["status"] == "REFUNDED"].copy()
ref["base_order_id"] = ref["order_id"].str.replace("-R$", "", regex=True)
rm = deliv[["order_id", "gmv", "discount", "delivery_fee", "city_clean", "hour", "is_night", "since_launch", "created_at_ist"]].merge(
    ref[["base_order_id", "gmv"]].rename(columns={"base_order_id": "order_id", "gmv": "refund_gmv"}),
    on="order_id", how="left"
)
rm["refund_gmv"] = rm["refund_gmv"].fillna(0.0)
rm["has_refund"] = rm["refund_gmv"] < 0
for (sl, nt), g in rm.groupby(["since_launch", "is_night"]):
    gmv_tot = g["gmv"].sum()
    ref_tot = -g["refund_gmv"].sum()
    print(f"since_launch={sl}, is_night={nt}: orders={len(g)}, ref_orders={g['has_refund'].sum()} ({g['has_refund'].mean()*100:.2f}%), GMV={gmv_tot:,.2f}, Refund={ref_tot:,.2f}, Refund%={ref_tot/gmv_tot*100:.4f}%")

print("\n--- CHECK DISCOUNT FORMULA BY PROMO CODE ---")
for pc, g in deliv.groupby("promo_code", dropna=False):
    pct = (g["discount"] / g["gmv"] * 100).describe()
    print(f"promo={pc}: n={len(g)}, discount min={g['discount'].min()}, max={g['discount'].max()}, mean={g['discount'].mean():.2f}, pct_gmv median={pct['50%']:.2f}%")
print("Promo == NaN but discount > 0:", ((deliv["promo_code"].isna()) & (deliv["discount"] > 0)).sum())
print("Promo != NaN but discount == 0:", ((deliv["promo_code"].notna()) & (deliv["discount"] == 0)).sum())

print("\n--- CHECK DUPLICATE IMPACT ON NIGHT COUNT & CITY ---")
raw_dedup_check = orders.drop_duplicates("order_id", keep="first")
print("Raw rows with is_test=True and status=DELIVERED:", ((orders["is_test"]) & (orders["status"]=="DELIVERED")).sum())
print("Dedup rows with is_test=True and status=DELIVERED:", ((raw_dedup_check["is_test"]) & (raw_dedup_check["status"]=="DELIVERED")).sum())
print("Check orders with is_test=True date range:", orders[orders["is_test"]]["created_at_ist"].min(), "to", orders[orders["is_test"]]["created_at_ist"].max())
