package lab.watch;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.net.URI;
import java.time.Duration;
import java.util.List;
import java.util.UUID;
import org.redisson.api.RScript;
import org.redisson.api.RedissonClient;
import org.redisson.client.codec.StringCodec;
import org.springframework.core.io.ClassPathResource;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

@RestController
class Rooms {
    static String channel(String room) { return "watch:v2:changes:" + room; }
    private final RedissonClient redis;
    private final ObjectMapper json;
    private final String script;

    private final String commentScript;

    Rooms(RedissonClient redis, ObjectMapper json) throws Exception {
        this.redis = redis;
        this.json = json;
        script = loadScript("room.lua");
        commentScript = loadScript("comment.lua");
    }

    private static String loadScript(String file) throws java.io.IOException {
        try (var stream = new ClassPathResource(file).getInputStream()) {
            return new String(stream.readAllBytes(), java.nio.charset.StandardCharsets.UTF_8);
        }
    }

    @GetMapping("/internal/ready")
    void readiness() {
        // Room snapshots and updates both depend on the same Redis instance.
        redis.getBucket("watch:v1:health", StringCodec.INSTANCE).isExists();
    }

    record Create(String source, String mode, boolean hostOnly) {}

    @PostMapping("/api/rooms")
    ObjectNode create(@RequestBody Create input) throws Exception {
        String source = input.source() == null ? "" : input.source().strip();
        if (source.isEmpty()) source = "/media/demo.webm";
        if (!source.equals("/media/demo.webm") && !isPublicFormat(source))
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "请输入 HTTP(S) 视频直链");
        String mode = input.mode() == null ? "screening" : input.mode();
        if (!List.of("friends", "screening").contains(mode))
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "未知观影模式");
        String id = UUID.randomUUID().toString();
        var state = json.createObjectNode().put("room", id).put("source", source)
            .put("mode",mode).put("hostOnly",input.hostOnly()).put("playing", false).put("position", 0).put("at", 0).put("version", 1);
        String token = input.hostOnly() ? UUID.randomUUID().toString() : "";
        if (input.hostOnly()) state.put("_owner", token);
        redis.getBucket(key(id), StringCodec.INSTANCE).set(state.toString(), Duration.ofDays(1));
        state.remove("_owner");
        if (input.hostOnly()) state.put("controlToken", token);
        return state;
    }

    private static boolean isPublicFormat(String url) {
        try {
            URI uri = URI.create(url);
            return url.length() <= 2048 && ("https".equals(uri.getScheme()) || "http".equals(uri.getScheme()))
                && uri.getHost() != null && uri.getUserInfo() == null;
        } catch (IllegalArgumentException e) { return false; }
    }

    private String key(String id) { return "watch:v1:room:" + id; }

    String comment(String room, String member, JsonNode input) {
        String id = input.path("id").asText("");
        try {
            if (!UUID.fromString(id).toString().equals(id)) return "invalid";
        } catch (IllegalArgumentException e) { return "invalid"; }
        String text = input.path("text").asText("").strip();
        JsonNode timeline = input.path("timeline");
        double pos = input.path("position").asDouble(-1);
        if (!input.path("text").isTextual() || text.isBlank() || text.codePointCount(0, text.length()) > 80
                || text.codePoints().anyMatch(Character::isISOControl)
                || !input.path("position").isNumber() || !Double.isFinite(pos) || pos < 0 || pos > 7 * 86400
                || !timeline.isIntegralNumber() || !timeline.canConvertToLong() || timeline.asLong() < 0)
            return "invalid";
        return redis.getScript(StringCodec.INSTANCE).eval(RScript.Mode.READ_WRITE, commentScript,
            RScript.ReturnType.VALUE, List.of(key(room)), id, text, Double.toString(pos),
            timeline.asText(), member, channel(room));
    }

    static boolean uuid(String value) {
        try { return UUID.fromString(value).toString().equals(value); }
        catch (IllegalArgumentException e) { return false; }
    }

    ObjectNode playlistArgs(String op, JsonNode input) {
        var args = json.createObjectNode();
        String item = input.path("item").asText("");
        switch (op) {
            case "enqueue" -> {
                String source = input.path("source").asText("").strip();
                String title = input.path("title").asText("").strip();
                if (!uuid(item) || !(source.equals("/media/demo.webm") || isPublicFormat(source))
                    || title.isEmpty() || title.codePointCount(0,title.length()) > 80
                    || title.codePoints().anyMatch(Character::isISOControl)) return null;
                args.put("source",source).put("title",title).put("item",item);
            }
            case "moveUp", "moveDown", "removeItem", "playItem" -> {
                if (!uuid(item)) return null;
                args.put("item",item);
            }
            case "ended", "duration" -> {
                double duration = input.path("duration").asDouble(-1);
                if (!input.path("duration").isNumber() || !Double.isFinite(duration) ||
                    duration <= 0 || duration > 7 * 86400) return null;
                args.put("duration",duration);
            }
        }
        args.put("instance",input.path("instance").asText("")).put("queueVersion",input.path("queueVersion").asLong(-1));
        return args;
    }

    JsonNode execute(String room, String op, long version, double position, String member, String token, String viewer, ObjectNode args) throws Exception {
        String message = redis.getScript(StringCodec.INSTANCE).eval(RScript.Mode.READ_WRITE, script,
            RScript.ReturnType.VALUE, List.of(key(room)), op, Long.toString(version),
            Double.toString(position), channel(room), member, token, viewer, args == null ? "{}" : args.toString());
        return json.readTree(message);
    }
}
