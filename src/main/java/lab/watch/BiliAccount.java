package lab.watch;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.servlet.http.*;
import org.redisson.api.*;
import org.redisson.client.codec.StringCodec;
import org.springframework.http.*;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;
import javax.crypto.Cipher;
import javax.crypto.spec.*;
import java.net.*;
import java.io.IOException;
import java.security.*;
import java.time.Duration;
import java.util.*;

@RestController
@RequestMapping("/api/bilibili/account")
class BiliAccount {
    record Identity(String scope,String cookies) {}
    private static final String SESSION="__Host-watch-bili", PENDING="__Host-watch-bili-qr";
    private static final Identity GUEST=new Identity("guest","");
    private final RedissonClient redis;
    private final ObjectMapper json;
    private final SecureRandom random=new SecureRandom();
    private final String key=System.getenv("WATCH_BILI_KEY");
    BiliAccount(RedissonClient redis,ObjectMapper json) { this.redis=redis; this.json=json; }

    static HttpURLConnection open(URI uri) throws IOException {
        var c=(HttpURLConnection)uri.toURL().openConnection();
        c.setInstanceFollowRedirects(false);
        c.setConnectTimeout(5000);
        c.setReadTimeout(10000);
        c.setRequestProperty("User-Agent","Mozilla/5.0");
        c.setRequestProperty("Referer","https://www.bilibili.com/");
        c.setRequestProperty("Accept-Encoding","identity");
        return c;
    }
    static JsonNode read(ObjectMapper json,HttpURLConnection c) throws IOException {
        try (var in=c.getInputStream()) {return json.readTree(in);}
        finally {c.disconnect();}
    }
    private RBucket<String> bucket(String type,String id) {
        return redis.getBucket("wr:bili:"+type+":"+id,StringCodec.INSTANCE);
    }
    private String token(HttpServletRequest req,String name) {
        if (req.getCookies()!=null) for (Cookie c:req.getCookies())
            if (name.equals(c.getName()) && c.getValue().matches("[a-f0-9-]{36}")) return c.getValue();
        return "";
    }
    private static void cookie(HttpServletResponse res,String name,String value,long age) {
        res.addHeader("Set-Cookie",ResponseCookie.from(name,value).httpOnly(true).secure(true)
            .sameSite("Strict").path("/").maxAge(age).build().toString());
    }
    private String crypt(String value,String scope,boolean encrypt) {
        if (key==null) throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE,"账号绑定未配置");
        try {
            var cipher=Cipher.getInstance("AES/GCM/NoPadding");
            byte[] iv=new byte[12], data;
            if(encrypt) {random.nextBytes(iv);data=value.getBytes(java.nio.charset.StandardCharsets.UTF_8);}
            else {byte[] raw=Base64.getDecoder().decode(value);iv=Arrays.copyOf(raw,12);data=Arrays.copyOfRange(raw,12,raw.length);}
            cipher.init(encrypt?Cipher.ENCRYPT_MODE:Cipher.DECRYPT_MODE,new SecretKeySpec(Base64.getDecoder().decode(key),"AES"),new GCMParameterSpec(128,iv));
            cipher.updateAAD(scope.getBytes(java.nio.charset.StandardCharsets.US_ASCII));
            byte[] out=cipher.doFinal(data);
            if(!encrypt)return new String(out,java.nio.charset.StandardCharsets.UTF_8);
            byte[] raw=Arrays.copyOf(iv,12+out.length);System.arraycopy(out,0,raw,12,out.length);
            return Base64.getEncoder().encodeToString(raw);
        } catch(GeneralSecurityException e){throw new IllegalStateException("Account credential unavailable",e);}
    }
    Identity identity(HttpServletRequest req) {
        String id=token(req,SESSION);
        if(id.isEmpty()) return GUEST;
        String encrypted=bucket("auth",id).get();
        return encrypted==null ? GUEST : new Identity(id,crypt(encrypted,id,false));
    }
    private JsonNode roomState(String room) throws IOException {
        if(room==null || !room.matches("[a-f0-9-]{36}"))throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        String raw=(String)redis.getBucket("watch:v1:room:"+room,StringCodec.INSTANCE).get();
        if(raw==null)throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        return json.readTree(raw);
    }
    private String instance(JsonNode room){return room.path("instance").asText(room.path("room").asText());}
    private String sharedScope(JsonNode room) throws IOException {
        String raw=bucket("grant",room.path("room").asText()).get();
        if(raw==null)return "";
        var g=json.readTree(raw);
        if(!instance(room).equals(g.path("instance").asText()) ||
            !room.path("_owner").asText().equals(g.path("owner").asText()))return "";
        return g.path("scope").asText();
    }
    @GetMapping("/share/{room}")
    Object sharing(@PathVariable("room") String id,HttpServletRequest req) throws IOException {
        var r=roomState(id);String scope=sharedScope(r);
        String owner=r.path("_owner").asText();
        return Map.of("enabled",!scope.isEmpty() && bucket("auth",scope).isExists(),"instance",instance(r),
            "canManage",!owner.isEmpty() && owner.equals(req.getHeader("X-Watch-Host")));
    }
    @PostMapping("/share/{room}")
    void share(@PathVariable("room") String id,@RequestBody JsonNode choice,HttpServletRequest req) throws IOException {
        mutation(req);var r=roomState(id);
        String owner=r.path("_owner").asText();
        if(owner.isEmpty() || !owner.equals(req.getHeader("X-Watch-Host")))throw new ResponseStatusException(HttpStatus.FORBIDDEN);
        if(!instance(r).equals(choice.path("instance").asText()))throw new ResponseStatusException(HttpStatus.CONFLICT);
        boolean enabled=choice.path("enabled").asBoolean();
        if(!r.path("source").asText().matches("https://(www|live)\\.bilibili\\.com/.*"))throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        var who=identity(req);
        if(enabled && who==GUEST)throw new ResponseStatusException(HttpStatus.UNAUTHORIZED);
        String payload=enabled?json.writeValueAsString(Map.of("scope",who.scope(),"owner",owner,"instance",instance(r))):"";
        Long changed=redis.getScript(StringCodec.INSTANCE).eval(RScript.Mode.READ_WRITE,"""
            local raw=redis.call('GET',KEYS[1])
            if not raw then return 0 end
            local r=cjson.decode(raw)
            if r._owner~=ARGV[1] or (r.instance or r.room)~=ARGV[2] then return 0 end
            if ARGV[3]=='' then redis.call('DEL',KEYS[2])
            else redis.call('SET',KEYS[2],ARGV[3],'EX',86400) end
            return 1
            """,RScript.ReturnType.INTEGER,List.of("watch:v1:room:"+id,"wr:bili:grant:"+id),owner,instance(r),payload);
        if(changed!=1L)throw new ResponseStatusException(HttpStatus.CONFLICT);
    }
    Identity playback(HttpServletRequest req,String expectedSource) throws IOException {
        String id=req.getParameter("sharedRoom");
        if(id==null)return identity(req);
        var r=roomState(id);String scope=sharedScope(r);
        String source=r.path("source").asText();
        // part 1 of a video and the canonical race room alias identify the same media.
        if(source.endsWith("/?p=1"))source=source.substring(0,source.length()-4);
        if(source.equals("https://live.bilibili.com/7734200") && expectedSource.endsWith("/6"))source="https://live.bilibili.com/6";
        if(!source.equals(expectedSource) || !instance(r).equals(req.getParameter("instance")) || scope.isEmpty())
            throw new ResponseStatusException(HttpStatus.FORBIDDEN);
        String value=bucket("auth",scope).get();
        if(value==null)throw new ResponseStatusException(HttpStatus.FORBIDDEN);
        return new Identity(scope,crypt(value,scope,false));
    }
    static String vodSource(String id,int part){return "https://www.bilibili.com/video/"+id+"/"+(part==1?"":"?p="+part);}
    private void mutation(HttpServletRequest req) {
        if (!req.isSecure() || !"1".equals(req.getHeader("X-Watch-Account")))
            throw new ResponseStatusException(HttpStatus.FORBIDDEN,"请通过本站 HTTPS 操作");
    }
    @ModelAttribute void privateResponse(HttpServletResponse res){res.setHeader("Cache-Control","private, no-store");}

    @GetMapping Map<String,Object> status(HttpServletRequest req) throws IOException {
        var who=identity(req);
        if(who==GUEST)return Map.of("bound",false,"expired",!token(req,SESSION).isEmpty());
        var c=open(URI.create("https://api.bilibili.com/x/web-interface/nav"));
        c.setRequestProperty("Cookie",who.cookies());
        var reply=read(json,c);
        if(reply.path("code").asInt()==-101) {
            bucket("auth",who.scope()).delete();return Map.of("bound",false,"expired",true);
        }
        if(reply.path("code").asInt(-1)!=0)throw new IOException("Account status unavailable");
        return Map.of("bound",true,"name",reply.path("data").path("uname").asText());
    }
    @PostMapping("/qr") Map<String,String> qr(HttpServletRequest req,HttpServletResponse res) throws IOException {
        mutation(req);
        if(key==null)throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE);
        var c=open(URI.create("https://passport.bilibili.com/x/passport-login/web/qrcode/generate"));
        var d=read(json,c).path("data");
        String poll=d.path("qrcode_key").asText(), url=d.path("url").asText();
        if(!poll.matches("[A-Za-z0-9_-]{8,128}") || !url.startsWith("https://"))throw new IOException("QR unavailable");
        String id=UUID.randomUUID().toString();
        bucket("qr",token(req,PENDING)).delete();
        bucket("qr",id).set(poll,Duration.ofMinutes(3));cookie(res,PENDING,id,180);
        return Map.of("url",url);
    }
    @PostMapping("/poll") Map<String,String> poll(HttpServletRequest req,HttpServletResponse res) throws IOException {
        mutation(req);
        String pending=token(req,PENDING);
        var challenge=bucket("qr",pending);String code=challenge.get();
        if(code==null)return Map.of("state","expired");
        var c=open(URI.create("https://passport.bilibili.com/x/passport-login/web/qrcode/poll?qrcode_key="+code));
        try(var in=c.getInputStream()) {
            var reply=json.readTree(in);var d=reply.path("data");
            if(reply.path("code").asInt(-1)!=0) throw new IOException("QR poll failed");
            switch(d.path("code").asInt(-1)) {
                case 86101:return Map.of("state","waiting");
                case 86090:return Map.of("state","scanned");
                case 86038:challenge.delete();return Map.of("state","expired");
                case 0:break;
                default:throw new IOException("Unknown QR state");
            }
            var jar=new LinkedHashMap<String,String>();
            c.getHeaderFields().forEach((h,values)->{
                if("set-cookie".equalsIgnoreCase(h))for(String v:values){
                    String[] kv=v.split(";",2)[0].split("=",2);
                    if(kv.length==2 && Set.of("SESSDATA","DedeUserID","DedeUserID__ckMd5","bili_jct").contains(kv[0]))
                        jar.put(kv[0],kv[1]);
                }
            });
            if(jar.getOrDefault("SESSDATA","").isBlank()) throw new IOException("Missing Bilibili login session");
            if(!challenge.compareAndSet(code,null))return Map.of("state","expired");
            String id=UUID.randomUUID().toString();
            String value=String.join("; ",jar.entrySet().stream().map(e->e.getKey()+"="+e.getValue()).toList());
            bucket("auth",id).set(crypt(value,id,true),Duration.ofDays(7));
            bucket("auth",token(req,SESSION)).delete();
            cookie(res,SESSION,id,604800);cookie(res,PENDING,"",0);
            return Map.of("state","bound");
        }finally{c.disconnect();}
    }
    @PostMapping("/logout") void logout(HttpServletRequest req,HttpServletResponse res) {
        mutation(req);bucket("auth",token(req,SESSION)).delete();bucket("qr",token(req,PENDING)).delete();
        cookie(res,SESSION,"",0);cookie(res,PENDING,"",0);
    }
}
