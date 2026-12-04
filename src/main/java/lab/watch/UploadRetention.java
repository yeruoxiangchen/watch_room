package lab.watch;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.net.URI;
import java.nio.file.*;
import java.util.HashSet;
import java.util.Set;
import java.util.concurrent.Callable;
import java.util.regex.Pattern;
import org.redisson.api.*;
import org.redisson.client.codec.StringCodec;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

@Component
class UploadRetention {
    private static final Pattern NAME=Pattern.compile("[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}\\.(mp4|webm)");
    private final RedissonClient redis;
    private final ObjectMapper json;
    private final Path files;
    private final long grace;
    private final RLock lock;
    private final RScoredSortedSet<String> orphans;

    UploadRetention(RedissonClient redis,ObjectMapper json,@Value("${watch.media}") String media,
                    @Value("${watch.upload-grace-ms:86400000}") long grace) {
        if(grace<=0) throw new IllegalArgumentException("Upload grace must be positive");
        this.redis=redis;this.json=json;this.grace=grace;
        files=Path.of(media).resolve("uploads");
        lock=redis.getLock("watch:uploads:references-lock");
        orphans=redis.getScoredSortedSet("watch:uploads:orphan-since",StringCodec.INSTANCE);
    }

    private String filename(String source) {
        if(source==null || !source.contains("/media/") && !source.contains("%")) return null;
        try {
            var path=Path.of(URI.create(source).getPath()).normalize();
            if(!Path.of("/media/uploads").equals(path.getParent())) return null;
            String name=path.getFileName().toString();
            return NAME.matcher(name).matches()?name:null;
        } catch(IllegalArgumentException e) {return null;}
    }

    <T> T attach(String source,Callable<T> action,T missing) throws Exception {
        String name=filename(source);
        if(name==null)return action.call();
        lock.lock();
        try {
            if(!Files.isRegularFile(files.resolve(name),LinkOption.NOFOLLOW_LINKS) && source.startsWith("/"))return missing;
            T result=action.call();
            if (!(result instanceof JsonNode reply) || !reply.has("type") || "state".equals(reply.path("type").asText()))
                orphans.remove(name);
            return result;
        } finally {lock.unlock();}
    }

    @Scheduled(initialDelayString="${watch.upload-sweep-ms:600000}",fixedDelayString="${watch.upload-sweep-ms:600000}")
    public void sweep() throws IOException {
        if(!lock.tryLock())return;
        try {
            Set<String> used=new HashSet<>();
            for(String key:redis.getKeys().getKeysByPattern("watch:v1:room:????????-????-????-????-????????????")) {
                String raw=(String)redis.getBucket(key,StringCodec.INSTANCE).get();
                if(raw==null)continue;
                var room=json.readTree(raw);
                used.add(filename(room.path("source").asText()));
                for(var item:room.path("queue"))used.add(filename(item.path("source").asText()));
            }
            long now=System.currentTimeMillis();
            int retained=0,pending=0,removed=0;
            try(var entries=Files.newDirectoryStream(files)) {
                for(Path path:entries) {
                    String name=path.getFileName().toString();
                    if(!NAME.matcher(name).matches() || !Files.isRegularFile(path,LinkOption.NOFOLLOW_LINKS))continue;
                    if(used.contains(name)) {orphans.remove(name);retained++;continue;}
                    Double since=orphans.getScore(name);
                    if(since==null)orphans.add(now,name);
                    else if(now-since>=grace) {
                        Files.deleteIfExists(path);orphans.remove(name);removed++;continue;
                    }
                    pending++;
                }
            }
            var report=json.createObjectNode().put("at",now).put("referenced",retained)
                .put("inGrace",pending).put("removed",removed);
            redis.getBucket("watch:uploads:last-sweep",StringCodec.INSTANCE).set(report.toString());
        } finally {lock.unlock();}
    }
}
