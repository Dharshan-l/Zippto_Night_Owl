-- ============================================================================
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
