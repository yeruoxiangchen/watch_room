package lab.watch;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.LongAdder;
import org.springframework.stereotype.Component;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.filter.OncePerRequestFilter;

/** Only fixed provider/event names reach the monitoring endpoint. */
@RestController
class OpsMetrics {
    private final PlaybackMetrics media;
    private final Map<String,LongAdder> counts=new ConcurrentHashMap<>();
    OpsMetrics(PlaybackMetrics media){this.media=media;}
    void provider(String platform,String outcome){
        increment("watch_source_total{platform=\""+platform+"\",outcome=\""+outcome+"\"}");
    }
    void cast(String stage){increment("watch_cast_total{stage=\""+stage+"\"}");}
    void frame(String source){
        String platform=source.contains("huya.com/")?"huya":source.contains("douyu.com/")?"douyu":
            source.contains("douyin.com/")?"douyin":source.contains("bilibili.com/")?"bilibili":
            source.contains("youtube.com/")?"youtube":"other";
        increment("watch_first_frame_total{platform=\""+platform+"\"}");
    }
    private void increment(String key){counts.computeIfAbsent(key,k->new LongAdder()).increment();}
    @GetMapping(value="/internal/metrics",produces="text/plain;version=0.0.4")
    String metrics(){
        var out=new StringBuilder();
        counts.forEach((k,v)->out.append(k).append(' ').append(v.sum()).append('\n'));
        media.snapshot().forEach((k,v)->{if(v instanceof Number)
            out.append("watch_media_").append(k).append(' ').append(v).append('\n');});
        String release=System.getenv().getOrDefault("WATCH_RELEASE","legacy");
        out.append("watch_build_info{release=\"").append(release.replaceAll("[^A-Za-z0-9_.-]","_")).append("\"} 1\n");
        return out.toString();
    }
}

@Component
class BiliChoiceMetrics extends OncePerRequestFilter {
    private final OpsMetrics metrics;
    BiliChoiceMetrics(OpsMetrics metrics){this.metrics=metrics;}
    protected boolean shouldNotFilter(HttpServletRequest r){
        return !r.getRequestURI().startsWith("/api/bilibili/") || !r.getRequestURI().endsWith("/choices");
    }
    protected void doFilterInternal(HttpServletRequest r,HttpServletResponse s,FilterChain chain) throws ServletException,IOException {
        try {chain.doFilter(r,s);}
        catch (ServletException|IOException|RuntimeException e){metrics.provider("bilibili","error");throw e;}
        int code=s.getStatus();
        metrics.provider("bilibili",code<400?"ok":code>=500?"error":"unavailable");
    }
}
