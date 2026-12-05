package lab.watch;

import com.fasterxml.jackson.databind.*;
import jakarta.servlet.http.*;
import java.net.*;
import java.io.*;
import java.util.*;
import java.util.concurrent.ConcurrentHashMap;
import java.time.Duration;
import javax.xml.stream.*;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

@RestController
@RequestMapping("/api/bilibili")
class BiliPlayback {
    private final Bilibili media;
    private final BiliAccount accounts;
    private final ObjectMapper json;
    BiliPlayback(Bilibili media,BiliAccount accounts,ObjectMapper json) {
        this.media=media;this.accounts=accounts;this.json=json;
    }

    // Entries contain signed CDN URLs. Key every entry by the server-side identity
    // and re-check the caller's session on every manifest and byte-range request.
    record Key(String scope,String id,int part) {}
    private record Cached<T>(long until,T value) {}
    private static final class Cache<T> {
        final Map<Key,Cached<T>> values=new ConcurrentHashMap<>();
        final Object[] locks=java.util.stream.Stream.generate(Object::new).limit(32).toArray();
        interface Load<T> {T get() throws IOException;}
        T get(Key k,int seconds,Load<T> load) throws IOException {
            synchronized(locks[Math.floorMod(k.hashCode(),locks.length)]) {
                long now=System.currentTimeMillis();
                var hit=values.get(k);
                if(hit!=null && hit.until>now)return hit.value;
                T value=load.get();
                if(values.size()>=256) {
                    values.entrySet().removeIf(e->e.getValue().until<=now);
                    if(values.size()>=256)values.keySet().stream().findFirst().ifPresent(values::remove);
                }
                values.put(k,new Cached<>(now+seconds*1000L,value));
                return value;
            }
        }
    }
    private final Cache<Vod> vodCache=new Cache<>();
    private final Cache<Live> liveCache=new Cache<>();
    @ModelAttribute void privateResponse(HttpServletResponse r){r.setHeader("Cache-Control","private, no-store");}

