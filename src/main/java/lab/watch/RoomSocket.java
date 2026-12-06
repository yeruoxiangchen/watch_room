package lab.watch;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import jakarta.annotation.PreDestroy;
import java.io.IOException;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ConcurrentMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.TimeUnit;
import java.util.function.Consumer;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.web.socket.adapter.NativeWebSocketSession;
import org.redisson.api.RTopic;
import org.redisson.api.RedissonClient;
import org.redisson.client.codec.StringCodec;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import org.springframework.web.socket.*;
import org.springframework.web.socket.handler.*;

@Component
class RoomSocket extends TextWebSocketHandler {
    private static final Logger LOG = LoggerFactory.getLogger(RoomSocket.class);
    private static final Set<String> FINDINGS = Set.of("connecting","missing","disconnected","controlSlow","empty","idle","blocked","external","source","decodeError","buffering","dropping","seeking","observing","playing");
    private static final Set<String> OPS = Set.of("sync", "play", "pause", "seek", "replay", "ready");
    private static final Set<String> PLAYLIST = Set.of("attend","startShow","endShow","handoff","nominateDeputy","cancelDeputy","claimHost","enqueue","moveUp","moveDown","removeItem","playItem","next","voteSkip","ended","duration");
    private final ConcurrentMap<String, Feed> feeds = new ConcurrentHashMap<>();
    private final ScheduledThreadPoolExecutor cleanup = new ScheduledThreadPoolExecutor(1);
    private final Rooms rooms;
    private final RoomVoice voice;
    private final ObjectMapper json;
    private final RedissonClient redis;
    private final String node;
    private final ExecutorService writes = Executors.newFixedThreadPool(2);

    private final PlaybackMetrics mediaMetrics;
    private final OpsMetrics opsMetrics;
    private final ViewerRecovery recovery;

    RoomSocket(ViewerRecovery recovery,OpsMetrics opsMetrics,PlaybackMetrics mediaMetrics,RoomVoice voice, Rooms rooms, ObjectMapper json, RedissonClient redis, @Value("${watch.node:local}") String node) {
        this.recovery=recovery;
        this.mediaMetrics=mediaMetrics;this.opsMetrics=opsMetrics;
        this.voice = voice;
        this.node = node;
        this.rooms = rooms;
        this.json = json;
        this.redis = redis;
        cleanup.setRemoveOnCancelPolicy(true);
    }

    private final class Feed {
        final ConcurrentMap<String, SessionOutbox> members = new ConcurrentHashMap<>();
        final ConcurrentMap<String, SessionOutbox> byMember = new ConcurrentHashMap<>();
        final RTopic topic;
        final int listener;
        ScheduledFuture<?> retirement;
        Feed(String room) {
            topic = redis.getTopic(Rooms.channel(room), StringCodec.INSTANCE);
            listener = topic.addListener(String.class, (channel, body) -> {
                try {
                    JsonNode event = json.readTree(body);
                    if ("comment".equals(event.path("type").asText())) {
                        members.values().forEach(out -> out.comment(body));
                        return;
                    }
                    String type = event.path("type").asText();
                    if (type.startsWith("cast_")) {
                        var recipient = byMember.get(event.path("to").asText());
                        if (recipient != null) recipient.reply(body,false);
                        return;
                    }
                    if (type.startsWith("voice_")) {
                        String sender = event.path("from").asText();
                        members.forEach((id,out) -> {
                            if (!id.equals(sender)) out.voice(body,type.equals("voice_roster"));
                        });
                        return;
                    }
                    var state = event.path("state");
                    long version = state.path("revision").asLong(state.path("version").asLong());
                    members.values().forEach(out -> out.snapshot(version, body));
                } catch (IOException e) { throw new IllegalStateException(e); }
            });
        }
        void retire() { topic.removeListener(listener); }
    }

    @PreDestroy void stopListening() {
        cleanup.shutdownNow();
        feeds.values().forEach(feed -> {
            feed.retire();
            feed.members.values().forEach(SessionOutbox::clear);
        });
        writes.shutdown();
    }

    @Override public void afterConnectionEstablished(WebSocketSession session) throws Exception {
        String path = session.getUri().getPath();
        String room = path.substring(path.lastIndexOf('/') + 1);
        try { if (!UUID.fromString(room).toString().equals(room)) throw new IllegalArgumentException(); }
        catch (IllegalArgumentException e) { session.close(CloseStatus.BAD_DATA); return; }
        var nativeSession = ((NativeWebSocketSession) session).getNativeSession(jakarta.websocket.Session.class);
        nativeSession.setMaxTextMessageBufferSize(32768);
        var remote = nativeSession.getAsyncRemote();
        remote.setSendTimeout(3000);
        SessionOutbox writer = new SessionOutbox(writes, new SessionOutbox.Transport() {
            public void write(String text, Consumer<Boolean> completed) {
                remote.sendText(text, result -> completed.accept(result.isOK()));
            }
            public void close(CloseStatus reason) {
                try { session.close(reason); } catch (IOException ignored) { }
            }
        });
        session.getAttributes().put("room", room);
        session.getAttributes().put("member",UUID.randomUUID().toString());
        session.getAttributes().put("writer", writer);
        // Register before reading so an update between snapshot and subscribe cannot be lost.
        feeds.compute(room, (key, feed) -> {
            if (feed == null) feed = new Feed(room);
            if (feed.retirement != null) feed.retirement.cancel(false);
            feed.members.put(session.getId(), writer);
            feed.byMember.put((String)session.getAttributes().get("member"),writer);
            return feed;
        });
        respond(session, "sync", 0, 0, "", "", null);
    }

