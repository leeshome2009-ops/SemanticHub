package cn.semantichub.runtime;

import static cn.semantichub.runtime.Trade.*;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.time.*;
import java.util.*;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

@RestController
@RequestMapping("/v2")
class RuntimeApi {
  private final JdbcTemplate db;
  private final Compiler compiler;
  private final ObjectMapper json;

  private final Trade trade;
  private final DimensionAccess dimensions;

  RuntimeApi(
      JdbcTemplate db,
      Compiler compiler,
      ObjectMapper json,
      Trade trade,
      DimensionAccess dimensions) {
    this.trade = trade;
    this.dimensions = dimensions;
    this.db = db;
    this.compiler = compiler;
    this.json = json;
  }

  record Question(String question) {}

  record Choice(UUID confirmationRef, String choice) {}

  record Intent(UUID intentRef) {}

  record Run(UUID planRef) {}

  record Handle(UUID trace, String payload) {}

  private String encode(Object obj) {
    try {
      return json.writeValueAsString(obj);
    } catch (JsonProcessingException e) {
      throw new IllegalStateException(e);
    }
  }

  private SemQL decode(Handle h) {
    try {
      return json.readValue(h.payload(), SemQL.class);
    } catch (JsonProcessingException e) {
      throw new IllegalStateException(e);
    }
  }

  private UUID store(Caller actor, UUID trace, String kind, Object payload) {
    var id = UUID.randomUUID();
    db.update(
        "INSERT INTO handles VALUES (?,?,?,?,?,?)",
        id,
        actor.id(),
        kind,
        trace,
        encode(payload),
        OffsetDateTime.now(ZoneOffset.UTC).plusMinutes(15));
    return id;
  }

  private Handle read(Caller actor, UUID ref, String kind) {
    var matches =
        db.query(
            "SELECT trace,payload FROM handles WHERE actor=? AND id=? AND kind=? AND"
                + " expires>CURRENT_TIMESTAMP",
            (r, i) -> new Handle(r.getObject(1, UUID.class), r.getString(2)),
            actor.id(),
            ref,
            kind);
    if (matches.isEmpty()) throw new ResponseStatusException(HttpStatus.NOT_FOUND);
    return matches.getFirst();
  }

  private Map<String, Object> outcome(
      Caller actor, UUID trace, String phase, String status, SemQL q, String details) {
    db.update(
        "INSERT INTO audit_log(trace,actor,phase,outcome,revision,metric,details)"
            + " VALUES(?,?,?,?,?,?,?)",
        trace,
        actor.id(),
        phase,
        status,
        trade.catalog.release(),
        q == null ? null : q.metric(),
        details);
    var body = new LinkedHashMap<String, Object>();
    body.put("status", status);
    body.put("trace_id", trace);
    body.put("release", trade.catalog.release());
    body.put("release_sha256", trade.fingerprint);
    if (q != null) body.put("semql", q);
    return body;
  }

  private Map<String, Object> bind(Caller actor, UUID trace, SemQL q) {
    var checked = dimensions.check(q, actor);
    var error = checked.error();
    if (error != null) return outcome(actor, trace, "bind", error, null, null);
    var body = outcome(actor, trace, "bind", "intent_bound", q, encode(q));
    var m = trade.metric(q.metric());
    body.put(
        "context",
        Map.of(
            "definition",
            m.definition(),
            "reference",
            m.reference(),
            "paths",
            m.dimensions().stream().filter(q::uses).map(DimensionAccess::path).toList(),
            "members",
            checked.selected(),
            "next",
            "plans"));
    body.put("intent_ref", store(actor, trace, "intent", q));
    return body;
  }

  @org.springframework.scheduling.annotation.Scheduled(fixedDelay = 60000)
  @Transactional
  public void pruneDemoRecords() {
    db.update("DELETE FROM handles WHERE expires <= CURRENT_TIMESTAMP");
    db.update(
        "DELETE FROM requests WHERE NOT EXISTS (SELECT 1 FROM handles WHERE id = requests.result)");
    db.update("DELETE FROM audit_log WHERE created_at < DATEADD('HOUR', -24, CURRENT_TIMESTAMP)");
  }

  @GetMapping("/metrics")
  Map<String, Object> metrics(@RequestAttribute Caller caller) {
    return Map.of(
        "release",
        trade.catalog.release(),
        "metrics",
        trade.catalog.metrics(),
        "release_sha256",
        trade.fingerprint,
        "paths",
        trade.catalog.dimensions().stream().map(d -> DimensionAccess.path(d.id())).toList(),
        "zone",
        "Asia/Shanghai",
        "from",
        FROM,
        "until_exclusive",
        UNTIL,
        "scope",
        caller.channels(),
        "demo",
        true);
  }

