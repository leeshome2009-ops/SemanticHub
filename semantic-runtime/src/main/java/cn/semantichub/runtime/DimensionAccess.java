package cn.semantichub.runtime;

import static cn.semantichub.runtime.Trade.*;

import java.util.*;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Component;

/** Certified paths. Discovery, validation and execution share the same scope and time predicate. */
@Component
class DimensionAccess {
  static final String AS_OF =
      "d.store_id=p.store_id AND p.paid_at>=d.valid_from AND p.paid_at<d.valid_until";
  static final String JOIN = " JOIN dim_store d ON " + AS_OF;
  static final String SCOPE =
      " WHERE p.state=:state AND p.channel IN (:allowed) AND p.paid_at>=:start AND"
          + " p.paid_at<:until";
  static final int LIMIT = 100;

  record Member(String code, String name, List<String> aliases) {}

  record Vocabulary(String status, List<Member> members) {}

  record Path(
      String dimension,
      String source,
      String relation,
      String target,
      String cardinality,
      String effectiveAt) {}

  record Match(String status, Map<String, List<String>> filters, List<Member> candidates) {}

  private final Trade trade;
  private final NamedParameterJdbcTemplate db;

  DimensionAccess(Trade trade, NamedParameterJdbcTemplate db) {
    this.trade = trade;
    this.db = db;
  }

  static Map<String, Object> parameters(SemQL query, Caller caller) {
    var args = new HashMap<String, Object>();
    args.put("start", query.start().atStartOfDay());
    args.put("until", query.endExclusive().atStartOfDay());
    args.put("allowed", caller.channels());
    args.put("state", "SUCCESS");
    return args;
  }

  static Path path(String id) {
    return switch (id) {
      case CHANNEL -> new Path(CHANNEL, "支付", "销售渠道", "渠道", "单值", "支付成功时");
      case REGION -> new Path(REGION, "支付", "归属门店所在大区", "经营大区", "多对一", "按支付成功时刻匹配门店有效期，左闭右开");
      default -> throw new IllegalArgumentException("Uncertified relation");
    };
  }

  private boolean integrity(Map<String, Object> args) {
    // Check exactly one match per event before any aggregate, including groups filtered out later.
    return db.queryForList(
            "SELECT 1 FROM payment p"
                + SCOPE
                + " AND (SELECT COUNT(*) FROM dim_store d WHERE "
                + AS_OF
                + ")<>1 LIMIT 1",
            args,
            Integer.class)
        .isEmpty();
  }

  Vocabulary values(String id, SemQL q, Caller caller) {
    var args = parameters(q, caller);
    if (REGION.equals(id) && !integrity(args)) return new Vocabulary("invalid_mapping", List.of());
    String sql =
        switch (id) {
          case CHANNEL -> "SELECT DISTINCT p.channel,p.channel FROM payment p" + SCOPE;
          case REGION ->
              "SELECT DISTINCT d.region_code,d.region_name FROM payment p" + JOIN + SCOPE;
          default -> throw new IllegalArgumentException("Unknown dimension");
        };
    var aliases = trade.dimension(id).memberAliases();
    var entries =
        db.query(
            sql + " ORDER BY 1 LIMIT 101",
            args,
            (rs, n) ->
                new Member(
                    rs.getString(1),
                    rs.getString(2),
                    aliases.getOrDefault(rs.getString(1), List.of())));
    if (entries.size() > LIMIT) return new Vocabulary("cardinality_limit", List.of());
    if (entries.stream().map(Member::code).distinct().count() != entries.size()
        || entries.stream().anyMatch(x -> x.code().isBlank() || x.name().isBlank()))
      return new Vocabulary("invalid_mapping", List.of());
    return new Vocabulary(null, entries);
  }

  record Check(String error, Map<String, List<Member>> selected) {}

  Check check(SemQL q, Caller caller) {
    String error = trade.rejection(q);
    if (error != null) return new Check(error, Map.of());
    var selected = new TreeMap<String, List<Member>>();
    for (String id : trade.metric(q.metric()).dimensions()) {
      if (!q.uses(id)) continue;
      var vocab = values(id, q, caller);
      if (vocab.status() != null) return new Check(vocab.status(), Map.of());
      if (q.filters().containsKey(id)) {
        var wanted = q.filters().get(id);
        var found = vocab.members().stream().filter(m -> wanted.contains(m.code())).toList();
        if (found.size() != wanted.size()) return new Check("unresolved_member", Map.of());
        selected.put(id, found);
      }
    }
    return new Check(null, selected);
  }

  // Resolve only exact, complete member phrases from the release. Never strip unknown conditions.
  Match parse(Metric m, String phrase, SemQL q, Caller actor) {
    var filters = new LinkedHashMap<String, List<String>>();
    while (!phrase.isEmpty()) {
      var matches = new TreeMap<String, Set<String>>();
      int best = 0;
      for (var id : m.dimensions()) {
        for (var e : trade.dimension(id).memberAliases().entrySet()) {
          var labels = new ArrayList<>(e.getValue());
          labels.add(e.getKey());
          for (String label : labels) {
            String token = normalize(label);
            if (!phrase.startsWith(token) || token.length() < best) continue;
            if (token.length() > best) {
              matches.clear();
              best = token.length();
            }
            matches.computeIfAbsent(id, k -> new HashSet<>()).add(e.getKey());
          }
        }
      }
      if (best == 0 || matches.size() != 1 || filters.containsKey(matches.firstKey()))
        return new Match("unsupported", Map.of(), List.of());
      var id = matches.firstKey();
      var codes = matches.get(id);
      if (codes.size() > 1) {
        var vocab = values(id, q, actor);
        if (vocab.status() != null) return new Match(vocab.status(), Map.of(), List.of());
        var visible =
            vocab.members().stream().filter(x -> codes.contains(x.code())).limit(5).toList();
        return new Match(
            visible.isEmpty() ? "unresolved_member" : "needs_clarification", Map.of(), visible);
      }
      filters.put(id, List.copyOf(codes));
      phrase = phrase.substring(best).replaceFirst("^的", "");
    }
    return new Match(null, filters, List.of());
  }
}