    @Override protected void handleTextMessage(WebSocketSession session, TextMessage message) throws Exception {
        JsonNode input;
        try { input = json.readTree(message.getPayload()); }
        catch (IOException e) { session.close(CloseStatus.BAD_DATA); return; }
        String op = input == null ? "" : input.path("op").asText();
        var writer = (SessionOutbox) session.getAttributes().get("writer");
        if (op.startsWith("cast_") && !op.equals("cast_disconnect")) {
            var attrs=session.getAttributes();
            String result=rooms.cast((String)attrs.get("room"),(String)attrs.get("member"),input);
            if(result.equals("ok")){
                if(op.equals("cast_start"))opsMetrics.cast("start");
                if(op.equals("cast_join")){opsMetrics.cast("join");attrs.put("castProgress",0);}
                if(op.equals("cast_leave"))attrs.remove("castProgress");
            }
            attrs.put("castUsed",true);
            if (!result.equals("ok") || op.equals("cast_start")) {
                writer.reply(json.createObjectNode().put("type","cast_receipt").put("op",op)
                    .put("cast",input.path("cast").asText()).put("result",result).toString(),false);
            }
            return;
        }
        if (op.startsWith("voice_")) { voice.handle(session,input); return; }
        if ("sync".equals(op) && input.has("castProgress") && session.getAttributes().get("castProgress") instanceof Integer prior) {
            int value=input.path("castProgress").asInt();
            if(value>prior && value<=2){
                if(prior==0)opsMetrics.cast("connected");
                if(value==2)opsMetrics.cast("first_frame");
                session.getAttributes().put("castProgress",value);
            }
        }
        if ("sync".equals(op) && input.path("comments").asBoolean(false)) writer.enableComments();
        if ("comment".equals(op) || "chat".equals(op)) {
            writer.enableComments();
            String result = rooms.comment((String) session.getAttributes().get("room"), (String)session.getAttributes().get("member"), input);
            String id = input.path("id").asText("");
            // Best-effort feedback must not occupy the reliable playback-receipt queue.
            writer.commentAck(json.createObjectNode().put("type","comment_ack")
                .put("id",id.length() <= 36 ? id : "").put("result",result).toString());
            return;
        }
        if ("sync".equals(op)) {
            String viewer = input.path("viewer").asText("");
            if (Rooms.uuid(viewer)) session.getAttributes().putIfAbsent("viewer",viewer);
        }
        ObjectNode args = null;
        if ("sync".equals(op) && input.path("mediaStats").isObject()) {args=json.createObjectNode();args.set("mediaStats",input.get("mediaStats"));}
        if ("sync".equals(op) && input.path("liveSample").isObject()) {
            if (args == null) args = json.createObjectNode();
            var sample = input.path("liveSample");
            var values = args.putObject("liveSample");
            values.put("instance", sample.path("instance").asText(""));
            values.put("frameAt", sample.path("frameAt").asLong());
            String kind=sample.path("kind").asText("pdt");
            values.put("kind",("edge".equals(kind)||"youtube".equals(kind))?kind:"pdt");
            values.put("program", sample.path("program").asLong());
        }
        if ("sync".equals(op) && input.path("recoveryAck").isObject()) {
            if(args==null)args=json.createObjectNode();
            args.set("recoveryAck",input.get("recoveryAck"));
        }
        if ("sync".equals(op) && input.path("diagnosticReport").asBoolean(false)) {
            if (args==null) args=json.createObjectNode();
            args.put("diagnosticReport",true);
            args.put("reportInstance",input.path("reportInstance").asText(""));
            args.put("supportsRecovery", input.path("supportsRecovery").asBoolean(false));
            String finding=input.path("finding").asText("");
            args.put("finding", FINDINGS.contains(finding)?finding:"unknown");
        }
        if (PLAYLIST.contains(op)) {
            args = rooms.playlistArgs(op, input);
            if (args == null) op = "invalid";
        }
        if ((!OPS.contains(op) && !PLAYLIST.contains(op) && !op.equals("invalid")) || (!op.equals("sync") && !input.path("version").isIntegralNumber())) {
            session.close(CloseStatus.BAD_DATA); return;
        }
        double position = input.path("position").asDouble(-1);
        if (op.equals("seek") && (!input.path("position").isNumber() || !Double.isFinite(position)
            || position < 0 || position > 7 * 86400)) { session.close(CloseStatus.BAD_DATA); return; }
        respond(session, op, input.path("version").asLong(), position, input.path("request").asText(""), input.path("token").asText(""), args);
    }

