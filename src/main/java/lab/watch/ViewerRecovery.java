package lab.watch;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Map;
import java.util.Set;
import java.util.HashMap;

/** Commands are attached only to a fresh snapshot sent back to the reporting WebSocket. */
@RestController
class ViewerRecovery {
    private static final Set<String> ACTIONS = Set.of("resync","reload","resume","signin");
    private static final Set<String> END = Set.of("verified","failed","stale","offline","unsupported","timeout");
    private static final Set<String> ACK = Set.of("received","waiting_user","verified","failed","stale","unsupported","timeout");
    private final String key = System.getenv().getOrDefault("WATCH_RECOVERY_KEY","");
    private final Map<String,Viewer> viewers = new HashMap<>();
    private final Map<String,Job> jobs = new HashMap<>();
    record Command(String id,String room,String member,String instance,String action,long until) {}
    private static final class Job {
        final Command cmd;
        String status="queued";
        Map<String,Long> evidence=Map.of();
        Job(Command cmd){this.cmd=cmd;}
        void expire(){if (!END.contains(status) && System.currentTimeMillis()>=cmd.until()) status="timeout";}
    }
    private static final class Viewer {
        final String room;
        String instance;
        Job job;
        Viewer(String room,String instance){this.room=room;this.instance=instance;}
    }
    @PostMapping("/internal/recovery")
    synchronized Map<String,Object> dispatch(@RequestHeader(value="X-Watch-Recovery",defaultValue="") String supplied,
                                             @RequestBody Command cmd) {
        if(key.isEmpty() || !MessageDigest.isEqual(key.getBytes(StandardCharsets.UTF_8),supplied.getBytes(StandardCharsets.UTF_8)))
            throw new ResponseStatusException(HttpStatus.FORBIDDEN);
        long now=System.currentTimeMillis();
        jobs.entrySet().removeIf(e->e.getValue().cmd.until()<now-180000);
        if(cmd.id()==null || cmd.member()==null || cmd.room()==null || cmd.instance()==null || cmd.action()==null || !Rooms.uuid(cmd.id()) || !Rooms.uuid(cmd.member()) || !Rooms.uuid(cmd.room()) || cmd.instance().length()>64
                || !ACTIONS.contains(cmd.action()) || cmd.until()>now+125000) throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        Job known=jobs.get(cmd.id());
        if(known!=null) {
            if(!known.cmd.equals(cmd)) throw new ResponseStatusException(HttpStatus.CONFLICT);
            known.expire();return Map.of("status",known.status,"evidence",known.evidence);
        }
        if(cmd.until()<=now)return Map.of("status","timeout");
        Viewer v=viewers.get(cmd.member());
        if(v==null || !v.room.equals(cmd.room()))return Map.of("status","offline");
        if(!v.instance.equals(cmd.instance()))return Map.of("status","stale");
        if(v.job!=null){v.job.expire();if(!END.contains(v.job.status))return Map.of("status","busy");}
        v.job=new Job(cmd);jobs.put(cmd.id(),v.job);
        return Map.of("status","queued");
    }
    synchronized void snapshot(String room,String member,ObjectNode reply,boolean report,JsonNode ack){
        String instance=reply.path("state").path("instance").asText();
        if(instance.isEmpty())return;
        Viewer v=report ? viewers.computeIfAbsent(member,k->new Viewer(room,instance)) : viewers.get(member);
        if(v==null)return;
        v.instance=instance;
        Job job=v.job;
        if(job==null)return;
        job.expire();
        if(END.contains(job.status)){
            if(ack!=null && job.cmd.id().equals(ack.path("id").asText()))reply.put("recoveryConsumed",job.cmd.id());
            return;
        }
        if(!instance.equals(job.cmd.instance())){job.status="stale";return;}
        if(ack!=null && job.cmd.id().equals(ack.path("id").asText())){
            String next=ack.path("status").asText();
            if(next.equals("verified")) {
                JsonNode e=ack.path("evidence"), state=reply.path("state");
                long window=e.path("windowMs").asLong(-1), advance=e.path("advanceMs").asLong(-1);
                long pos=e.path("positionMs").asLong(-1), drift=e.path("driftMs").asLong(Long.MAX_VALUE);
                boolean live=state.path("liveHls").asBoolean();
                boolean running=live?!state.path("livePaused").asBoolean():state.path("playing").asBoolean() &&
                        reply.path("now").asLong()>=state.path("at").asLong();
                boolean measureDrift=!live || job.cmd.action().equals("resync");
                int tolerance=live?1500:350;
                if(e.path("version").asLong(-1)!=state.path("version").asLong() || !e.path("running").isBoolean()
                        || e.path("running").asBoolean()!=running || window<750 || window>110000 || pos<0
                        || (running && advance<350) || (measureDrift && (drift < -tolerance || drift>tolerance))) {
                    next="failed";
                }else{
                    job.evidence=measureDrift ? Map.of("windowMs",window,"advanceMs",advance,"positionMs",pos,"driftMs",drift)
                            : Map.of("windowMs",window,"advanceMs",advance,"positionMs",pos);
                }
            }
            if(ACK.contains(next) && !(next.equals("received") && job.status.equals("waiting_user")))job.status=next;
        }
        if(END.contains(job.status))reply.put("recoveryConsumed",job.cmd.id());
        else reply.putObject("recovery").put("id",job.cmd.id()).put("action",job.cmd.action())
                .put("member",member).put("instance",instance).put("until",job.cmd.until());
    }
    synchronized void leave(String member){
        Viewer v=viewers.remove(member);
        if(v!=null && v.job!=null && !END.contains(v.job.status))v.job.status="offline";
    }
}
