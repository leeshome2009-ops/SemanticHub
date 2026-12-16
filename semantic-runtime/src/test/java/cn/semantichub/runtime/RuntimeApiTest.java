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
}