    private void respond(WebSocketSession session, String op, long version, double pos, String request, String token, ObjectNode args) throws Exception {
        long begin = System.nanoTime();
        ObjectNode reply = (ObjectNode) rooms.execute((String) session.getAttributes().get("room"), op, version, pos, (String)session.getAttributes().get("member"), token,
            (String) session.getAttributes().getOrDefault("viewer",""), args);
        if ("sync".equals(op)) reply.put("snapshotReadMs",(System.nanoTime()-begin)/1_000_000);
        if (!op.equals("sync") && !op.equals("ready")) {
            LOG.debug("room={} node={} op={} expectedVersion={} result={} resultingVersion={}",
                session.getAttributes().get("room"), node, op, version, reply.path("type").asText(),
                reply.path("state").path("version").asLong());
        }
        if ("sync".equals(op) && args!=null && args.path("mediaStats").path("firstFrameMs").canConvertToInt()
                && args.path("mediaStats").path("instance").equals(reply.path("state").path("instance"))
                && !args.path("mediaStats").path("instance").asText().equals(session.getAttributes().get("opsFrame"))) {
            session.getAttributes().put("opsFrame",args.path("mediaStats").path("instance").asText());
            opsMetrics.frame(reply.path("state").path("source").asText());
        }
        if ("sync".equals(op))mediaMetrics.heartbeat((String)session.getAttributes().get("member"),
            args==null?null:args.get("mediaStats"),reply.path("state"),session.getAttributes());
        if ("sync".equals(op)) {
            boolean register=args!=null && args.path("diagnosticReport").asBoolean() && args.path("supportsRecovery").asBoolean()
                    && args.path("reportInstance").equals(reply.path("state").path("instance"));
            if(register)session.getAttributes().put("recoveryEnabled",true);
            if(session.getAttributes().containsKey("recoveryEnabled"))
                recovery.snapshot((String)session.getAttributes().get("room"),(String)session.getAttributes().get("member"),
                    reply,register,args==null?null:args.get("recoveryAck"));
        }
        if (args!=null && args.path("diagnosticReport").asBoolean(false) && reply.has("state")) {
            long now=System.currentTimeMillis();
            long last=(long)session.getAttributes().getOrDefault("diagnosticLogAt",0L);
            if (now-last>=5000 && (!args.path("supportsRecovery").asBoolean() || args.path("reportInstance").equals(reply.path("state").path("instance")))) {
                session.getAttributes().put("diagnosticLogAt",now);
                LOG.info("playback_report node={} room={} instance={} member={} version={} snapshotReadMs={} finding={} recovery={}",
                    node,session.getAttributes().get("room"),reply.path("state").path("instance").asText(),
                    session.getAttributes().get("member"),reply.path("state").path("version").asLong(),
                    reply.path("snapshotReadMs").asLong(),args.path("finding").asText("unknown"),args.path("supportsRecovery").asBoolean());
            }
        }
        reply.put("node", node).put("member",(String)session.getAttributes().get("member"));
        if (!request.isEmpty()) reply.put("request", request);
        ((SessionOutbox) session.getAttributes().get("writer")).reply(reply.toString(),
            "missing".equals(reply.path("type").asText()));
    }

    @Override public void afterConnectionClosed(WebSocketSession session, CloseStatus status) throws Exception {
        String room = (String) session.getAttributes().get("room");
        var writer = (SessionOutbox) session.getAttributes().get("writer");
        if(session.getAttributes().containsKey("recoveryEnabled"))recovery.leave((String)session.getAttributes().get("member"));
        mediaMetrics.leave((String)session.getAttributes().get("member"));
        if (writer != null) { writer.clear(); voice.leave(session); }
        if (room == null) return;
        feeds.computeIfPresent(room, (key, feed) -> {
            feed.members.remove(session.getId());
            feed.byMember.remove((String)session.getAttributes().get("member"));
            if (feed.members.isEmpty() && !cleanup.isShutdown()) {
                feed.retirement = cleanup.schedule(() -> feeds.computeIfPresent(key, (id, current) -> {
                    if (current != feed || !current.members.isEmpty()) return current;
                    current.retire();
                    return null;
                }), 2, TimeUnit.SECONDS);
            }
            return feed;
        });
        if (Boolean.TRUE.equals(session.getAttributes().get("castUsed")))
            rooms.cast(room,(String)session.getAttributes().get("member"),json.createObjectNode().put("op","cast_disconnect"));
        rooms.execute(room, "leave", 0, 0, (String)session.getAttributes().get("member"), "", "", null);
    }
}
