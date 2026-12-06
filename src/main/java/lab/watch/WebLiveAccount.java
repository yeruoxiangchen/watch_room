package lab.watch;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.servlet.http.Cookie;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.net.URI;
import java.net.URLEncoder;
import java.net.HttpURLConnection;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;
import java.util.stream.Collectors;
import org.redisson.api.*;
import org.redisson.client.codec.StringCodec;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseCookie;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

@RestController
@RequestMapping("/api/live-account/{platform:huya|douyin}")
class WebLiveAccount {
    private static final String ROOT = "/api/live-account/";
    private static final Duration PENDING = Duration.ofMinutes(5);
    private static final Duration BINDING = Duration.ofDays(7);
    private final RedissonClient redis;
    private final ObjectMapper json;
    private final String origin = System.getenv().getOrDefault("WATCH_OAUTH_ORIGIN", "");

    WebLiveAccount(RedissonClient redis, ObjectMapper json) {
        this.redis = redis;
        this.json = json;
    }

    record Provider(String authorize, String token, String keyName, String scope, String key, String secret) {
        static Provider get(String platform) {
            String prefix = "WATCH_" + platform.toUpperCase(Locale.ROOT) + "_";
            String key = System.getenv().getOrDefault(prefix + "CLIENT_ID", "");
            String secret = System.getenv().getOrDefault(prefix + "CLIENT_SECRET", "");
            if (platform.equals("huya"))
                return new Provider("https://udbapi.huya.com/open/oauth/authorize",
                    "https://udbapi.huya.com/open/oauth/accessToken", "client_id", "get_user_info", key, secret);
            return new Provider("https://open.douyin.com/platform/oauth/connect",
                "https://open.douyin.com/oauth/access_token/", "client_key", "user_info", key, secret);
        }

        String exchange(String code, ObjectMapper json) throws IOException {
            var values = new java.util.HashMap<>(Map.of(keyName, key, "client_secret", secret, "code", code));
            boolean post = keyName.equals("client_key");
            if (post) values.put("grant_type", "authorization_code");
            String body = form(values);
            URI uri = URI.create(post ? token : token + "?" + body);
            var connection = (HttpURLConnection)uri.toURL().openConnection();
            try {
                connection.setConnectTimeout(5000);
                connection.setReadTimeout(10000);
                connection.setInstanceFollowRedirects(false);
                connection.setRequestProperty("Accept", "application/json");
                if (post) {
                    connection.setRequestMethod("POST");
                    connection.setDoOutput(true);
                    connection.setRequestProperty("Content-Type", "application/x-www-form-urlencoded");
                    try (var out = connection.getOutputStream()) {out.write(body.getBytes(StandardCharsets.UTF_8));}
                }
                if (connection.getResponseCode() != 200) return "";
                try (var input = connection.getInputStream()) {
                    JsonNode reply = json.readTree(input);
                    return reply != null ? subject(reply) : "";
                }
            } finally {
                connection.disconnect();
            }
        }

        String subject(JsonNode response) {
            var data = response.path("data");
            var error = keyName.equals("client_id") ? response.path("code") : data.path("error_code");
            if (!error.isIntegralNumber() || error.asInt(-1) != 0 || data.path("access_token").asText("").isBlank())
                return "";
            return data.path("open_id").asText("");
        }
    }

    private static String form(Map<String,String> values) {
        return values.entrySet().stream().map(e -> e.getKey() + "=" + URLEncoder.encode(e.getValue(), StandardCharsets.UTF_8))
            .collect(Collectors.joining("&"));
    }

    private boolean configured(Provider p) {
        try {
            URI uri = URI.create(origin);
            return !p.key.isBlank() && !p.secret.isBlank() && "https".equals(uri.getScheme()) &&
                uri.getHost() != null && uri.getUserInfo() == null && uri.getQuery() == null &&
                uri.getFragment() == null && uri.getPath().isEmpty();
        } catch (IllegalArgumentException ignored) { return false; }
    }

    private RBucket<String> bucket(String platform, String kind, String id) {
        return redis.getBucket("wr:webauth:" + platform + ":" + kind + ":" + id, StringCodec.INSTANCE);
    }

    private static String cookieName(String platform, String kind) {
        return "__Host-watch-" + platform + "-" + kind;
    }

