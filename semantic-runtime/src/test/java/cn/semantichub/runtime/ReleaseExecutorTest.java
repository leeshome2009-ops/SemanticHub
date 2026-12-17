package cn.semantichub.runtime;

import static cn.semantichub.runtime.ReleaseExecutor.*;
import static org.junit.jupiter.api.Assertions.*;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.time.*;
import java.util.*;
import org.junit.jupiter.api.Test;
import org.springframework.web.server.ResponseStatusException;

class ReleaseExecutorTest {
  private final LocalDate from = LocalDate.of(2025, 3, 1);
  private final Map<String, List<String>> grants =
      Map.of("region", List.of("N"), "channel", List.of("A", "B"));
  private final Map<String, String> dims = Map.of("region", "area", "channel", "platform");

  private Source source(String engine) {
    return new Source(
        "TEST",
        "source",
        engine,
        "demo.orders",
        "v1",
        "paid_at",
        Map.of("cash", Set.of(Aggregate.SUM, Aggregate.COUNT_DISTINCT)),
        Set.of("area", "platform"),
        Map.of("status", Set.of("paid")),
        from,
        from.plusDays(20));
  }

  private Ticket ticket(
      String engine,
      Map<String, String> cols,
      Map<String, List<String>> scope,
      Map<String, List<String>> filters,
      List<String> groups,
      String status) {
    return new Ticket(
        "c".repeat(32),
        Instant.now().getEpochSecond(),
        true,
        "trace",
        "release",
        "actor",
        "",
        new Plan(
            "source",
            engine,
            "demo.orders",
            Aggregate.SUM,
            "cash",
            "paid_at",
            new Equality("status", status),
            cols),
        from,
        from.plusDays(7),
        groups,
        scope,
        filters,
        10,
        true);
  }

  @Test
  void bindValuesAndEnforceEveryDimensionEvenWhenNotGrouped() {
    for (String dialect : List.of("PostgreSQL", "MySQL", "StarRocks")) {
      var cfg = source(dialect);
      checkSource(cfg);
      var stmt = compile(ticket(dialect, dims, grants, Map.of(), List.of(), "paid"), cfg, false);
      String q = dialect.equals("PostgreSQL") ? "\"" : "`";
      assertTrue(stmt.sql().contains(q + "demo" + q + "." + q + "orders" + q));
      assertTrue(stmt.sql().contains(q + "platform" + q + " IN (?,?)"));
      assertTrue(stmt.sql().contains(q + "area" + q + " IN (?)"));
      assertFalse(stmt.sql().contains("'paid'"));
      assertEquals(List.of(from, from.plusDays(7), "paid", "A", "B", "N"), stmt.args());
      var filtered =
          compile(
              ticket(
                  dialect,
                  dims,
                  grants,
                  Map.of("channel", List.of("B")),
                  List.of("region"),
                  "paid"),
              cfg,
              false);
      assertTrue(filtered.sql().contains("GROUP BY " + q + "area" + q));
      assertEquals(List.of(from, from.plusDays(7), "paid", "B", "N"), filtered.args());
    }
  }

  @Test
  void incompleteScopesAndUnapprovedPredicatesFailClosed() {
    String pg = "PostgreSQL";
    for (Ticket q :
        List.of(
            ticket(
                pg,
                Map.of("region", "area"),
                Map.of("region", List.of("N")),
                Map.of(),
                List.of(),
                "paid"),
            ticket(
                pg,
                Map.of("region", "area", "channel", "area"),
                grants,
                Map.of(),
                List.of(),
                "paid"),
            ticket(pg, dims, grants, Map.of("region", List.of("S")), List.of(), "paid"),
            ticket(pg, dims, grants, Map.of(), List.of("missing"), "paid"),
            ticket(pg, dims, grants, Map.of(), List.of(), "open"),
            ticket(pg, dims, Map.of(), Map.of(), List.of(), "paid"))) {
      assertEquals(
          403,
          assertThrows(ResponseStatusException.class, () -> compile(q, source(pg), false))
              .getStatusCode()
              .value());
    }
  }

  @Test
  void consumedNonceCannotBeReused() throws Exception {
    var gateway = new ReleaseExecutor(new ObjectMapper(), null, true, "", "");
    var probe = ticket("PostgreSQL", dims, grants, Map.of(), List.of(), "paid");
    gateway.consume(probe);
    assertEquals(
        409,
        assertThrows(ResponseStatusException.class, () -> gateway.consume(probe))
            .getStatusCode()
            .value());
  }
}