  /** A caller gets a metric-scoped graph with no member dump or physical SQL. */
  @GetMapping("/ontology")
  @Transactional
  public Map<String, Object> ontology(
      @RequestAttribute Caller caller, @RequestParam String metric) {
    var m = trade.metric(metric);
    var root =
        switch (m.op()) {
          case REFUNDS -> List.of("退款");
          case NET_FLOW -> List.of("支付", "退款");
          default -> List.of("支付");
        };
    var rules = new ArrayList<>(List.of("仅计算成功事件", "仅允许获授权渠道", "查询结束时间不含边界"));
    switch (m.op()) {
      case BUYERS -> rules.add("按整段时间去重买家，不得相加分组人数");
      case NET_FLOW -> rules.add("支付与退款分别按发生日聚合后相减，禁止明细互联");
      case ORDERS -> rules.add("按订单去重");
      case PER_ORDER -> rules.add("分母为去重订单数，分母为零时返回空");
      default -> rules.add("对事件金额求和");
    }
    var actions = new ArrayList<>(List.of("resolve", "bind"));
    if (!m.dimensions().isEmpty()) actions.add("dimensions");
    var trace = UUID.randomUUID();
    var body = outcome(caller, trace, "ontology", "definition_ready", null, m.id());
    body.put("metric", m);
    body.put("entities", root);
    body.put("relations", m.dimensions().stream().map(DimensionAccess::path).toList());
    body.put("rules", rules);
    body.put("actions", actions);
    return body;
  }

  @PostMapping("/dimensions")
  @Transactional(isolation = org.springframework.transaction.annotation.Isolation.REPEATABLE_READ)
  public Map<String, Object> values(@RequestAttribute Caller caller, @RequestBody SemQL semql) {
    var trace = UUID.randomUUID();
    var err = trade.rejection(semql);
    if (err != null || semql.groupBy().size() != 1 || !semql.filters().isEmpty())
      return outcome(caller, trace, "dimensions", err == null ? "invalid_semql" : err, null, null);
    String id = semql.groupBy().getFirst();
    var vocab = dimensions.values(id, semql, caller);
    if (vocab.status() != null)
      return outcome(caller, trace, "dimensions", vocab.status(), null, null);
    var result = outcome(caller, trace, "dimensions", "members_ready", semql, id);
    result.put("path", DimensionAccess.path(id));
    result.put("members", vocab.members());
    return result;
  }

  @PostMapping("/bind")
  @Transactional
  public Map<String, Object> structured(@RequestAttribute Caller caller, @RequestBody SemQL semql) {
    return bind(caller, UUID.randomUUID(), semql);
  }

  // Intentionally small grammar. No free-text clause may be silently dropped.
  @PostMapping("/resolve")
  @Transactional
  public Map<String, Object> resolve(@RequestAttribute Caller caller, @RequestBody Question req) {
    var trace = UUID.randomUUID();
    if (req.question() == null || req.question().isBlank() || req.question().length() > 500)
      throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
    String s =
        req.question()
            .toLowerCase(Locale.ROOT)
            .replaceAll("[\\s　]+", "")
            .replaceFirst("[?？]$", "")
            .replaceFirst("(是多少|有多少|多少)$", "");
    if (!s.startsWith("上周")) {
      for (var m : trade.catalog.metrics())
        if (m.aliases().contains(s) || m.aliases().contains(s.replaceFirst("是什么意思$", ""))) {
          var response = outcome(caller, trace, "resolve", "definition_ready", null, m.id());
          response.put("metric", m);
          return response;
        }
      return outcome(caller, trace, "resolve", "no_match", null, null);
    }
    s = s.substring(2);
    var weekEnd = LAST_WEEK.plusDays(7);
    if (Set.of("扣除退款的gmv", "gmv扣除退款", "扣除退款的支付金额").contains(s)) {
      var q = new SemQL(NET, LAST_WEEK, weekEnd, List.of());
      var body =
          outcome(caller, trace, "resolve", "needs_clarification", null, "refund_attribution");
      body.put("prompt", "扣除上周发生的全部成功退款，还是只扣上周支付订单对应的退款？后者尚未认证。");
      body.put("options", List.of("flow", "cohort"));
      body.put("confirmation_ref", store(caller, trace, "confirm", q));
      return body;
    }
    var groups = new ArrayList<String>();
    if (s.matches("^按(销售)?渠道(看|统计)?.+")) {
      groups.add(CHANNEL);
      s = s.replaceFirst("^按(销售)?渠道(看|统计)?", "");
    } else if (s.matches("^按(经营)?大区(看|统计)?.+")) {
      groups.add(REGION);
      s = s.replaceFirst("^按(经营)?大区(看|统计)?", "");
    }
    String alias = "";
    Metric selected = null;
    for (var m : trade.catalog.metrics())
      for (String label : m.aliases()) {
        if (s.endsWith(label) && label.length() > alias.length()) {
          selected = m;
          alias = label;
        }
      }
    if (selected != null) {
      var query = new SemQL(selected.id(), LAST_WEEK, weekEnd, groups);
      var match =
          dimensions.parse(selected, s.substring(0, s.length() - alias.length()), query, caller);
      if (match.status() != null) {
        var result = outcome(caller, trace, "resolve", match.status(), null, "member_resolution");
        if (!match.candidates().isEmpty()) {
          result.put("prompt", "请用具体的标准名称重新提问，并保留其他限制条件。");
          result.put("options", match.candidates());
        }
        return result;
      }
      return bind(
          caller, trace, new SemQL(selected.id(), LAST_WEEK, weekEnd, groups, match.filters()));
    }
    return outcome(caller, trace, "resolve", "unsupported", null, "unbound_expression");
  }