    private static String read(HttpServletRequest req, String platform, String kind) {
        if (req.getCookies() != null) for (Cookie c : req.getCookies())
            if (c.getName().equals(cookieName(platform,kind)) && c.getValue().matches("[0-9a-f-]{36}")) return c.getValue();
        return "";
    }

    private static void write(HttpServletResponse res, String platform, String kind, String id, Duration ttl) {
        res.addHeader("Set-Cookie", ResponseCookie.from(cookieName(platform,kind), id)
            .secure(true).httpOnly(true).sameSite("Lax").path("/").maxAge(ttl).build().toString());
    }

    private void sameOrigin(HttpServletRequest req) {
        if (origin.isEmpty() || !origin.equals(req.getHeader("Origin"))) throw new ResponseStatusException(HttpStatus.FORBIDDEN);
    }

    @GetMapping("/status")
    Map<String,Boolean> status(@PathVariable("platform") String platform, HttpServletRequest req, HttpServletResponse res) {
        res.setHeader("Cache-Control", "no-store");
        String id = read(req, platform, "binding");
        String requestOrigin = URI.create(req.getRequestURL().toString()).resolve("/").toString();
        return Map.of("configured", configured(Provider.get(platform)) && requestOrigin.equals(origin + "/"), "bound", !id.isEmpty() && bucket(platform,"binding",id).isExists());
    }

    @PostMapping("/authorize")
    void start(@PathVariable("platform") String platform, HttpServletRequest req, HttpServletResponse res) {
        Provider p = Provider.get(platform);
        if (!configured(p)) throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "平台应用尚未配置");
        sameOrigin(req);
        String state = UUID.randomUUID().toString();
        bucket(platform,"pending",state).set("pending", PENDING);
        write(res, platform, "pending", state, PENDING);
        var params = new java.util.HashMap<>(Map.of(p.keyName,p.key,"state",state,"scope",p.scope,
            "redirect_uri",origin + ROOT + platform + "/callback"));
        if (platform.equals("douyin")) params.put("response_type","code");
        res.setHeader("Cache-Control", "no-store");
        res.setHeader("Referrer-Policy", "no-referrer");
        res.setStatus(303);
        res.setHeader("Location", p.authorize + "?" + form(params));
    }

    @GetMapping(value="/callback", produces="text/plain;charset=UTF-8")
    String callback(@PathVariable("platform") String platform, @RequestParam(value="state", defaultValue="") String state,
                    @RequestParam(value="code", defaultValue="") String code, HttpServletRequest req, HttpServletResponse res) {
        res.setHeader("Cache-Control", "no-store");
        res.setHeader("Referrer-Policy", "no-referrer");
        Provider p = Provider.get(platform);
        if (!configured(p) || state.isEmpty() || !state.equals(read(req, platform, "pending")) ||
            bucket(platform, "pending", state).getAndDelete() == null) {
            res.setStatus(400);
            return "授权窗口已失效，请返回观影房重新发起。";
        }
        write(res, platform, "pending", "", Duration.ZERO);
        if (code.isBlank() || code.length() > 2048) {res.setStatus(400); return "授权未完成，请返回观影房。";}
        String subject;
        try {
            subject = p.exchange(code,json);
        } catch (IOException | IllegalArgumentException e) { subject = ""; }
        if (subject.isBlank()) {res.setStatus(502); return "平台未返回授权身份，请返回观影房重试。";}
        String id = UUID.randomUUID().toString();
        bucket(platform,"binding",id).set(subject, BINDING);
        removeBinding(platform, req);
        write(res, platform,"binding",id,BINDING);
        return "平台账号已绑定。请关闭此页，返回观影房。";
    }

    private void removeBinding(String platform, HttpServletRequest req) {
        String old = read(req, platform,"binding");
        if (!old.isEmpty()) bucket(platform,"binding",old).delete();
    }

    @PostMapping("/unlink")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    void unlink(@PathVariable("platform") String platform, HttpServletRequest req, HttpServletResponse res) {
        sameOrigin(req);
        removeBinding(platform,req);
        String pending = read(req,platform,"pending");
        if (!pending.isEmpty()) bucket(platform,"pending",pending).delete();
        write(res,platform,"pending","",Duration.ZERO);
        write(res,platform,"binding","",Duration.ZERO);
    }
}
