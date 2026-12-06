package lab.watch;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

import java.io.IOException;
import java.net.URI;
import java.util.LinkedHashMap;
import java.util.concurrent.*;

@RestController
class PublicLive {
    private final ObjectMapper json;
    private final Semaphore slots=new Semaphore(3);
    private record Entry(long expires,JsonNode value){}
    private final LinkedHashMap<String,Entry> cache=new LinkedHashMap<>();
    private final OpsMetrics metrics;
    PublicLive(ObjectMapper json, OpsMetrics metrics){this.json=json;this.metrics=metrics;}

    @GetMapping("/api/public-live")
    JsonNode sources(@RequestParam("source") String source) throws Exception {
        MediaSource parsed;
        try{parsed=MediaSource.parse(source);if(!NativeLive.matches(parsed.url()))throw new IllegalArgumentException();}
        catch(IllegalArgumentException e){throw new ResponseStatusException(HttpStatus.BAD_REQUEST);}
        String site=switch(URI.create(parsed.url()).getHost()){
            case "www.huya.com" -> "huya"; case "www.douyu.com" -> "douyu"; case "live.douyin.com" -> "douyin";
            default -> throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        };
        String canonical=parsed.url();
        synchronized(cache){var entry=cache.get(canonical);if(entry!=null && entry.expires()>System.nanoTime()){metrics.provider(site,entry.value().path("variants").isEmpty()?"unavailable":"ok");return entry.value();}}
        if(!slots.tryAcquire()){metrics.provider(site,"busy");throw new ResponseStatusException(HttpStatus.TOO_MANY_REQUESTS);}
        Process process=null;
        try{
            var env=System.getenv();
            if(!env.containsKey("WATCH_RESOLVER_PY") || !env.containsKey("WATCH_RESOLVER_SCRIPT"))
                throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE);
            process=new ProcessBuilder(env.get("WATCH_RESOLVER_PY"),"-B",env.get("WATCH_RESOLVER_SCRIPT"),site,canonical)
                .redirectError(ProcessBuilder.Redirect.DISCARD).start();
            // Drain while the resolver runs: signed variant URLs can exceed OS pipe capacity.
            final var stdout=process.getInputStream();
            var reader=new FutureTask<byte[]>(()->{try(stdout){return stdout.readNBytes(256*1024);}});
            new Thread(reader,"live-resolver-output").start();
            if(!process.waitFor(20,TimeUnit.SECONDS))throw new ResponseStatusException(HttpStatus.GATEWAY_TIMEOUT);
            if(process.exitValue()!=0)throw new ResponseStatusException(HttpStatus.BAD_GATEWAY);
            JsonNode data=json.readTree(reader.get(1,TimeUnit.SECONDS));
            if(data==null || !data.path("variants").isArray())throw new ResponseStatusException(HttpStatus.BAD_GATEWAY);
            synchronized(cache){if(cache.size()>=128)cache.remove(cache.keySet().iterator().next());
                cache.put(canonical,new Entry(System.nanoTime()+TimeUnit.SECONDS.toNanos(data.get("variants").isEmpty()?8:45),data));}
            metrics.provider(site,data.path("variants").isEmpty()?"unavailable":"ok");return data;
        }catch(Exception e){metrics.provider(site,e instanceof ResponseStatusException r && r.getStatusCode().value()==504?"timeout":"error");throw e;}finally{if(process!=null && process.isAlive()){process.descendants().forEach(ProcessHandle::destroyForcibly);process.destroyForcibly();}slots.release();}
    }
}
