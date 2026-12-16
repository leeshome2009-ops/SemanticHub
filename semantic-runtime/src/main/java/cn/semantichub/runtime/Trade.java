package cn.semantichub.runtime;

import java.time.LocalDate;
import java.util.*;
import org.springframework.http.HttpStatus;
import org.springframework.web.server.ResponseStatusException;

/** Immutable, hand-reviewed bindings for the synthetic release only. */
final class Trade {
  static final String RELEASE = "trade-r17";
  static final LocalDate FROM = LocalDate.parse("2025-03-02");
  static final LocalDate UNTIL = LocalDate.parse("2025-03-11");
  static final LocalDate LAST_WEEK = LocalDate.parse("2025-03-03");
  static final String CHANNEL = "trade.channel";
  static final String NET = "trade.net_flow@3.0.0";
  static final String PAID = "trade.paid_amount@2.0.0";

  enum Op {
    SUM_PAID,
    ORDERS,
    BUYERS,
    PER_ORDER,
    REFUNDS,
    NET_FLOW
  }

  record Metric(
      String id,
      String name,
      String unit,
      String definition,
      Op op,
      List<String> aliases,
      List<String> dimensions) {}

  record SemQL(String metric, LocalDate start, LocalDate endExclusive, List<String> groupBy) {}

  static final List<Metric> METRICS =
      List.of(
          new Metric(
              PAID,
              "支付金额",
              "CNY",
              "按支付成功日汇总实付金额，不冲减后续退款。",
              Op.SUM_PAID,
              List.of("gmv", "成交额", "支付金额"),
              List.of(CHANNEL)),
          new Metric(
              "trade.refund_amount@1.2.0",
              "退款金额",
              "CNY",
              "按成功退款发生日汇总。",
              Op.REFUNDS,
              List.of("退款金额", "成功退款额"),
              List.of()),
          new Metric(
              "trade.paid_orders@1.0.0",
              "支付订单数",
              "笔",
              "整段期间的成功支付订单去重。",
              Op.ORDERS,
              List.of("支付订单数", "支付单量"),
              List.of(CHANNEL)),
          new Metric(
              "trade.buyers@1.0.0",
              "支付人数",
              "人",
              "整段期间的成功支付买家去重，跨组不可相加。",
              Op.BUYERS,
              List.of("支付人数", "支付用户数", "购买人数"),
              List.of(CHANNEL)),
          new Metric(
              "trade.per_order@1.0.0",
              "每单支付金额",
              "CNY/order",
              "实付总额除以去重订单数，分母为零时为空。",
              Op.PER_ORDER,
              List.of("每单支付金额", "单均支付金额"),
              List.of(CHANNEL)),
          new Metric(
              NET,
              "发生期净额",
              "CNY",
              "期间支付成功金额减同一期间成功退款，含以前支付订单的退款。",
              Op.NET_FLOW,
              List.of("发生期净额", "净支付金额"),
              List.of()));

  static Metric metric(String id) {
    return METRICS.stream()
        .filter(m -> m.id().equals(id))
        .findFirst()
        .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
  }

  static String rejection(SemQL q) {
    Metric m = metric(q.metric());
    if (q.start() == null
        || q.endExclusive() == null
        || q.groupBy() == null
        || !q.start().isBefore(q.endExclusive())) return "invalid_semql";
    if (q.start().isBefore(FROM) || q.endExclusive().isAfter(UNTIL)) return "data_not_ready";
    if (!q.groupBy().isEmpty() && !m.dimensions().equals(q.groupBy())) return "unsupported";
    return null;
  }
}
