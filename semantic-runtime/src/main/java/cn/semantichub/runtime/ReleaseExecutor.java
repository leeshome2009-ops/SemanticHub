package cn.semantichub.runtime;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.zaxxer.hikari.HikariConfig;
import com.zaxxer.hikari.HikariDataSource;
import jakarta.annotation.PreDestroy;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.*;
import java.sql.*;
import java.time.*;
import java.time.temporal.ChronoUnit;
import java.util.*;
import java.util.concurrent.*;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import javax.sql.DataSource;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.*;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

/** Internal service. No SQL, credentials, or connection address in the wire contract. */
@RestController
class ReleaseExecutor {
  static final String ROUTE = "/internal/semantic";
  static final String MAC_HEADER = "X-Hub-Mac";
  static final int MAX_BYTES = 256000;

  enum Aggregate {
    SUM,
    COUNT,
    COUNT_DISTINCT
  }

  record Equality(String column, String value) {}

  record Plan(
      String origin,
      String engine,
      String table,
      Aggregate aggregate,
      String measure,
      String timeColumn,
      Equality predicate,
      Map<String, String> dimensions) {}

  record Ticket(
      String nonce,
      long issued,
      boolean demo,
      String trace,
      String release,
      String principal,
      String sourceHash,
      Plan plan,
      LocalDate start,
      LocalDate endExclusive,
      List<String> groupBy,
      Map<String, List<String>> scope,
      Map<String, List<String>> filters,
      int maxDays,
      boolean probe) {}

  record Source(
      String connection,
      String origin,
      String engine,
      String table,
      String revision,
      String timeColumn,
      Map<String, Set<Aggregate>> measures,
      Set<String> dimensions,
      Map<String, Set<String>> predicates,
      LocalDate from,
      LocalDate until) {}

  record Target(Source config, String hash, DataSource db, boolean fixture) {}

  record StatementSpec(String sql, List<Object> args) {}

  record Row(List<String> values, String value) {}

  record Result(String nonce, String sourceHash, String engine, String sqlHash, List<Row> rows) {}

  final boolean demo;
  private final byte[] key;
  private final ObjectMapper json;
  private final List<Target> targets = new ArrayList<>();
  private final List<HikariDataSource> pools = new ArrayList<>();
  private final Map<String, Long> used = new HashMap<>();
  private final Semaphore slots = new Semaphore(8);

  static void require(boolean valid, HttpStatus status) {
    if (!valid) throw new ResponseStatusException(status);
  }

  static boolean identifier(String field) {
    return field != null && field.matches("[a-zA-Z_][a-zA-Z_0-9]{0,62}");
  }

  static void checkSource(Source s) {
    if (!s.connection().matches("[A-Z][A-Z_0-9]{0,31}")
        || s.origin().isBlank()
        || s.revision().isBlank()
        || !Set.of("PostgreSQL", "MySQL", "StarRocks").contains(s.engine())
        || !s.from().isBefore(s.until())
        || s.table().split("[.]", -1).length != 2
        || !Arrays.stream(s.table().split("[.]", -1)).allMatch(ReleaseExecutor::identifier)
        || !identifier(s.timeColumn())
        || s.measures().isEmpty()
        || s.measures().values().stream().anyMatch(Set::isEmpty)
        || !s.measures().keySet().stream().allMatch(ReleaseExecutor::identifier)
        || !s.dimensions().stream().allMatch(ReleaseExecutor::identifier)
        || !s.predicates().keySet().stream().allMatch(ReleaseExecutor::identifier))
      throw new IllegalArgumentException("Invalid approved source");
  }

