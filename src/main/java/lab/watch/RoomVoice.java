package lab.watch;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.util.Base64;
import java.util.List;
import org.redisson.api.RScript;
import org.redisson.api.RedissonClient;
import org.redisson.client.codec.StringCodec;
import org.springframework.stereotype.Component;
import org.springframework.web.socket.WebSocketSession;

/** A short presence lease bounds each voice room. Audio is transient Pub/Sub, never stored. */
@Component
class RoomVoice {
    private final RedissonClient redis;
    private final ObjectMapper json;
    private static final String MEMBERS = """
        local now = tonumber(redis.call('TIME')[1])
        local expired = redis.call('ZRANGEBYSCORE',KEYS[2],'-inf',now)
        for _,id in ipairs(expired) do redis.call('HDEL',KEYS[3],id) end
        redis.call('ZREMRANGEBYSCORE',KEYS[2],'-inf',now)
        if ARGV[1]=='leave' then
            redis.call('ZREM',KEYS[2],ARGV[2])
            redis.call('HDEL',KEYS[3],ARGV[2])
        else
            if redis.call('EXISTS',KEYS[1])==0 then return 'missing' end
            if not redis.call('ZSCORE',KEYS[2],ARGV[2]) and redis.call('ZCARD',KEYS[2])>=8 then return 'full' end
            redis.call('ZADD',KEYS[2],now+25,ARGV[2])
            redis.call('HSET',KEYS[3],ARGV[2],ARGV[3])
            redis.call('EXPIRE',KEYS[2],30)
            redis.call('EXPIRE',KEYS[3],30)
        end
        local members={}
        for _,v in ipairs(redis.call('HVALS',KEYS[3])) do table.insert(members,cjson.decode(v)) end
        local body=cjson.encode({type='voice_roster',members=members})
        if ARGV[1]~='renew' then redis.call('PUBLISH',ARGV[4],body) end
        return body
        """;
    RoomVoice(RedissonClient redis,ObjectMapper json) { this.redis=redis; this.json=json; }
    private String roster(WebSocketSession s,String op,String profile) {
        String room=(String)s.getAttributes().get("room");
        String key="watch:v1:room:"+room;
        return redis.getScript(StringCodec.INSTANCE).eval(RScript.Mode.READ_WRITE,MEMBERS,RScript.ReturnType.VALUE,
            List.of(key,key+":voice:live",key+":voice:profiles"),op,s.getId(),profile,Rooms.channel(room));
    }
    private static class Talker {
        final String profile;
        long renewed=System.nanoTime(), window=renewed;
        int packets;
        Talker(String profile) { this.profile=profile; }
    }
    void leave(WebSocketSession s) {
        if(s.getAttributes().remove("talker")!=null) {
            ((SessionOutbox)s.getAttributes().get("writer")).voiceEnabled(false);
            roster(s,"leave","");
        }
    }
    void handle(WebSocketSession s,JsonNode msg) {
        var writer=(SessionOutbox)s.getAttributes().get("writer");
        var talker=(Talker)s.getAttributes().get("talker");
        String op=msg.path("op").asText();
        if(op.equals("voice_leave")) { leave(s); return; }
        if(op.equals("voice_join") || op.equals("voice_renew")) {
            if(op.equals("voice_renew") && talker==null) return;
            String name=msg.path("name").asText("").strip();
            String viewer=(String)s.getAttributes().getOrDefault("viewer",s.getId());
            if(name.length()>32) return;
            String profile=talker!=null ? talker.profile : json.createObjectNode().put("id",s.getId()).put("viewer",viewer)
                .put("name",name.isEmpty()?"观众 "+viewer.substring(0,4):name).toString();
            String result=roster(s,talker==null?"join":"renew",profile);
            if(result.equals("full") || result.equals("missing")) {
                leave(s);
                writer.reply(json.createObjectNode().put("type","voice_error").put("reason",result).toString(),false);
                return;
            }
            if(talker==null) {
                s.getAttributes().put("talker",new Talker(profile));
                writer.voiceEnabled(true);
                writer.reply(json.createObjectNode().put("type","voice_self").put("id",s.getId()).toString(),false);
            } else talker.renewed=System.nanoTime();
            writer.reply(result,false);
            return;
        }
        if(!op.equals("voice_audio") || talker==null) return;
        long now=System.nanoTime();
        if(now-talker.renewed>25_000_000_000L) {leave(s);return;}
        if(now-talker.window>=1_000_000_000L) {talker.window=now;talker.packets=0;}
        String samples=msg.path("samples").asText("");
        if(++talker.packets>40 || samples.length()!=1708) return;
        try { if(Base64.getDecoder().decode(samples).length!=1280) return; }
        catch(IllegalArgumentException e) {return;}
        String room=(String)s.getAttributes().get("room");
        ObjectNode frame=json.createObjectNode().put("type","voice_audio").put("from",s.getId()).put("samples",samples);
        redis.getTopic(Rooms.channel(room),StringCodec.INSTANCE).publish(frame.toString());
    }
}
