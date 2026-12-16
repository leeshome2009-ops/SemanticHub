-- 合成的对账基准，SQLite，金额为整数元，时间均为上海本地时间。
-- 本周 [2025-03-03, 2025-03-10)，辅助观察截止 2025-03-11 零点。
-- 固定假设为每笔成功订单一行，无需处理多次成功扣款。
WITH
payment(order_id, user_id, channel, pay_time, pay_amount, pay_status) AS (
  VALUES ('A','u1','App','2025-03-03 00:00:00',100,'SUCCESS'),
         ('B','u1','Web','2025-03-04 10:00:00', 60,'SUCCESS'),
         ('C','u2','Web','2025-03-02 12:00:00', 80,'SUCCESS'),
         ('D','u3','App','2025-03-05 16:00:00', 25,'FAILED'),
         ('E','u4','App','2025-03-10 00:00:00', 40,'SUCCESS')
),
refund(refund_id, order_id, refund_time, refund_amount, status) AS (
  VALUES ('r1','A','2025-03-03 09:00:00', 10,'SUCCESS'),
         ('r2','A','2025-03-03 10:00:00', 20,'SUCCESS'),
         ('r3','B','2025-03-10 12:00:00', 15,'SUCCESS'),
         ('r4','C','2025-03-06 09:00:00',  5,'SUCCESS'),
         ('r5','A','2025-03-04 12:00:00',  7,'FAILED')
),
paid AS (
  SELECT * FROM payment WHERE pay_status='SUCCESS'
    AND pay_time >= '2025-03-03' AND pay_time < '2025-03-10'
),
returned AS (
  SELECT * FROM refund WHERE status='SUCCESS'
    AND refund_time >= '2025-03-03' AND refund_time < '2025-03-10'
),
cohort AS (
  SELECT order_id, SUM(refund_amount) AS to_observation,
         SUM(CASE WHEN refund_time < '2025-03-10' THEN refund_amount ELSE 0 END) AS to_week_end
  FROM refund WHERE status='SUCCESS' AND refund_time < '2025-03-11'
  GROUP BY order_id
),
daily AS (
  SELECT substr(pay_time,1,10) AS dt, pay_amount AS amount FROM paid
  UNION ALL
  SELECT substr(refund_time,1,10), -refund_amount FROM returned
),
checks(name, expected, actual) AS (
  SELECT 'gross', 160, SUM(pay_amount) FROM paid
  UNION ALL SELECT 'refund_flow', 35, SUM(refund_amount) FROM returned
  UNION ALL SELECT 'net_flow', 125, SUM(amount) FROM daily
  UNION ALL SELECT 'refund_only_day', -5, SUM(amount) FROM daily WHERE dt='2025-03-06'
  UNION ALL SELECT 'net_cohort_week_end', 130,
    SUM(p.pay_amount - coalesce(c.to_week_end,0)) FROM paid p LEFT JOIN cohort c USING(order_id)
  UNION ALL SELECT 'net_cohort_observed', 115,
    SUM(p.pay_amount - coalesce(c.to_observation,0)) FROM paid p LEFT JOIN cohort c USING(order_id)
  UNION ALL SELECT 'distinct_buyers', 1, COUNT(DISTINCT user_id) FROM paid
  UNION ALL SELECT 'per_buyer', 160, SUM(pay_amount)*1.0/NULLIF(COUNT(DISTINCT user_id),0) FROM paid
  UNION ALL SELECT 'per_order', 80, SUM(pay_amount)*1.0/NULLIF(COUNT(DISTINCT order_id),0) FROM paid
  UNION ALL SELECT 'empty_order_avg', NULL, SUM(pay_amount)*1.0/NULLIF(COUNT(DISTINCT order_id),0)
    FROM paid WHERE channel='other'
  -- 两个负对照，实际产品不应采用下面的算法
  UNION ALL SELECT 'wrong_raw_join_gross', 260, SUM(p.pay_amount)
    FROM paid p LEFT JOIN returned r USING(order_id)
  UNION ALL SELECT 'wrong_sum_daily_buyers', 2, SUM(n)
    FROM (SELECT COUNT(DISTINCT user_id) n FROM paid GROUP BY substr(pay_time,1,10))
)
SELECT name, expected, actual FROM checks ORDER BY name;
