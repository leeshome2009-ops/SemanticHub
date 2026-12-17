package cn.semantichub.runtime;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.time.LocalDate;
import java.util.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.io.ClassPathResource;
import org.springframework.core.io.FileSystemResource;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;
import org.springframework.web.server.ResponseStatusException;

/** One signed-off vocabulary per process. Only code-defined operations can compile. */
@Component
final class Trade {
  static final LocalDate FROM = LocalDate.parse("2025-03-02");
  static final LocalDate UNTIL = LocalDate.parse("2025-03-11");
  static final LocalDate LAST_WEEK = LocalDate.parse("2025-03-03");
  static final String CHANNEL = "trade.channel";
  static final String REGION = "trade.region";
  static final String NET = "trade.net_flow@3.0.0";
  static final String PAID = "trade.paid_amount@2.0.0";

  enum Op {
    SUM_PAID("CNY"),
    ORDERS("笔"),
    BUYERS("人"),
    PER_ORDER("CNY/order"),
    REFUNDS("CNY"),
    NET_FLOW("CNY");
    final String unit;

    Op(String unit) {
      this.unit = unit;
    }
  }

  record Reference(String source, String revision, String section) {}

  record Metric(
      String id,
      String name,
      String unit,
      String definition,
      Op op,
      List<String> aliases,
      List<String> dimensions,
      Reference reference) {}

  record Dimension(String id, String name, Map<String, List<String>> memberAliases) {}

  record Release(String release, List<Metric> metrics, List<Dimension> dimensions) {}

  record SemQL(
      String metric,
      LocalDate start,
      LocalDate endExclusive,
      List<String> groupBy,
      Map<String, List<String>> filters) {
    SemQL {
      if (filters == null) filters = Map.of();
    }

    SemQL(String metric, LocalDate start, LocalDate endExclusive, List<String> groupBy) {
      this(metric, start, endExclusive, groupBy, Map.of());
    }

    boolean uses(String dimension) {
      return groupBy.contains(dimension) || filters.containsKey(dimension);
    }
  }

  final Release catalog;
  final String fingerprint;

  Trade(ObjectMapper json, @Value("${hub.v2.catalog:}") String file) throws IOException {
    var resource =
        file.isBlank() ? new ClassPathResource("trade.json") : new FileSystemResource(file);
    try (var stream = resource.getInputStream()) {
      byte[] raw = stream.readNBytes(512001);
      require(raw.length <= 512000);
      catalog = json.readValue(raw, Release.class);
      fingerprint = RuntimeApi.digest(json.writeValueAsString(catalog));
    }
    validate(catalog);
  }

  private static void require(boolean valid) {
    if (!valid) throw new IllegalArgumentException("Invalid semantic release");
  }

  static void validate(Release c) {
    require(c.release().matches("[a-zA-Z0-9._-]{1,60}") && c.metrics().size() <= 100);
    var ids = new HashSet<String>();
    var names = new HashSet<String>();
    var dimensions = new HashSet<String>();
    for (var d : c.dimensions()) {
      require(dimensions.add(d.id()) && !d.name().isBlank() && d.memberAliases().size() <= 100);
      for (var entry : d.memberAliases().entrySet()) {
        require(entry.getKey().matches("[A-Za-z0-9_]{1,40}"));
        require(entry.getValue().stream().allMatch(s -> !s.isBlank() && s.length() <= 40));
      }
    }
    require(dimensions.equals(Set.of(CHANNEL, REGION)));
    for (var m : c.metrics()) {
      require(ids.add(m.id()) && m.id().matches("trade[.][a-z_0-9]+@[0-9]+[.][0-9]+[.][0-9]+"));
      require(!m.name().isBlank() && m.unit().equals(m.op().unit) && !m.definition().isBlank());
      require(
          !m.reference().source().isBlank()
              && !m.reference().revision().isBlank()
              && !m.reference().section().isBlank());
      require(
          dimensions.containsAll(m.dimensions())
              && Set.copyOf(m.dimensions()).size() == m.dimensions().size());
      if (m.op() == Op.NET_FLOW || m.op() == Op.REFUNDS) require(m.dimensions().isEmpty());
      if (NET.equals(m.id())) require(m.op() == Op.NET_FLOW);
      if (PAID.equals(m.id())) require(m.op() == Op.SUM_PAID);
      require(m.aliases().contains(m.name()));
      for (String alias : m.aliases())
        require(
            !alias.isBlank()
                && alias.length() <= 80
                && alias.equals(normalize(alias))
                && names.add(alias));
    }
    require(ids.containsAll(List.of(PAID, NET)));
  }

  static String normalize(String s) {
    return s.toLowerCase(Locale.ROOT).replaceAll("[\\s　]+", "");
  }

  Metric metric(String id) {
    return catalog.metrics().stream()
        .filter(m -> m.id().equals(id))
        .findFirst()
        .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
  }

  Dimension dimension(String id) {
    return catalog.dimensions().stream().filter(d -> d.id().equals(id)).findFirst().orElseThrow();
  }

  String rejection(SemQL q) {
    Metric m = metric(q.metric());
    if (q.start() == null
        || q.endExclusive() == null
        || q.groupBy() == null
        || !q.start().isBefore(q.endExclusive())) return "invalid_semql";
    if (q.start().isBefore(FROM) || q.endExclusive().isAfter(UNTIL)) return "data_not_ready";
    if (q.groupBy().size() > 2
        || new HashSet<>(q.groupBy()).size() != q.groupBy().size()
        || !m.dimensions().containsAll(q.groupBy())
        || !m.dimensions().containsAll(q.filters().keySet())) return "unsupported";
    for (var v : q.filters().values())
      if (v == null
          || v.isEmpty()
          || v.size() > 20
          || v.stream().anyMatch(x -> x == null || x.isBlank() || x.length() > 40)
          || new HashSet<>(v).size() != v.size()) return "invalid_semql";
    return null;
  }
}
