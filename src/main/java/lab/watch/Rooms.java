package lab.watch;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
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
    private final String castScript;

    private final UploadRetention uploads;

    Rooms(RedissonClient redis, ObjectMapper json, UploadRetention uploads) throws Exception {
        this.uploads = uploads;
        this.redis = redis;
        this.json = json;
        script = loadScript("room.lua");
        commentScript = loadScript("comment.lua");
        castScript = loadScript("cast.lua");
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

    record Create(String source, String mode, boolean hostOnly, String title, String name, boolean empty, int partySize, boolean liveHls, boolean fixedRoom) {}

    @PostMapping("/api/rooms")
    ObjectNode create(@RequestBody Create input) throws Exception {
        String source = input.source() == null ? "" : input.source().strip();
        if (source.isEmpty() && !input.empty()) source = "/media/demo.webm";
        MediaSource media;
        try { media = source.isEmpty() ? new MediaSource("","") : MediaSource.parse(source); }
        catch (IllegalArgumentException e) { throw new ResponseStatusException(HttpStatus.BAD_REQUEST,e.getMessage()); }
        if (input.liveHls() && !media.isPlaylist() && !NativeLive.youtubeWatch(media.url()))
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "HLS 直播需要 m3u8 播放列表地址");
        String mode = input.mode() == null ? "screening" : input.mode();
        if (!List.of("friends", "screening").contains(mode))
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "未知观影模式");
        String id = UUID.randomUUID().toString();
        var state = json.createObjectNode().put("room", id).put("source",media.url()).put("embed",media.embed())
            .put("mode",mode).put("hostOnly",input.hostOnly()).put("playing", false).put("position", 0).put("at", 0).put("version", 1);
        if (input.liveHls() || media.platformLive() || media.liveUrl() != null) state.put("liveHls",true);
        if (media.liveUrl() != null) state.put("liveUrl",media.liveUrl());
        String name = input.name()==null ? "" : input.name().strip();
        if (name.codePointCount(0,name.length())>40) throw new ResponseStatusException(HttpStatus.BAD_REQUEST,"房名最多 40 字");
        if (!name.isEmpty()) state.put("name",name);
        String title = input.title()==null ? "" : input.title().strip();
        if (title.codePointCount(0,title.length())>80) throw new ResponseStatusException(HttpStatus.BAD_REQUEST,"片名最多 80 字");
        if (!title.isEmpty()) state.put("title",title);
        if (input.partySize()<0 || input.partySize()>32)
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST,"约定人数最多 32");
        if (input.fixedRoom()) state.put("fixedRoom",true);
        if (input.fixedRoom() || input.partySize()>0) state.put("partySize",Math.max(1,input.partySize())).put("gathering",true);
        String token = UUID.randomUUID().toString();
        if (!token.isEmpty()) state.put("_owner", token);
        boolean saved=uploads.attach(media.url(),()->{
            var bucket=redis.getBucket(key(id), StringCodec.INSTANCE);
            if (input.fixedRoom()) bucket.set(state.toString());
            else bucket.set(state.toString(), Duration.ofDays(1));
            return true;
        },false);
        if(!saved)throw new ResponseStatusException(HttpStatus.GONE,"文件已过期，请重新上传");
        state.remove("_owner");
        if (!token.isEmpty()) state.put("controlToken", token);
        return state;
    }

    @GetMapping("/api/rooms/{id}/preview")
    ObjectNode preview(@PathVariable("id") String id) throws Exception {
        String raw = uuid(id) ? (String)redis.getBucket(key(id),StringCodec.INSTANCE).get() : null;
        if (raw==null) throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        var state=json.readTree(raw);
        var preview=json.createObjectNode();
        for (String field : List.of("name","title","partySize","gathering","source"))
            if (state.has(field)) preview.set(field,state.get(field));
        return preview;
    }

    private String key(String id) { return "watch:v1:room:" + id; }

    @GetMapping("/api/rooms/{id}/comments")
    com.fasterxml.jackson.databind.node.ArrayNode commentHistory(@PathVariable("id") String id) throws Exception {
        if(!uuid(id) || !redis.getBucket(key(id)).isExists())throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        var history=json.createArrayNode();
        for(String row:redis.<String>getList(key(id)+":danmaku:history",StringCodec.INSTANCE).range(0,99))
            history.add(json.readTree(row));
        return history;
    }

    String cast(String room, String member, JsonNode input) {
        String op=input.path("op").asText();
        var args=json.createObjectNode().put("op",op);
        if (!op.equals("cast_disconnect")) {
            if (!uuid(input.path("cast").asText())) return "invalid";
            args.put("cast",input.path("cast").asText());
            args.put("instance",input.path("instance").asText());
            if (op.equals("cast_start")) {
                if (!uuid(input.path("token").asText())) return "forbidden";
                args.put("token",input.path("token").asText());
            }
            if (op.equals("cast_offer") || op.equals("cast_answer")) {
                String sdp=input.path("sdp").asText();
                if (!sdp.startsWith("v=0") || sdp.length()>28000) return "invalid";
                args.put("sdp",sdp);
                if (op.equals("cast_offer")) {
                    if (!uuid(input.path("peer").asText())) return "invalid";
                    args.put("peer",input.path("peer").asText());
                }
            }
        }
        return redis.getScript(StringCodec.INSTANCE).eval(RScript.Mode.READ_WRITE,castScript,
            RScript.ReturnType.VALUE,List.of(key(room)),member,channel(room),args.toString());
    }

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
            timeline.asText(), member, channel(room), Long.toString(input.path("program").asLong(0)),input.path("op").asText());
    }

    static boolean uuid(String value) {
        try { return UUID.fromString(value).toString().equals(value); }
        catch (IllegalArgumentException e) { return false; }
    }

    ObjectNode playlistArgs(String op, JsonNode input) {
        var args = json.createObjectNode();
        String item = input.path("item").asText("");
        switch (op) {
            case "attend" -> {
                String name=input.path("name").asText("").strip();
                String device=input.path("device").asText("");
                if (name.isBlank() || name.codePointCount(0,name.length())>24 || name.codePoints().anyMatch(Character::isISOControl)
                    || !List.of("empty","loading","ready","failed","external").contains(device)) return null;
                args.put("name",name).put("device",device).put("confirmed",input.path("confirmed").asBoolean(false));
            }
            case "handoff", "nominateDeputy" -> {
                String target=input.path("target").asText("");
                if (!uuid(target)) return null;
                args.put("target",target);
            }
            case "enqueue" -> {
                String source = input.path("source").asText("").strip();
                String title = input.path("title").asText("").strip();
                MediaSource media;
                try { media = MediaSource.parse(source); } catch (IllegalArgumentException e) { return null; }
                if (!uuid(item)
                    || title.isEmpty() || title.codePointCount(0,title.length()) > 80
                    || title.codePoints().anyMatch(Character::isISOControl)) return null;
                if (input.path("liveHls").asBoolean(false) || media.platformLive() || media.liveUrl() != null) {
                    if (!media.isPlaylist() && !NativeLive.youtubeWatch(media.url())) return null;
                    args.put("liveHls",true);
                }
                if (media.liveUrl() != null) args.put("liveUrl",media.liveUrl());
                args.put("source",media.url()).put("embed",media.embed()).put("title",title).put("item",item);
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
        var command = (java.util.concurrent.Callable<JsonNode>)()->{
            String message = redis.getScript(StringCodec.INSTANCE).eval(RScript.Mode.READ_WRITE, script,
                RScript.ReturnType.VALUE, List.of(key(room)), op, Long.toString(version),
                Double.toString(position), channel(room), member, token, viewer, args == null ? "{}" : args.toString());
            return json.readTree(message);
        };
        if (!op.equals("enqueue"))return command.call();
        JsonNode result=uploads.attach(args.path("source").asText(),command,null);
        return result!=null?result:execute(room,"invalid",version,position,member,token,viewer,null);
    }
}