  ReleaseExecutor(
      ObjectMapper json,
      DataSource local,
      @Value("${hub.v2.demo:false}") boolean demo,
      @Value("${hub.bridge.key:}") String secret,
      @Value("${hub.v2.sources:}") String file)
      throws IOException {
    this.json = json;
    this.demo = demo;
    key = secret.getBytes(StandardCharsets.US_ASCII);
    if (secret.isEmpty() && demo && file.isBlank()) return;
    if (!secret.matches("[a-zA-Z0-9_-]{43,128}") || demo != file.isBlank())
      throw new IllegalStateException(
          "Configure a dedicated bridge key and isolate demo from private sources");
    if (demo) {
      Source s =
          new Source(
              "FIXTURE",
              "零售数据仓库",
              "StarRocks",
              "retail.fact_sales",
              "synthetic-retail-v1",
              "paid_at",
              Map.of("paid_amount", Set.of(Aggregate.SUM, Aggregate.COUNT)),
              Set.of("channel", "region_code"),
              Map.of("channel", Set.of("APP", "WEB", "STORE")),
              LocalDate.parse("2025-03-01"),
              LocalDate.parse("2025-03-11"));
      targets.add(new Target(s, RuntimeApi.digest("synthetic-retail-v1"), local, true));
      return;
    }
    try (var in = Files.newInputStream(Path.of(file))) {
      byte[] raw = in.readNBytes(256001);
      if (raw.length > 256000) throw new IllegalArgumentException("Source file too large");
      var tree = json.readTree(raw);
      if (!tree.isArray() || tree.size() < 1 || tree.size() > 32)
        throw new IllegalArgumentException("Check source count");
      for (var entry : tree) {
        var s = json.treeToValue(entry, Source.class);
        checkSource(s);
        if (targets.stream().anyMatch(t -> matches(t.config(), s.origin(), s.engine(), s.table())))
          throw new IllegalArgumentException("Duplicate source binding");
        String prefix = "HUB_JDBC_" + s.connection() + "_";
        String url = System.getenv(prefix + "URL"),
            user = System.getenv(prefix + "USER"),
            password = System.getenv(prefix + "PASSWORD");
        boolean pg = "PostgreSQL".equals(s.engine());
        if (url == null
            || !url.startsWith(pg ? "jdbc:postgresql://" : "jdbc:mysql://")
            || user == null
            || user.isBlank()
            || password == null
            || password.isBlank())
          throw new IllegalArgumentException("Missing JDBC settings for " + s.connection());
        var cfg = new HikariConfig();
        cfg.setJdbcUrl(url);
        cfg.setUsername(user);
        cfg.setPassword(password);
        cfg.setMaximumPoolSize(3);
        cfg.setMinimumIdle(0);
        cfg.setReadOnly(true);
        cfg.setConnectionTimeout(3000);
        cfg.setInitializationFailTimeout(-1);
        cfg.addDataSourceProperty("connectTimeout", pg ? "3" : "3000");
        cfg.addDataSourceProperty("socketTimeout", pg ? "10" : "10000");
        var pool = new HikariDataSource(cfg);
        pools.add(pool);
        targets.add(
            new Target(
                s, RuntimeApi.digest(entry.toString() + "\n" + url + "\n" + user), pool, false));
      }
    }
  }

  @PreDestroy
  void close() {
    pools.forEach(HikariDataSource::close);
  }

  static boolean matches(Source s, String origin, String engine, String table) {
    return s.origin().equals(origin) && s.engine().equals(engine) && s.table().equals(table);
  }

  static String sign(byte[] key, String direction, byte[] raw) {
    try {
      var mac = Mac.getInstance("HmacSHA256");
      mac.init(new SecretKeySpec(key, "HmacSHA256"));
      mac.update(("SemanticHub-v1/" + direction + "\n").getBytes(StandardCharsets.US_ASCII));
      return HexFormat.of().formatHex(mac.doFinal(raw));
    } catch (GeneralSecurityException ex) {
      throw new IllegalStateException(ex);
    }
  }

  synchronized void consume(Ticket t) {
    long now = Instant.now().getEpochSecond();
    require(
        t.demo() == demo
            && t.nonce().matches("[a-f0-9]{32}")
            && t.issued() >= now - 30
            && t.issued() <= now + 3,
        HttpStatus.UNAUTHORIZED);
    used.values().removeIf(until -> until < now);
    require(used.size() < 8192, HttpStatus.TOO_MANY_REQUESTS);
    require(used.putIfAbsent(t.nonce(), t.issued() + 30) == null, HttpStatus.CONFLICT);
  }

  @PostMapping(value = ROUTE, consumes = MediaType.APPLICATION_OCTET_STREAM_VALUE)
  ResponseEntity<byte[]> execute(
      @RequestHeader(MAC_HEADER) String signature, jakarta.servlet.http.HttpServletRequest request)
      throws IOException {
    require(key.length > 0, HttpStatus.NOT_FOUND);
    require(
        request.getContentLengthLong() > 0 && request.getContentLengthLong() <= MAX_BYTES,
        HttpStatus.PAYLOAD_TOO_LARGE);
    byte[] raw = request.getInputStream().readNBytes(MAX_BYTES + 1);
    require(
        raw.length <= MAX_BYTES
            && MessageDigest.isEqual(
                sign(key, "request", raw).getBytes(StandardCharsets.US_ASCII),
                signature.getBytes(StandardCharsets.US_ASCII)),
        HttpStatus.UNAUTHORIZED);
    require(slots.tryAcquire(), HttpStatus.TOO_MANY_REQUESTS);
    try {
      var t = json.readValue(raw, Ticket.class);
      consume(t);
      var p = t.plan();
      Target target =
          targets.stream()
              .filter(a -> matches(a.config(), p.origin(), p.engine(), p.table()))
              .findFirst()
              .orElseThrow(() -> new ResponseStatusException(HttpStatus.FORBIDDEN));
      require(
          (t.probe() && t.sourceHash().isEmpty()) || target.hash().equals(t.sourceHash()),
          HttpStatus.CONFLICT);
      var spec = compile(t, target.config(), target.fixture());
      var rows = run(spec, target.db(), t);
      byte[] response =
          json.writeValueAsBytes(
              new Result(
                  t.nonce(),
                  target.hash(),
                  target.fixture() ? "H2" : p.engine(),
                  RuntimeApi.digest(spec.sql()),
                  rows));
      require(response.length <= MAX_BYTES, HttpStatus.PAYLOAD_TOO_LARGE);
      return ResponseEntity.ok()
          .header(MAC_HEADER, sign(key, "response", response))
          .contentType(MediaType.APPLICATION_JSON)
          .body(response);
    } catch (SQLException ex) {
      throw new ResponseStatusException(HttpStatus.BAD_GATEWAY);
    } catch (NullPointerException | IllegalArgumentException | IOException e) {
      throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
    } finally {
      slots.release();
    }
  }

