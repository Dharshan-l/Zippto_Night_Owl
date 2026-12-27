-- ============================================================================
-- Zippto Night Owl: M3 (All 12 Business Questions) + M2 (Unit Economics)
-- Dialect: SQLite 3 (executed directly against data_clean/zippto.db)
-- Definitions:
--   Night        = 00:00 to 04:00 IST (hour_ist IN (0,1,2,3))
--   Day          = All other hours (04:00 to 23:59 IST)
--   Since launch = created_at_ist >= '2026-09-28 00:00:00' (Weeks 9-16)
--   Refunds      = Separate negative rows with status='REFUNDED', linked by order_id - '-R'
-- ============================================================================

-- Q1: Total Delivered Orders (All 16 Weeks)
-- How many delivered orders are there after cleaning (all 16 weeks)?
SELECT COUNT(*) AS delivered_orders
FROM delivered_orders;

-- Q2: Net GMV by City Since Launch (Ranked)
-- What is the net GMV (GMV minus refunds) by city since launch? Rank the cities.
WITH del AS (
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
ORDER BY city_rank;

-- Q3: Night Order Share Since Launch (%)
-- What share of orders since launch are night orders (%)?
SELECT
    SUM(CASE WHEN is_night = 1 THEN 1 ELSE 0 END) AS night_orders,
    COUNT(*) AS total_orders_since_launch,
    ROUND(100.0 * SUM(CASE WHEN is_night = 1 THEN 1 ELSE 0 END) / COUNT(*), 4) AS night_share_pct
FROM delivered_orders
WHERE since_launch = 1;

-- Q4: Average Order Value (GMV) - Night vs Day
-- What is the average order value (GMV) of night orders and of day orders since launch?
SELECT
    period,
    COUNT(*) AS orders,
    ROUND(SUM(gmv), 2) AS total_gmv_inr,
    ROUND(AVG(gmv), 2) AS aov_gmv_inr
FROM delivered_orders
WHERE since_launch = 1
GROUP BY period
ORDER BY period DESC;

-- Q5: On-Time Delivery % - Night vs Day
-- What is the on-time % (delivered within the promised minutes) for night and for day orders since launch?
SELECT
    period,
    COUNT(*) AS orders,
    SUM(CASE WHEN delivered_minutes <= promised_minutes THEN 1 ELSE 0 END) AS on_time_orders,
    ROUND(100.0 * AVG(CASE WHEN delivered_minutes <= promised_minutes THEN 1.0 ELSE 0.0 END), 2) AS on_time_pct,
    ROUND(AVG(promised_minutes), 2) AS avg_promised_min,
    ROUND(AVG(delivered_minutes), 2) AS avg_delivered_min
FROM delivered_orders
WHERE since_launch = 1
GROUP BY period
ORDER BY period DESC;

-- Q6: Contribution Margin per Order - Night vs Day
-- What is the contribution margin per order for night and for day orders since launch (net revenue after discounts, minus rider cost, packaging and night store cost, including store-nights with no orders)?
WITH all_nights AS (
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
ORDER BY p.is_night DESC;

-- Q7: City with Most Negative Night CM per Order
-- Which city has the most negative contribution margin per night order?
WITH all_nights AS (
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
ORDER BY cm_per_night_order_inr ASC;

-- Q8: Night Repeat Rate (%)
-- What is the night repeat rate: of customers with at least one night order since launch, what % placed 2 or more?
WITH cust_night AS (
    SELECT customer_id, COUNT(*) AS night_orders
    FROM delivered_orders
    WHERE since_launch = 1 AND is_night = 1
    GROUP BY customer_id
)
SELECT
    COUNT(*) AS night_customers,
    SUM(CASE WHEN night_orders >= 2 THEN 1 ELSE 0 END) AS repeat_customers,
    ROUND(100.0 * SUM(CASE WHEN night_orders >= 2 THEN 1 ELSE 0 END) / COUNT(*), 2) AS night_repeat_rate_pct
FROM cust_night;

-- Q9: Refund Rate (Refunded GMV % of GMV) - Night vs Day
-- What is the refund rate (refunded GMV as % of GMV) for night and for day orders since launch?
WITH ref_by_order AS (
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
ORDER BY d.is_night DESC;

-- Q10: Duplicate Order Rows Removed
-- How many duplicate order rows did you remove?
SELECT
    COUNT(*) AS raw_rows,
    COUNT(DISTINCT order_id) AS unique_order_ids,
    COUNT(*) - COUNT(DISTINCT order_id) AS duplicate_rows_removed
FROM raw_orders;

-- Q11: Raw Rows Stamped in UTC
-- How many raw rows have timestamps stamped in UTC?
SELECT
    COUNT(*) AS raw_utc_rows,
    COUNT(*) * 100.0 / (SELECT COUNT(*) FROM raw_orders) AS pct_of_raw
FROM raw_orders
WHERE source_system = 'legacy_pos' AND created_at LIKE '%Z';

-- Q12: Free-Delivery Experiment: Night Orders per Assigned User & Lift %
-- Experiment: how many night orders per assigned user did the free-delivery group and the control group place since launch, and what is the % lift?
WITH night_per_cust AS (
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
ORDER BY g.experiment_group DESC;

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
