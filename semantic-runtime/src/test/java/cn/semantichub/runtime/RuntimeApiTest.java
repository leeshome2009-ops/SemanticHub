package cn.semantichub.runtime;

import static org.junit.jupiter.api.Assertions.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.fasterxml.jackson.databind.*;
import java.util.*;
import java.util.concurrent.*;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.request.MockHttpServletRequestBuilder;

@SpringBootTest(
    properties = {
      "hub.v2.demo=true",
      "hub.v2.token=local-test-trade-0000000000000000000000",
      "hub.v2.app.token=local-test-channel-00000000000000000000"
    })
@AutoConfigureMockMvc
class RuntimeApiTest {
  static final String TRADE = "Bearer local-test-trade-0000000000000000000000";
  static final String APP = "Bearer local-test-channel-00000000000000000000";
  @Autowired MockMvc api;
  @Autowired ObjectMapper mapper;
  @Autowired JdbcTemplate db;

  JsonNode call(MockHttpServletRequestBuilder b, String actor, int code) throws Exception {
    var res =
        api.perform(b.header("Authorization", actor))
            .andExpect(status().is(code))
            .andReturn()
            .getResponse();
    return mapper.readTree(res.getContentAsByteArray());
  }

  MockHttpServletRequestBuilder send(String path, Object obj) throws Exception {
    return post("/v2/" + path)
        .contentType(MediaType.APPLICATION_JSON)
        .content(mapper.writeValueAsBytes(obj));
  }

  JsonNode ask(String question, String actor) throws Exception {
    return call(send("resolve", Map.of("question", question)), actor, 200);
  }

  JsonNode plan(JsonNode intent, String actor) throws Exception {
    assertEquals("intent_bound", intent.path("status").asText());
    return call(send("plans", Map.of("intent_ref", intent.get("intent_ref"))), actor, 200);
  }

  MockHttpServletRequestBuilder execute(JsonNode plan, String key) throws Exception {
    return send("runs", Map.of("plan_ref", plan.get("plan_ref"))).header("Idempotency-Key", key);
  }

  JsonNode run(JsonNode intent, String actor) throws Exception {
    return call(execute(plan(intent, actor), UUID.randomUUID().toString()), actor, 200);
  }

  Map<String, Object> query(String metric, String start, String end, String... dims) {
    return Map.of(
        "metric", metric, "start", start, "end_exclusive", end, "group_by", List.of(dims));
  }

  @Test
  void sixMeasures() throws Exception {
    for (var pair :
        Map.of(
                "GMV", "160.00", "退款金额", "35.00", "支付人数", "1", "支付订单数", "2", "每单支付金额", "80.00",
                "发生期净额", "125.00")
            .entrySet())
      assertEquals(
          pair.getValue(),
          run(ask("上周" + pair.getKey(), TRADE), TRADE).at("/rows/0/value").asText(),
          pair.getKey());
  }

  @Test
  void refundClarification() throws Exception {
    var ref = ask("上周扣除退款的 GMV 是多少？", TRADE);
    assertEquals("needs_clarification", ref.get("status").asText());
    assertFalse(ref.has("intent_ref"));
    var id = ref.get("confirmation_ref");
    var flow = send("confirm", Map.of("confirmation_ref", id, "choice", "flow"));
    call(send("confirm", Map.of("confirmation_ref", id, "choice", "flow")), APP, 404);
    var rejected =
        call(send("confirm", Map.of("confirmation_ref", id, "choice", "cohort")), TRADE, 200);
    assertEquals("unsupported", rejected.path("status").asText());
    var result = run(call(flow, TRADE, 200), TRADE);
    assertEquals("125.00", result.at("/rows/0/value").asText());
    assertEquals("35.00", result.at("/rows/0/evidence/refunded").asText());
    assertEquals(ref.get("trace_id"), result.get("trace_id"));
    var log = call(get("/v2/traces/" + ref.get("trace_id").asText()), TRADE, 200);
    assertTrue(log.toString().contains("plan_ready"));
    assertTrue(log.toString().contains("succeeded"));
  }

  @Test
  void semanticGuards() throws Exception {
    for (String q :
        List.of("上周按设备型号看GMV", "上周净支付金额按地区", "上周GMV比去年如何", "上周交易经营主题的退款率", "上周不看GMV只看退款金额")) {
      var r = ask(q, TRADE);
      assertFalse(r.has("intent_ref"));
      assertEquals("unsupported", r.get("status").asText());
    }
    assertEquals("definition_ready", ask("GMV是什么意思？", TRADE).path("status").asText());
    var result =
        call(send("bind", query(Trade.NET, "2025-03-03", "2025-03-10", Trade.CHANNEL)), TRADE, 200);
    assertEquals("unsupported", result.get("status").asText());
    assertFalse(result.has("intent_ref"));
  }