  private static String quote(String column, Source s, boolean fixture) {
    if (!identifier(column)) throw new IllegalArgumentException();
    if (fixture) return column;
    String q = "PostgreSQL".equals(s.engine()) ? "\"" : "`";
    return q + column + q;
  }

  static StatementSpec compile(Ticket t, Source s, boolean fixture) {
    var p = t.plan();
    require(
        matches(s, p.origin(), p.engine(), p.table())
            && p.timeColumn().equals(s.timeColumn())
            && s.measures().getOrDefault(p.measure(), Set.of()).contains(p.aggregate())
            // Every configured dimension is a mandatory row boundary, even for totals.
            && s.dimensions().size() == p.dimensions().size()
            && s.dimensions().equals(new HashSet<>(p.dimensions().values())),
        HttpStatus.FORBIDDEN);
    require(
        t.maxDays() >= 1
            && t.maxDays() <= 93
            && t.start().isBefore(t.endExclusive())
            && ChronoUnit.DAYS.between(t.start(), t.endExclusive()) <= t.maxDays()
            && !t.start().isBefore(s.from())
            && !t.endExclusive().isAfter(s.until()),
        HttpStatus.UNPROCESSABLE_ENTITY);
    require(
        t.scope().keySet().equals(p.dimensions().keySet())
            && p.dimensions().size() <= 8
            && p.dimensions().keySet().containsAll(t.groupBy())
            && t.groupBy().size() <= 3
            && new HashSet<>(t.groupBy()).size() == t.groupBy().size()
            && t.scope().keySet().containsAll(t.filters().keySet()),
        HttpStatus.FORBIDDEN);
    var args = new ArrayList<Object>();
    var table =
        String.join(
            ".", Arrays.stream(s.table().split("[.]")).map(x -> quote(x, s, fixture)).toList());
    var clock = quote(p.timeColumn(), s, fixture);
    var measure = quote(p.measure(), s, fixture);
    String agg =
        switch (p.aggregate()) {
          case SUM -> "SUM(" + measure + ")";
          case COUNT -> "COUNT(" + measure + ")";
          case COUNT_DISTINCT -> "COUNT(DISTINCT " + measure + ")";
        };
    var groups = t.groupBy().stream().map(d -> quote(p.dimensions().get(d), s, fixture)).toList();
    String group = String.join(",", groups);
    var sql =
        new StringBuilder("SELECT ")
            .append(group.isEmpty() ? "" : group + ",")
            .append(agg)
            .append(" FROM ")
            .append(table)
            .append(" WHERE ")
            .append(clock)
            .append(">=? AND ")
            .append(clock)
            .append("<?");
    args.add(t.start());
    args.add(t.endExclusive());
    if (p.predicate() != null) {
      Equality eq = p.predicate();
      require(
          s.predicates().getOrDefault(eq.column(), Set.of()).contains(eq.value()),
          HttpStatus.FORBIDDEN);
      sql.append(" AND ").append(quote(eq.column(), s, fixture)).append("=?");
      args.add(eq.value());
    }
    for (var id : new TreeSet<>(t.scope().keySet())) {
      var granted = t.scope().get(id);
      List<String> values = t.filters().getOrDefault(id, granted);
      require(
          !granted.isEmpty()
              && granted.size() <= 500
              && !values.isEmpty()
              && values.size() <= 500
              && granted.containsAll(values),
          HttpStatus.FORBIDDEN);
      sql.append(" AND ")
          .append(quote(p.dimensions().get(id), s, fixture))
          .append(" IN (")
          .append(String.join(",", Collections.nCopies(values.size(), "?")))
          .append(")");
      args.addAll(values);
    }
    if (!group.isEmpty()) sql.append(" GROUP BY ").append(group).append(" ORDER BY ").append(group);
    return new StatementSpec(sql.append(" LIMIT 101").toString(), args);
  }

  private List<Row> run(StatementSpec spec, DataSource db, Ticket t) throws SQLException {
    try (var conn = db.getConnection();
        var statement = conn.prepareStatement(spec.sql())) {
      statement.setQueryTimeout(7);
      statement.setMaxRows(101);
      int i = 0;
      for (Object v : spec.args()) statement.setObject(++i, v);
      var rows = new ArrayList<Row>();
      try (var rs = statement.executeQuery()) {
        while (rs.next()) {
          require(rows.size() < 100, HttpStatus.PAYLOAD_TOO_LARGE);
          var values = new ArrayList<String>();
          for (String id : t.groupBy()) {
            String value = rs.getString(values.size() + 1);
            require(
                t.filters().getOrDefault(id, t.scope().get(id)).contains(value),
                HttpStatus.FORBIDDEN);
            values.add(value);
          }
          var value = rs.getBigDecimal(values.size() + 1);
          rows.add(new Row(values, value == null ? null : value.toPlainString()));
        }
      }
      return rows;
    }
  }
}
