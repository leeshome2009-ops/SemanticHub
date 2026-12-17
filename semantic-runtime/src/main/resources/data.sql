-- Mirrors docs/verification/trade.sql. Synthetic local timestamps in Asia/Shanghai.
INSERT INTO actors VALUES ('trade-demo'), ('app-demo');
INSERT INTO payment VALUES
 ('A','u1','App','2025-03-03 00:00:00',100,'SUCCESS','S1'),
 ('B','u1','Web','2025-03-04 10:00:00', 60,'SUCCESS','S2'),
 ('C','u2','Web','2025-03-02 12:00:00', 80,'SUCCESS','S1'),
 ('D','u3','App','2025-03-05 16:00:00', 25,'FAILED','S2'),
 ('E','u4','App','2025-03-10 00:00:00', 40,'SUCCESS','S1');
INSERT INTO refund VALUES
 ('r1','A','App','2025-03-03 09:00:00', 10,'SUCCESS'),
 ('r2','A','App','2025-03-03 10:00:00', 20,'SUCCESS'),
 ('r3','B','Web','2025-03-10 12:00:00', 15,'SUCCESS'),
 ('r4','C','Web','2025-03-06 09:00:00',  5,'SUCCESS'),
 ('r5','A','App','2025-03-04 12:00:00',  7,'FAILED');
INSERT INTO dim_store VALUES
 ('S1','示例一店','NORTH','华北','2024-01-01','2025-03-03'),
 ('S1','示例一店','EAST','华东','2025-03-03','2099-01-01'),
 ('S2','示例二店','SOUTH','华南','2024-01-01','2099-01-01');

-- Only the explicitly enabled demo bridge can use this synthetic source.
INSERT INTO retail.fact_sales VALUES
 ('2025-03-03 00:00:00',100,'APP','EAST'),
 ('2025-03-04 10:00:00',60,'WEB','SOUTH'),
 ('2025-03-05 11:00:00',20,'STORE','EAST'),
 ('2025-03-10 00:00:00',40,'APP','EAST');
