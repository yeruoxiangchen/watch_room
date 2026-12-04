package lab.watch;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.net.HttpURLConnection;
import java.net.URI;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.Semaphore;
import org.springframework.web.bind.annotation.*;

@RestController
class Bilibili {
    private final SharedMediaResponses shared=new SharedMediaResponses();
    private final boolean shareRanges;
    private final ObjectMapper json;
    private final Semaphore streams = new Semaphore(32);
    record Entry(URI url, long expires,long length,int quality) {}
    private final Map<String,Entry> cache = new LinkedHashMap<>(64,.75f,true);
    private final PlaybackMetrics metrics;
    private final BiliAccount accounts;
    Bilibili(ObjectMapper json,PlaybackMetrics metrics,BiliAccount accounts,
             @org.springframework.beans.factory.annotation.Value("${watch.share-bili-ranges:true}") boolean shareRanges) {
        this.accounts=accounts;this.json=json;this.metrics=metrics;this.shareRanges=shareRanges;
    }

    private HttpURLConnection open(URI uri) throws IOException {return BiliAccount.open(uri);}
    JsonNode data(String path,BiliAccount.Identity identity) throws IOException {
        var http=open(URI.create("https://api.bilibili.com"+path));
        if (!identity.cookies().isEmpty()) http.setRequestProperty("Cookie",identity.cookies());
        var result=BiliAccount.read(json,http);
        if (result.path("code").asInt(-1)!=0) throw new IOException("Video unavailable");
        return result.path("data");
    }
    @GetMapping("/api/bilibili/live/{id:[1-9][0-9]{0,18}}/player")
    void livePlayer(@PathVariable("id") String id, HttpServletResponse response) throws IOException {
        var api = open(URI.create("https://api.live.bilibili.com/room/v1/Room/room_init?id=" + id));
        response.setHeader("Cache-Control", "no-store");
        String message;
        int status;
        try (var input = api.getInputStream()) {
            JsonNode reply = json.readTree(input);
            var room = reply.path("data");
            long canonicalId = room.path("room_id").asLong();
            if (reply.path("code").asInt(-1) == 0 && canonicalId > 0) {
                if (room.path("live_status").asInt() != 0) {
                    response.sendRedirect("https://www.bilibili.com/blackboard/live/live-activity-player.html?cid="
                        + canonicalId + "&autoplay=1&muted=1");
                    return;
                }
                message = "主播尚未开播，可在开播后刷新房间。";
                status = 200;
            } else {
                message = "B 站未返回直播间信息，请核对房间号或到原站查看。";
                status = 502;
            }
        } catch (IOException e) {
            message = "暂时无法连接 B 站，可刷新重试或到原站观看。";
            status = 502;
        } finally {
            api.disconnect();
        }
        response.setStatus(status);
        response.setContentType("text/plain;charset=UTF-8");
        response.getWriter().write(message);
    }

    URI cdn(String url) throws IOException {
        URI uri = URI.create(url);
        String host = uri.getHost()==null ? "" : uri.getHost().toLowerCase(Locale.ROOT);
        if (!"https".equals(uri.getScheme()) || uri.getUserInfo()!=null || uri.getPort()!=-1 ||
            !(host.endsWith(".bilivideo.com") || host.endsWith(".bilivideo.cn")))
            throw new IOException("Unsupported media host");
        return uri;
    }

    int liveManifest(URI candidate,String room) throws IOException {
        var probe=open(candidate);
        probe.setRequestProperty("Referer","https://live.bilibili.com/"+room);
        probe.setConnectTimeout(1500);
        probe.setReadTimeout(2000);
        try (var input=probe.getInputStream()) {
            if (probe.getResponseCode()!=200) return 0;
            var manifest=new String(input.readNBytes(32768),java.nio.charset.StandardCharsets.UTF_8);
            if (!manifest.startsWith("#EXTM3U") || manifest.contains("#EXT-X-ENDLIST")) return 0;
            return manifest.contains("#EXT-X-PROGRAM-DATE-TIME:") ? 2 : 1;
        } finally { probe.disconnect(); }
    }

    private final Object[] resolverLocks=java.util.stream.Stream.generate(Object::new).limit(32).toArray();
    Entry resolve(String id,int part,BiliAccount.Identity who) throws IOException {
        int slot=Math.floorMod(31*id.hashCode()+part,resolverLocks.length);
        synchronized(resolverLocks[slot]) {return resolveOnce(id,part,who);}
    }

    private Entry resolveOnce(String id, int part,BiliAccount.Identity who) throws IOException {
        String key = who.scope()+"/"+id+"/"+part;
        synchronized (cache) {
            var entry = cache.get(key);
            if (entry != null && entry.expires > Instant.now().getEpochSecond()) return entry;
        }
        String query = id.startsWith("BV") ? "bvid="+id : "aid="+id.substring(2);
        var page = data("/x/web-interface/view?"+query,who).path("pages").path(part-1);
        long cid = page.path("cid").asLong();
        if (cid <= 0) throw new IOException("Unknown video part");
        // The anonymous endpoint may return a lower quality than requested.
        // A progressive MP4 can be labelled mp4720 or mp4hd as well as mp4.
        var urlQuery = "/x/player/playurl?"+query+"&cid="+cid+"&fnval=1&platform=html5&qn=";
        JsonNode file = null;
        int actual = 0;
        for (int quality : new int[]{80, 64, 16}) {
            var result = data(urlQuery+quality,who);
            var files = result.path("durl");
            if (result.path("format").asText().startsWith("mp4") && files.isArray() && files.size()==1) {
                actual=result.path("quality").asInt();
                file = files.get(0);
                break;
            }
        }
        if (file == null) throw new IOException("No public progressive MP4");
        URI url = cdn(file.path("url").asText());
        synchronized (cache) {
            var entry=new Entry(url,Instant.now().getEpochSecond()+300,file.path("size").asLong(),actual);
            cache.put(key,entry);
            if (cache.size()>256) cache.remove(cache.keySet().iterator().next());
            return entry;
        }
    }