  @Test
  void groupedAndScoped() throws Exception {
    var grouped = run(ask("上周按渠道看GMV", TRADE), TRADE);
    assertEquals("100.00", grouped.at("/rows/0/value").asText());
    assertEquals("60.00", grouped.at("/rows/1/value").asText());
    assertEquals(1, run(ask("上周按渠道看GMV", APP), APP).get("rows").size());
    assertEquals("70.00", run(ask("上周净支付金额", APP), APP).at("/rows/0/value").asText());
  }

  @Test
  void incompleteAndEmpty() throws Exception {
    var r = call(send("bind", query(Trade.NET, "2025-03-10", "2025-03-12")), TRADE, 200);
    assertEquals("data_not_ready", r.path("status").asText());
    var neg =
        run(call(send("bind", query(Trade.NET, "2025-03-06", "2025-03-07")), TRADE, 200), TRADE);
    assertEquals("-5.00", neg.at("/rows/0/value").asText());
    var empty =
        run(
            call(
                send("bind", query("trade.per_order@1.0.0", "2025-03-06", "2025-03-07")),
                TRADE,
                200),
            TRADE);
    assertTrue(empty.at("/rows/0/value").isNull());
  }

  @Test
  void callerIsolation() throws Exception {
    call(get("/v2/metrics"), "", 401);
    call(get("/v2/metrics"), TRADE, 200);
    var plan = plan(ask("上周GMV", TRADE), TRADE);
    call(execute(plan, "foreign"), APP, 404);
    var ok = call(execute(plan, "owned"), TRADE, 200);
    var url = "/v2/runs/" + ok.get("result_ref").asText();
    call(get(url), APP, 404);
    call(get("/v2/traces/" + ok.get("trace_id").asText()), APP, 404);
    assertEquals(ok, call(get(url), TRADE, 200));
  }

  @Test
  void forgedFieldsAndExpiredHandles() throws Exception {
    var invalid = new HashMap<>(query(Trade.PAID, "2025-03-03", "2025-03-10"));
    invalid.put("sql", "SELECT 1");
    call(send("bind", invalid), TRADE, 400);
    call(send("resolve", Map.of("question", "上周GMV", "role", "admin")), TRADE, 400);
    call(send("bind", query("unpublished", "2025-03-03", "2025-03-10")), TRADE, 404);
    var p = plan(ask("上周支付金额", APP), APP);
    db.update(
        "UPDATE handles SET expires=CURRENT_TIMESTAMP WHERE id=?",
        UUID.fromString(p.get("plan_ref").asText()));
    call(execute(p, "expired"), APP, 404);
  }

  @Test
  void concurrencyAndConflict() throws Exception {
    var p = plan(ask("上周GMV", TRADE), TRADE);
    try (var pool = Executors.newFixedThreadPool(4)) {
      var ids = new HashSet<String>();
      var futures = new ArrayList<Future<JsonNode>>();
      for (int i = 0; i < 8; i++)
        futures.add(pool.submit(() -> call(execute(p, "repeat"), TRADE, 200)));
      for (var f : futures) ids.add(f.get(10, TimeUnit.SECONDS).path("result_ref").asText());
      assertEquals(1, ids.size());
    }
    call(execute(plan(ask("上周退款金额", TRADE), TRADE), "repeat"), TRADE, 409);
  }

  @Test
  void factAndHistoricalPath() throws Exception {
    var regional = run(ask("上周按大区看GMV", TRADE), TRADE);
    assertEquals("EAST", regional.at("/rows/0/region").asText());
    assertEquals("100.00", regional.at("/rows/0/value").asText());
    assertEquals("SOUTH", regional.at("/rows/1/region").asText());
    assertEquals("60.00", regional.at("/rows/1/value").asText());
    var earlier = query(Trade.PAID, "2025-03-02", "2025-03-03", Trade.CHANNEL, Trade.REGION);
    var one = run(call(send("bind", earlier), TRADE, 200), TRADE);
    assertEquals("NORTH", one.at("/rows/0/region").asText());
    assertEquals("Web", one.at("/rows/0/channel").asText());
    assertEquals("80.00", one.at("/rows/0/value").asText());
    var filtered = ask("上周东区手机端的GMV", TRADE);
    assertEquals("EAST", filtered.at("/semql/filters/trade.region/0").asText());
    assertEquals("App", filtered.at("/semql/filters/trade.channel/0").asText());
    assertEquals(2, filtered.at("/context/paths").size());
    assertEquals("合成交易口径手册", filtered.at("/context/reference/source").asText());
    assertEquals("100.00", run(filtered, TRADE).at("/rows/0/value").asText());
    assertEquals("60.00", run(ask("上周网页端GMV", TRADE), TRADE).at("/rows/0/value").asText());
    assertFalse(ask("上周未知区GMV", TRADE).has("intent_ref"));
  }

