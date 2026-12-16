-- Mirrors docs/verification/trade.sql. Synthetic local timestamps in Asia/Shanghai.
INSERT INTO actors VALUES ('trade-demo'), ('app-demo');
INSERT INTO payment VALUES
 ('A','u1','App','2025-03-03 00:00:00',100,'SUCCESS'),
 ('B','u1','Web','2025-03-04 10:00:00', 60,'SUCCESS'),
 ('C','u2','Web','2025-03-02 12:00:00', 80,'SUCCESS'),
 ('D','u3','App','2025-03-05 16:00:00', 25,'FAILED'),
 ('E','u4','App','2025-03-10 00:00:00', 40,'SUCCESS');
INSERT INTO refund VALUES
 ('r1','A','App','2025-03-03 09:00:00', 10,'SUCCESS'),
 ('r2','A','App','2025-03-03 10:00:00', 20,'SUCCESS'),
 ('r3','B','Web','2025-03-10 12:00:00', 15,'SUCCESS'),
 ('r4','C','Web','2025-03-06 09:00:00',  5,'SUCCESS'),
 ('r5','A','App','2025-03-04 12:00:00',  7,'FAILED');
