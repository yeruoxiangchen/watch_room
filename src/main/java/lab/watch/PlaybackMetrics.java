package lab.watch;

import com.fasterxml.jackson.databind.JsonNode;
import java.util.*;
import java.util.concurrent.atomic.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.web.bind.annotation.*;

@RestController
class PlaybackMetrics {
    final LongAdder upstreamBytes=new LongAdder(), requests=new LongAdder(), rejected=new LongAdder();
    final LongAdder hits=new LongAdder(), joins=new LongAdder();
    final AtomicInteger active=new AtomicInteger(), peak=new AtomicInteger();
    private final LongAdder roomConnections=new LongAdder();
    private final String node;
    private final Map<String,Long> players=new HashMap<>();
    private final ArrayDeque<Integer> firstFrames=new ArrayDeque<>();
    PlaybackMetrics(@Value("${watch.node:local}") String node) {this.node=node;}

    synchronized void heartbeat(String member,JsonNode stats,JsonNode state,Map<String,Object> session) {
        if (state.has("room") && session.putIfAbsent("countedRoomJoin",true)==null) roomConnections.increment();
        if(stats==null || state.path("source").asText().isEmpty()
            || !state.path("instance").asText().equals(stats.path("instance").asText())) {
            players.remove(member);return;
        }
        if(stats.path("playing").asBoolean())players.put(member,System.currentTimeMillis());
        else players.remove(member);
        int ms=stats.path("firstFrameMs").asInt(-1);
        String instance=state.path("instance").asText();
        if(stats.path("firstFrameMs").isIntegralNumber() && ms>=0 && ms<=300000 && !instance.equals(session.get("measuredFilm"))) {
            session.put("measuredFilm",instance);
            if(firstFrames.size()==256)firstFrames.removeFirst();
            firstFrames.add(ms);
        }
    }
    synchronized void leave(String member) {players.remove(member);}

    @GetMapping("/internal/media-metrics")
    synchronized Map<String,Object> snapshot() {
        long cutoff=System.currentTimeMillis()-20000;
        players.values().removeIf(at->at<cutoff);
        var frames=firstFrames.stream().sorted().toList();
        var result=new LinkedHashMap<String,Object>();
        result.put("roomConnections",roomConnections.sum());result.put("node",node);result.put("playingClients",players.size());
        result.put("activeMediaRequests",active.get());result.put("peakMediaRequests",peak.get());
        result.put("completeResponseHits",hits.sum());result.put("joinedMediaResponses",joins.sum());
        result.put("mediaRequests",requests.sum());result.put("busyResponses",rejected.sum());
        result.put("upstreamMediaBytes",upstreamBytes.sum());
        result.put("firstFrameSamples",frames.size());
        result.put("firstFrameP95Ms",frames.isEmpty()?null:frames.get((95*frames.size()+99)/100-1));
        return result;
    }
}