    record Choice(String key,int quality,String label,String mime,String codecs,int height,long bandwidth) {}
    record Track(Choice choice,URI url,String index,String initialization,int width,String frameRate) {}
    record Vod(double seconds,Map<String,Track> tracks) {}
    record Route(int qn,String codec,String label,List<URI> urls) {}
    record Live(Map<String,Route> routes) {}
    static final String VOD="/{id:BV[0-9A-Za-z]+|av[0-9]+}/{part:[0-9]+}";
    private Key vodKey(BiliAccount.Identity who,String id,int part) {
        if(!id.matches("BV[0-9A-Za-z]{10}|av[0-9]{1,20}") || part<1 || part>99999)
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        return new Key(who.scope(),id,part);
    }
    private Vod vod(Key key,BiliAccount.Identity who) throws IOException {
        return vodCache.get(key,180,()->{
            String query=(key.id.startsWith("BV")?"bvid=":"aid=")+(key.id.startsWith("BV")?key.id:key.id.substring(2));
            long cid=media.data("/x/web-interface/view?"+query,who).path("pages").path(key.part-1).path("cid").asLong();
            if(cid<=0)throw new IOException("Unknown part");
            var d=media.data("/x/player/playurl?"+query+"&cid="+cid+"&qn=127&fnval=4048&fourk=1",who);
            var dash=d.path("dash");
            var tracks=new LinkedHashMap<String,Track>();
            for(String kind:List.of("video","audio"))for(var t:dash.path(kind)){
                String codec=t.path("codecs").asText(),mime=t.path("mimeType").asText();
                var seg=t.path("SegmentBase");
                String index=seg.path("indexRange").asText(),init=seg.path("Initialization").asText();
                if(!mime.equals(kind+"/mp4") || !index.matches("[0-9]+-[0-9]+") || !init.matches("[0-9]+-[0-9]+"))continue;
                int quality=t.path("id").asInt(),height=t.path("height").asInt();
                String id=kind.charAt(0)+"-"+quality+"-"+t.path("codecid").asInt();
                String label=height+"p";
                for(var f:d.path("support_formats"))if(f.path("quality").asInt()==quality)
                    label=f.path("new_description").asText(label);
                var choice=new Choice(id,quality,label,mime,codec,height,t.path("bandwidth").asLong());
                tracks.putIfAbsent(id,new Track(choice,media.cdn(t.path("baseUrl").asText()),index,init,t.path("width").asInt(),t.path("frameRate").asText()));
            }
            return new Vod(d.path("timelength").asDouble()/1000,tracks);
        });
    }
    @GetMapping(VOD+"/choices")
    Object choices(@PathVariable("id") String id,@PathVariable("part") int part,HttpServletRequest req) throws IOException {
        var who=accounts.playback(req,BiliAccount.vodSource(id,part));var k=vodKey(who,id,part);
        var choices=new ArrayList<Choice>();
        try {
            var e=media.resolve(id,part,who);
            choices.add(new Choice("mp4",e.quality(),"MP4","video/mp4","",0,0));
        }catch(IOException ignored){/* DASH-only sources are supported. */}
        try { for(var t:vod(k,who).tracks.values())choices.add(t.choice); }
        catch(IOException e){if(choices.isEmpty())throw e;}
        if(choices.isEmpty()) throw new ResponseStatusException(HttpStatus.BAD_GATEWAY,"未得到可播轨道");
        return choices;
    }
    private Track track(Vod v,String key){
        var t=v.tracks.get(key);
        if(t==null)throw new ResponseStatusException(HttpStatus.NOT_FOUND,"轨道已变化，请刷新画质");
        return t;
    }
    @GetMapping(value=VOD+"/manifest.mpd",produces="application/dash+xml")
    String manifest(@PathVariable("id") String id,@PathVariable("part") int part,@RequestParam("video") String video,
                    @RequestParam("audio") String audio,HttpServletRequest req) throws Exception {
        var who=accounts.playback(req,BiliAccount.vodSource(id,part));var v=vod(vodKey(who,id,part),who);
        Track image=track(v,video), sound=track(v,audio);
        if(!image.choice.mime.equals("video/mp4") || !sound.choice.mime.equals("audio/mp4"))throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        var out=new StringWriter();var xml=XMLOutputFactory.newFactory().createXMLStreamWriter(out);
        xml.writeStartElement("MPD");xml.writeDefaultNamespace("urn:mpeg:dash:schema:mpd:2011");
        xml.writeAttribute("type","static");xml.writeAttribute("profiles","urn:mpeg:dash:profile:isoff-on-demand:2011");
        xml.writeAttribute("minBufferTime","PT1.5S");
        xml.writeAttribute("mediaPresentationDuration",Duration.ofMillis(Math.round(v.seconds*1000)).toString());
        xml.writeStartElement("Period");xml.writeAttribute("start","PT0S");
        for(var t:List.of(image,sound)){
            var c=t.choice;
            xml.writeStartElement("AdaptationSet");xml.writeAttribute("mimeType",c.mime);
            xml.writeStartElement("Representation");xml.writeAttribute("id",c.key);
            xml.writeAttribute("codecs",c.codecs);xml.writeAttribute("bandwidth",Long.toString(c.bandwidth));
            if(t==image){
                xml.writeAttribute("width",Integer.toString(t.width));xml.writeAttribute("height",Integer.toString(c.height));
                if(t.frameRate.matches("[0-9]+(/[0-9]+)?"))xml.writeAttribute("frameRate",t.frameRate);
            }
            xml.writeStartElement("BaseURL");xml.writeCharacters("track/"+c.key+(req.getParameter("sharedRoom")==null?"":"?sharedRoom="+req.getParameter("sharedRoom")+"&instance="+req.getParameter("instance")));xml.writeEndElement();
            xml.writeStartElement("SegmentBase");xml.writeAttribute("indexRange",t.index);
            xml.writeEmptyElement("Initialization");xml.writeAttribute("range",t.initialization);
            xml.writeEndElement();xml.writeEndElement();xml.writeEndElement();
        }
        xml.writeEndElement();xml.writeEndElement();xml.close();return out.toString();
    }
    @RequestMapping(path=VOD+"/track/{track:[av]-[0-9]+-[0-9]+}",method={RequestMethod.GET,RequestMethod.HEAD})
    void bytes(@PathVariable("id") String id,@PathVariable("part") int part,@PathVariable("track") String track,
               HttpServletRequest req,HttpServletResponse res) throws IOException {
        var who=accounts.playback(req,BiliAccount.vodSource(id,part));var k=vodKey(who,id,part);
        media.send(req,res,()->track(vod(k,who),track).url,()->vodCache.values.remove(k),null,
            track.startsWith("a-")?"audio/mp4":"video/mp4");
    }