  @PostMapping("/confirm")
  @Transactional
  public Map<String, Object> confirm(@RequestAttribute Caller caller, @RequestBody Choice req) {
    Handle h = read(caller, req.confirmationRef(), "confirm");
    if ("cohort".equals(req.choice()))
      return outcome(caller, h.trace(), "confirm", "unsupported", null, "cohort_not_certified");
    if (!"flow".equals(req.choice()))
      throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY);
    return bind(caller, h.trace(), decode(h));
  }

  static String digest(String text) {
    try {
      return HexFormat.of()
          .formatHex(
              MessageDigest.getInstance("SHA-256").digest(text.getBytes(StandardCharsets.UTF_8)));
    } catch (NoSuchAlgorithmException e) {
      throw new IllegalStateException(e);
    }
  }

  @PostMapping("/plans")
  @Transactional
  public Map<String, Object> plan(@RequestAttribute Caller caller, @RequestBody Intent req) {
    Handle h = read(caller, req.intentRef(), "intent");
    SemQL q = decode(h);
    var error = dimensions.check(q, caller).error();
    if (error != null) return outcome(caller, h.trace(), "plan", error, null, null);
    var plan = compiler.compile(q, caller);
    String hash = digest(plan.sql());
    var body = outcome(caller, h.trace(), "plan", "plan_ready", q, hash);
    body.put("sql_template_sha256", hash);
    body.put("plan_ref", store(caller, h.trace(), "plan", q));
    body.put("metric", trade.metric(q.metric()));
    body.put("scope", caller.channels());
    body.put("zone", "Asia/Shanghai");
    return body;
  }

  @PostMapping("/runs")
  @Transactional(isolation = org.springframework.transaction.annotation.Isolation.REPEATABLE_READ)
  public Map<String, Object> run(
      @RequestAttribute Caller caller,
      @RequestBody Run req,
      @RequestHeader("Idempotency-Key") String key) {
    if (!key.matches("[a-zA-Z0-9._-]{1,100}"))
      throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
    // Only serialize duplicate-prone execution for one local demo identity.
    db.queryForObject(
        "SELECT actor FROM actors WHERE actor=? FOR UPDATE", String.class, caller.id());
    var prior =
        db.query(
            "SELECT plan,result FROM requests WHERE actor=? AND idem=?",
            (r, i) -> List.of(r.getObject(1, UUID.class), r.getObject(2, UUID.class)),
            caller.id(),
            key);
    if (!prior.isEmpty()) {
      if (!prior.getFirst().getFirst().equals(req.planRef()))
        throw new ResponseStatusException(HttpStatus.CONFLICT);
      return result(caller, prior.getFirst().getLast());
    }
    Handle h = read(caller, req.planRef(), "plan");
    var q = decode(h);
    var error = dimensions.check(q, caller).error();
    if (error != null) return outcome(caller, h.trace(), "run", error, null, null);
    var plan = compiler.compile(q, caller);
    var rows = compiler.execute(plan, q);
    if (rows.size() > DimensionAccess.LIMIT)
      return outcome(caller, h.trace(), "run", "cardinality_limit", null, null);
    var body = outcome(caller, h.trace(), "run", "succeeded", q, digest(encode(rows)));
    body.put("unit", trade.metric(q.metric()).unit());
    body.put("zone", "Asia/Shanghai");
    body.put("scope", caller.channels());
    body.put("complete_until_exclusive", UNTIL + "T00:00:00+08:00");
    body.put("snapshot_ref", "demo-s1");
    body.put("quality", "complete");
    body.put("rows", rows);
    var result = store(caller, h.trace(), "result", body);
    db.update("INSERT INTO requests VALUES(?,?,?,?)", caller.id(), key, req.planRef(), result);
    body.put("result_ref", result);
    return body;
  }

  @GetMapping("/runs/{id}")
  Map<String, Object> result(@RequestAttribute Caller caller, @PathVariable UUID id) {
    Handle h = read(caller, id, "result");
    try {
      Map<String, Object> body =
          json.readValue(h.payload(), new com.fasterxml.jackson.core.type.TypeReference<>() {});
      body.put("result_ref", id);
      return body;
    } catch (JsonProcessingException ex) {
      throw new IllegalStateException(ex);
    }
  }

  @GetMapping("/traces/{id}")
  List<Map<String, Object>> trace(@RequestAttribute Caller caller, @PathVariable UUID id) {
    var events =
        db.queryForList(
            "SELECT phase,outcome,revision,metric,details,created_at FROM audit_log "
                + "WHERE trace=? AND actor=? ORDER BY created_at",
            id,
            caller.id());
    if (events.isEmpty()) throw new ResponseStatusException(HttpStatus.NOT_FOUND);
    return events;
  }
}
