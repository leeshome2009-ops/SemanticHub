def query(db):
    sql = """SELECT region, AVG(pay_amount) AS avg_paid
             FROM dwd.payment WHERE pay_status='SUCCESS'
             GROUP BY region"""
    return db.execute(sql)
