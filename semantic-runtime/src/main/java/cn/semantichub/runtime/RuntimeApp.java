package cn.semantichub.runtime;

import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.List;
import java.util.Map;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

@org.springframework.scheduling.annotation.EnableScheduling
@SpringBootApplication
public class RuntimeApp {
  public static void main(String[] args) {
    SpringApplication.run(RuntimeApp.class, args);
  }
}

record Caller(String id, List<String> channels) {}

@Component
class DemoIdentity extends OncePerRequestFilter {
  private final String full;
  private final String app;
  private final ObjectMapper json;

  DemoIdentity(
      @Value("${hub.v2.demo:false}") boolean enabled,
      @Value("${hub.v2.token:}") String full,
      @Value("${hub.v2.app.token:}") String app,
      ObjectMapper json) {
    if (!enabled || !usable(full) || (!app.isEmpty() && (!usable(app) || full.equals(app)))) {
      throw new IllegalStateException(
          "Local demo only. Set HUB_V2_DEMO=true and a unique HUB_V2_TOKEN (32+ characters).");
    }
    this.full = full;
    this.app = app;
    this.json = json;
  }

  private static boolean usable(String s) {
    return s.matches("[A-Za-z0-9._~-]{32,256}");
  }

  private boolean matches(String header, String token) {
    return !token.isEmpty()
        && header != null
        && MessageDigest.isEqual(
            header.getBytes(StandardCharsets.UTF_8),
            ("Bearer " + token).getBytes(StandardCharsets.UTF_8));
  }

  @Override
  protected void doFilterInternal(
      HttpServletRequest request, HttpServletResponse response, FilterChain chain)
      throws IOException, ServletException {
    response.setHeader("Cache-Control", "no-store");
    var auth = request.getHeader("Authorization");
    Caller actor;
    if (matches(auth, full)) actor = new Caller("trade-demo", List.of("App", "Web"));
    else if (matches(auth, app)) actor = new Caller("app-demo", List.of("App"));
    else {
      response.setStatus(401);
      response.setContentType("application/json");
      json.writeValue(response.getOutputStream(), Map.of("status", "unauthenticated"));
      return;
    }
    request.setAttribute("caller", actor);
    chain.doFilter(request, response);
  }
}
