package cn.semantichub.runtime;

import static cn.semantichub.runtime.Trade.*;

import java.util.*;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Component;

@Component
class Compiler {
  private final NamedParameterJdbcTemplate db;

  Compiler(NamedParameterJdbcTemplate db) {
    this.db = db;
  }

  record Plan(String sql, Map<String, Object> parameters) {}

  /** Only enum-controlled fragments enter SQL. All query and policy values are bound. */
  Plan compile(SemQL query, Caller caller) {
    if (rejection(query) != null || caller.channels().isEmpty())
      throw new IllegalArgumentException("Unbound or unauthorized intent");
    var args =
        Map.<String, Object>of(
            "start",
            query.start().atStartOfDay(),
            "until",
            query.endExclusive().atStartOfDay(),
            "allowed",
            caller.channels(),
            "state",
            "SUCCESS");
    String filter = " WHERE state = :state AND channel IN (:allowed) AND ";
    String payment = " FROM payment" + filter + "paid_at >= :start AND paid_at < :until";
    String refund = " FROM refund" + filter + "refunded_at >= :start AND refunded_at < :until";
    String total = "COALESCE(SUM(amount),0)";
    var op = metric(query.metric()).op();
    if (op == Op.NET_FLOW) {
      // Period totals over disjoint events. Never join payment rows to refund rows.
      String sql =
          "SELECT paid - refunded AS amount_value, paid, refunded FROM "
              + "(SELECT "
              + total
              + " AS paid"
              + payment
              + ") p CROSS JOIN "
              + "(SELECT "
              + total
              + " AS refunded"
              + refund
              + ") r";
      return new Plan(sql, args);
    }
    String measure =
        switch (op) {
          case ORDERS -> "COUNT(DISTINCT order_id)";
          case BUYERS -> "COUNT(DISTINCT buyer)";
          case PER_ORDER -> "ROUND(SUM(amount) / NULLIF(COUNT(DISTINCT order_id), 0), 2)";
          case SUM_PAID, REFUNDS -> total;
          case NET_FLOW -> throw new IllegalStateException();
        };
    boolean grouped = !query.groupBy().isEmpty();
    return new Plan(
        "SELECT "
            + (grouped ? "channel, " : "")
            + measure
            + " AS amount_value"
            + (op == Op.REFUNDS ? refund : payment)
            + (grouped ? " GROUP BY channel ORDER BY channel" : ""),
        args);
  }

  List<Map<String, Object>> execute(Plan plan, SemQL q) {
    var op = metric(q.metric()).op();
    return db.query(
        plan.sql(),
        plan.parameters(),
        (r, n) -> {
          var row = new LinkedHashMap<String, Object>();
          if (!q.groupBy().isEmpty()) row.put("channel", r.getString("channel"));
          var value = r.getBigDecimal("amount_value");
          int scale = op == Op.BUYERS || op == Op.ORDERS ? 0 : 2;
          row.put("value", value == null ? null : value.setScale(scale).toPlainString());
          if (op == Op.NET_FLOW)
            row.put(
                "evidence",
                Map.of(
                    "paid", r.getBigDecimal("paid").setScale(2).toPlainString(),
                    "refunded", r.getBigDecimal("refunded").setScale(2).toPlainString()));
          return row;
        });
  }
}