    private HttpURLConnection media(URI uri, String range, String method, String ifRange) throws IOException {
        for (int i=0;i<4;i++) {
            var http = open(uri);
            try {
                http.setRequestMethod(method);
                if (range!=null) http.setRequestProperty("Range",range);
                if (ifRange!=null) http.setRequestProperty("If-Range",ifRange);
                int status = http.getResponseCode();
                if (status<300 || status>=400) return http;
                uri = cdn(uri.resolve(http.getHeaderField("Location")).toString());
            } catch (IOException | RuntimeException e) { http.disconnect(); throw e; }
            http.disconnect();
        }
        throw new IOException("Too many redirects");
    }

    private boolean reusableSize(String range,long size) {
        if(size<=0)return false;
        if(range==null)return size<=SharedMediaResponses.LIMIT;
        String[] bounds=range.substring(6).split("-",-1);
        try {
            if(bounds[0].isEmpty())return false;
            long start=Long.parseLong(bounds[0]);
            long end=bounds[1].isEmpty()?size-1:Math.min(size-1,Long.parseLong(bounds[1]));
            return start<=end && end-start<SharedMediaResponses.LIMIT;
        } catch(NumberFormatException e){return false;}
    }

    private void copy(java.io.InputStream input,java.io.OutputStream out) throws IOException {
        byte[] buffer=new byte[32768];
        for(int count;(count=input.read(buffer))!=-1;) {
            metrics.upstreamBytes.add(count);out.write(buffer,0,count);
        }
    }

    @RequestMapping(path="/api/bilibili/{id}/{part}/media", method={RequestMethod.GET,RequestMethod.HEAD})
    void stream(@PathVariable("id") String id, @PathVariable("part") int part, HttpServletRequest req, HttpServletResponse res) throws IOException {
        if (!id.matches("BV[A-Za-z0-9]{10}|av[0-9]{1,20}") || part<1 || part>99999) {res.sendError(400);return;}
        var who=accounts.playback(req,BiliAccount.vodSource(id,part));
        send(req,res,()->resolve(id,part,who).url(),()->{synchronized(cache){cache.remove(who.scope()+"/"+id+"/"+part);}},
            who.cookies().isEmpty()?()->resolve(id,part,who):null,"video/mp4");
    }
    interface Url { URI get() throws IOException; }
    interface CachedEntry { Entry get() throws IOException; }
    void send(HttpServletRequest req,HttpServletResponse res,Url url,Runnable invalidate,CachedEntry cached,String mime) throws IOException {
        String range = req.getHeader("Range");
        if (range!=null && !range.matches("bytes=(?:[0-9]{1,19}-[0-9]{0,19}|-[0-9]{1,19})")) {res.sendError(416);return;}
        metrics.requests.increment();
        if (!streams.tryAcquire()) {metrics.rejected.increment();res.sendError(503);return;}
        metrics.peak.accumulateAndGet(metrics.active.incrementAndGet(),Math::max);
        HttpURLConnection upstream=null;
        try {
            if(cached!=null && shareRanges && "GET".equals(req.getMethod()) && req.getHeader("If-Range")==null) {
                Entry entry=cached.get();
                if(reusableSize(range,entry.length()) && shared.send(new SharedMediaResponses.Key(entry.url(),range),
                    ()->media(entry.url(),range,"GET",null),res,metrics))return;
            }
            for (int attempt=0;attempt<2;attempt++) {
                upstream = media(url.get(),range,req.getMethod(),req.getHeader("If-Range"));
                int code = upstream.getResponseCode();
                if (attempt==1 || (code!=403 && code!=410)) break;
                upstream.disconnect();
                invalidate.run();
            }
            int status = upstream.getResponseCode();
            if (status!=200 && status!=206 && status!=416) throw new IOException("Source unavailable");
            res.setStatus(status);
            res.setHeader("Cache-Control","private, no-store");
            res.setContentType(mime);
            for (String header : new String[]{"Accept-Ranges","Content-Range","Content-Length"}) {
                String value=upstream.getHeaderField(header);
                if (value!=null && (status!=416 || !header.equals("Content-Length"))) res.setHeader(header,value);
            }
            if (status!=416 && req.getMethod().equals("GET"))
                try (var input=upstream.getInputStream()) {
                    copy(input,res.getOutputStream());
                }
        } catch (IOException | IllegalArgumentException e) {
            if (!res.isCommitted()) { res.reset(); res.sendError(502,"当前无法读取该媒体轨道"); }
            else throw e;
        } finally {
            if (upstream!=null) upstream.disconnect();
            metrics.active.decrementAndGet();
            streams.release();
        }
    }
}