    static final String LIVE="/live/{room:[1-9][0-9]*}";
    private JsonNode liveInfo(String room,int q,BiliAccount.Identity who) throws IOException {
        var c=BiliAccount.open(URI.create("https://api.live.bilibili.com/xlive/web-room/v2/index/getRoomPlayInfo?room_id="+room+
            "&protocol=0,1&format=0,1,2&codec=0,1&platform=web&qn="+q));
        c.setRequestProperty("Referer","https://live.bilibili.com/"+room);
        if(!who.cookies().isEmpty())c.setRequestProperty("Cookie",who.cookies());
        var result=BiliAccount.read(json,c);
        if(result.path("code").asInt(-1)!=0)throw new IOException("直播信息暂不可用");
        if(result.path("data").path("live_status").asInt()!=1)throw new ResponseStatusException(HttpStatus.CONFLICT,"直播间尚未开播");
        return result.path("data").path("playurl_info").path("playurl");
    }
    private void routes(JsonNode info,Map<String,Route> found,Set<Integer> advertised) {
        for(var st:info.path("stream"))if("http_hls".equals(st.path("protocol_name").asText()))
            for(var f:st.path("format"))for(var codec:f.path("codec")) {
                String encoding=codec.path("codec_name").asText();
                if(!Set.of("avc","hevc").contains(encoding))continue;
                for(var q:codec.path("accept_qn"))advertised.add(q.asInt());
                int q=codec.path("current_qn").asInt();
                if(q<=0)continue;
                String label=Integer.toString(q);
                for(var d:info.path("g_qn_desc"))if(d.path("qn").asInt()==q)label=d.path("desc").asText(label);
                var urls=new ArrayList<URI>();
                String key=q+"-"+encoding;
                if(found.containsKey(key))urls.addAll(found.get(key).urls);
                for(var u:codec.path("url_info"))try{
                    URI uri=media.cdn(u.path("host").asText()+codec.path("base_url").asText()+u.path("extra").asText());
                    if(!urls.contains(uri))urls.add(uri);
                }catch(IOException | IllegalArgumentException ignored){}
                if(!urls.isEmpty())found.put(key,new Route(q,encoding,label,urls));
            }
    }
    private Live live(String room,BiliAccount.Identity who) throws IOException {
        if(room.length()>19)throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        return liveCache.get(new Key(who.scope(),room,0),45,()->{
            var found=new LinkedHashMap<String,Route>();
            var advertised=new TreeSet<Integer>(Comparator.reverseOrder());
            routes(liveInfo(room,10000,who),found,advertised);
            for(int q:advertised.stream().limit(10).toList()){
                if(q==10000 || found.containsKey(q+"-avc") && found.containsKey(q+"-hevc"))continue;
                try {routes(liveInfo(room,q,who),found,new HashSet<>());}catch(IOException ignored){}
            }
            if(found.isEmpty())throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY,"此房间未提供兼容 HLS 线路");
            return new Live(found);
        });
    }
    @GetMapping(LIVE+"/choices")
    Object liveChoices(@PathVariable("room") String room,HttpServletRequest req,HttpServletResponse res) throws IOException {
        var who=accounts.playback(req,"https://live.bilibili.com/"+room);
        String identity=who.cookies().isEmpty()?"guest":req.getParameter("sharedRoom")==null?"self":"host";
        res.setHeader("X-Watch-Playback-Identity",identity);
        return live(room,who).routes.values().stream().sorted(Comparator.comparingInt(Route::qn).reversed().thenComparing(Route::codec)).map(r->Map.of("quality",r.qn,"label",r.label,"codec",r.codec)).toList();
    }
    @GetMapping(LIVE+"/index.m3u8")
    void playlist(@PathVariable("room") String room,@RequestParam(name="quality",defaultValue="0") int q,
                  @RequestParam(name="codec",defaultValue="avc") String codec,HttpServletRequest req,HttpServletResponse res) throws IOException {
        var who=accounts.playback(req,"https://live.bilibili.com/"+room);var result=live(room,who);
        var route=q==0?result.routes.values().stream().filter(r->r.codec.equals(codec)).max(Comparator.comparingInt(Route::qn)).orElse(null):result.routes.get(q+"-"+codec);
        if(route==null)throw new ResponseStatusException(HttpStatus.CONFLICT,"当前身份没有该画质");
        // Prefer a route carrying the common program clock. Clients without it
        // can still play and explicitly display their local-only sync status.
        URI fallback=null;
        for(var url:route.urls)try{
            int state=media.liveManifest(url,room);
            if(state==2){res.sendRedirect(url.toASCIIString());return;}
            if(state==1 && fallback==null)fallback=url;
        }catch(IOException ignored){}
        if(fallback!=null){res.sendRedirect(fallback.toASCIIString());return;}
        liveCache.values.remove(new Key(who.scope(),room,0));
        throw new ResponseStatusException(HttpStatus.BAD_GATEWAY,"直播线路暂不可用");
    }
}