  @Test
  void ontologyIsMetricScoped() throws Exception {
    var paid = call(get("/v2/ontology").param("metric", Trade.PAID), APP, 200);
    assertEquals(2, paid.path("relations").size());
    assertTrue(paid.path("actions").toString().contains("dimensions"));
    assertFalse(paid.toString().contains("SOUTH"));
    assertFalse(paid.has("intent_ref"));
    var net = call(get("/v2/ontology").param("metric", Trade.NET), TRADE, 200);
    assertEquals(2, net.path("entities").size());
    assertTrue(net.path("relations").isEmpty());
    assertFalse(net.path("actions").toString().contains("dimensions"));
    call(get("/v2/ontology").param("metric", "unpublished"), APP, 404);
  }

  @Test
  void boundedDiscovery() throws Exception {
    var regions = query(Trade.PAID, "2025-03-03", "2025-03-10", Trade.REGION);
    var all = call(send("dimensions", regions), TRADE, 200);
    assertEquals(2, all.get("members").size());
    assertFalse(all.toString().contains("NORTH"));
    var scoped = call(send("dimensions", regions), APP, 200);
    assertEquals(1, scoped.get("members").size());
    assertFalse(scoped.toString().contains("SOUTH"));
    var channels = query(Trade.PAID, "2025-03-03", "2025-03-10", Trade.CHANNEL);
    assertEquals(
        "App", call(send("dimensions", channels), APP, 200).at("/members/0/code").asText());
    assertEquals("unresolved_member", ask("上周南区GMV", APP).path("status").asText());
    var ambiguous = ask("上周沿海区GMV", TRADE);
    assertEquals("needs_clarification", ambiguous.path("status").asText());
    assertEquals(2, ambiguous.path("options").size());
    assertFalse(ambiguous.has("intent_ref"));
    assertFalse(ask("上周沿海区GMV", APP).toString().contains("SOUTH"));
    assertEquals(
        "unsupported",
        call(
                send("dimensions", query(Trade.NET, "2025-03-03", "2025-03-10", Trade.REGION)),
                APP,
                200)
            .get("status")
            .asText());
  }

  @Test
  void validateFilters() throws Exception {
    var q = new HashMap<>(query(Trade.PAID, "2025-03-03", "2025-03-10"));
    for (var filters :
        List.of(
            Map.of(Trade.CHANNEL, List.of("Web")),
            Map.of("unknown", List.of("App")),
            Map.of(Trade.REGION, List.of("EAST", "OTHER")),
            Map.of(Trade.CHANNEL, List.of()))) {
      q.put("filters", filters);
      assertFalse(call(send("bind", q), APP, 200).has("intent_ref"));
    }
    q.put("filters", Map.of(Trade.REGION, List.of("SOUTH", "EAST")));
    assertEquals(
        "160.00", run(call(send("bind", q), TRADE, 200), TRADE).at("/rows/0/value").asText());
  }

  @Test
  @org.springframework.transaction.annotation.Transactional
  void badJoinFailsClosedAtEveryStage() throws Exception {
    var intent = ask("上周按大区看GMV", TRADE);
    var p = plan(intent, TRADE);
    db.update("INSERT INTO dim_store VALUES ('S1','示例一店','WEST','华西','2025-03-02','2025-03-06')");
    assertEquals("invalid_mapping", ask("上周按大区看GMV", TRADE).get("status").asText());
    assertEquals("invalid_mapping", plan(intent, TRADE).get("status").asText());
    var failed = call(execute(p, "broken"), TRADE, 200);
    assertEquals("invalid_mapping", failed.get("status").asText());
    assertFalse(failed.has("rows"));
    db.update("DELETE FROM dim_store WHERE store_id='S1'");
    assertFalse(ask("上周按大区看GMV", TRADE).has("intent_ref"));
    assertEquals("160.00", run(ask("上周GMV", TRADE), TRADE).at("/rows/0/value").asText());
  }

  @Autowired Trade catalog;

  @Test
  void rejectInvalidRelease() {
    var source = catalog.catalog;
    var duplicate = new ArrayList<>(source.metrics());
    duplicate.add(source.metrics().getFirst());
    assertThrows(
        IllegalArgumentException.class,
        () -> Trade.validate(new Trade.Release("bad", duplicate, source.dimensions())));
    assertThrows(
        IllegalArgumentException.class,
        () -> Trade.validate(new Trade.Release("bad", source.metrics(), List.of())));
  }
}
