package cn.semantichub.runtime;

import static cn.semantichub.runtime.Trade.*;

import java.util.*;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Component;

@Component
class Compiler {
  private final NamedParameterJdbcTemplate db;

  private final Trade trade;

  Compiler(NamedParameterJdbcTemplate db, Trade trade) {
    this.trade = trade;
    this.db = db;
  }

  record Plan(String sql, Map<String, Object> parameters) {}

  /** Only enum-controlled fragments enter SQL. All query and policy values are bound. */
  Plan compile(SemQL query, Caller caller) {
    if (trade.rejection(query) != null || caller.channels().isEmpty())
      throw new IllegalArgumentException("Unbound or unauthorized intent");
    var args = DimensionAccess.parameters(query, caller);
    String payment =
        " FROM payment p"
            + (query.uses(REGION) ? DimensionAccess.JOIN : "")
            + DimensionAccess.SCOPE;
    String refund =
        " FROM refund WHERE state=:state AND channel IN (:allowed) AND refunded_at>=:start AND"
            + " refunded_at<:until";
    if (query.filters().containsKey(CHANNEL)) {
      payment += " AND p.channel IN (:wantedChannels)";
      args.put("wantedChannels", query.filters().get(CHANNEL));
    }
    if (query.filters().containsKey(REGION)) {
      payment += " AND d.region_code IN (:wantedRegions)";
      args.put("wantedRegions", query.filters().get(REGION));
    }
    String total = "COALESCE(SUM(amount),0)";
    var op = trade.metric(query.metric()).op();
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
    var groups =
        query.groupBy().stream()
            .map(
                id ->
                    switch (id) {
                      case CHANNEL -> "p.channel";
                      case REGION -> "d.region_code";
                      default -> throw new IllegalArgumentException("Unbound group");
                    })
            .toList();
    String group = String.join(", ", groups);
    return new Plan(
        "SELECT "
            + (groups.isEmpty() ? "" : group + ", ")
            + measure
            + " AS amount_value"
            + (op == Op.REFUNDS ? refund : payment)
            + (groups.isEmpty() ? "" : " GROUP BY " + group + " ORDER BY " + group),
        args);
  }

  List<Map<String, Object>> execute(Plan plan, SemQL q) {
    var op = trade.metric(q.metric()).op();
    return db.query(
        plan.sql(),
        plan.parameters(),
        (r, n) -> {
          var row = new LinkedHashMap<String, Object>();
          if (q.groupBy().contains(CHANNEL)) row.put("channel", r.getString("channel"));
          if (q.groupBy().contains(REGION)) row.put("region", r.getString("region_code"));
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
