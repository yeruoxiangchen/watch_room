package lab.watch;

import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URI;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;

/** Followers read blocks from one upstream HTTP response. Never splice bytes from different CDN responses. */
final class SharedMediaResponses {
    static final int LIMIT=16*1024*1024, BLOCK=32*1024;
    record Key(URI url,String range) {}
    interface Open {HttpURLConnection get() throws IOException;}
    private final Map<Key,Stream> streams=new LinkedHashMap<>();

    private static long lifetime(HttpURLConnection http) {
        long seconds=Long.MAX_VALUE;
        String policy=http.getHeaderField("Cache-Control");
        if(policy!=null) {
            for(String item:policy.toLowerCase(Locale.ROOT).split(",")) {
                String d=item.strip();
                if(d.startsWith("private") || d.startsWith("no-store") || d.startsWith("no-cache"))return 0;
                if(d.startsWith("max-age=") || d.startsWith("s-maxage=")) {
                    try {seconds=Math.min(seconds,Long.parseLong(d.substring(d.indexOf('=')+1).replace("\"","")));}
                    catch(NumberFormatException e){return 0;}
                }
            }
            try {if(http.getHeaderField("Age")!=null)seconds-=Long.parseLong(http.getHeaderField("Age"));}
            catch(NumberFormatException e){return 0;}
        }
        return Math.max(0,Math.min(20,seconds));
    }

    private static final class Stream {
        final ArrayList<byte[]> blocks=new ArrayList<>();
        int readers,status;
        long length,received;
        volatile long expiry=Long.MAX_VALUE;
        volatile boolean complete,failed;
        String range;
        HttpURLConnection http;
        InputStream input;

        synchronized boolean initialize(Open open) throws IOException {
            if(failed)return false;
            if(status!=0)return true;
            try {
                http=open.get();
                int code=http.getResponseCode();
                length=http.getContentLengthLong();
                long ttl=lifetime(http);
                if((code!=200 && code!=206) || length<1 || length>LIMIT || ttl==0 ||
                    "*".equals(http.getHeaderField("Vary"))) {failed=true;close();return false;}
                range=http.getHeaderField("Content-Range");
                input=http.getInputStream();expiry=System.nanoTime()+ttl*1_000_000_000L;
                status=code;
                return true;
            } catch(IOException e){failed=true;close();throw e;}
        }
        synchronized byte[] block(int i,PlaybackMetrics metrics) throws IOException {
            if(i<blocks.size())return blocks.get(i);
            if(failed)throw new IOException("Upstream stream interrupted");
            if(complete)return null;
            try {
                int want=(int)Math.min(BLOCK,length-received);
                byte[] bytes=input.readNBytes(want);
                metrics.upstreamBytes.add(bytes.length);
                if(bytes.length!=want)throw new IOException("Truncated media response");
                blocks.add(bytes);received+=want;
                if(received==length){complete=true;close();}
                return bytes;
            } catch(IOException e){failed=true;close();throw e;}
        }
        void close(){
            if(http!=null){http.disconnect();http=null;input=null;}
        }
    }

    boolean send(Key key,Open open,HttpServletResponse res,PlaybackMetrics metrics) throws IOException {
        Stream stream;
        boolean hit=false,join=false;
        synchronized(streams) {
            long now=System.nanoTime();
            streams.values().removeIf(s->s.readers==0 && s.expiry<=now);
            stream=streams.get(key);
            if(stream!=null) {
                if(stream.failed || stream.expiry<=now)return false;
                hit=stream.complete;join=!hit;
            } else {
                if(streams.size()==2) {
                    var idle=streams.values().stream().filter(s->s.readers==0).findFirst();
                    if(idle.isEmpty())return false;
                    streams.values().remove(idle.get());
                }
                stream=new Stream();streams.put(key,stream);
            }
            stream.readers++;
        }
        try {
            if(!stream.initialize(open))return false;
            if(hit)metrics.hits.increment();
            if(join)metrics.joins.increment();
            res.setStatus(stream.status);res.setContentType("video/mp4");
            res.setHeader("Cache-Control","private, no-store");
            if(stream.range!=null){res.setHeader("Content-Range",stream.range);res.setHeader("Accept-Ranges","bytes");}
            res.setContentLengthLong(stream.length);
            var out=res.getOutputStream();
            for(int i=0;;i++){
                byte[] bytes=stream.block(i,metrics);
                if(bytes==null)break;
                out.write(bytes);
            }
            return true;
        } finally {
            synchronized(streams) {
                if(--stream.readers==0 && !stream.complete){streams.remove(key);stream.close();}
            }
        }
    }
}
