package lab.watch;

import java.net.URI;
import java.util.Locale;
import java.util.regex.Pattern;

/** Derives embed URLs only from recognized public watch-page formats. */
record MediaSource(String url, String embed, String liveUrl) {
    MediaSource(String url, String embed) { this(url, embed, null); }

    private static final Pattern UPLOAD = Pattern.compile("/media/uploads/[0-9a-f-]{36}\\.(mp4|webm)");
    private static final Pattern BILI = Pattern.compile("/video/(BV[0-9A-Za-z]{10}|av[0-9]+)/?");
    private static final Pattern TENCENT = Pattern.compile("/(?:x/(?:cover/[^/]+/|page/)|page/[a-zA-Z0-9/]+/)([a-zA-Z0-9]{11})\\.html");
    boolean platformLive() { return NativeLive.matches(url); }
    boolean isPlaylist() {
        return platformLive() || liveUrl != null || (!url.isEmpty() && embed.isEmpty() && URI.create(url).getPath().toLowerCase(Locale.ROOT).endsWith(".m3u8"));
    }

    static MediaSource parse(String input) {
        if (input.equals("/api/live-clock/index.m3u8") || input.equals("/media/demo.webm") || input.equals("/media/sintel.mp4") || UPLOAD.matcher(input).matches())
            return new MediaSource(input, "");
        URI uri = URI.create(input);
        if (input.length()>2048 || uri.getHost()==null || uri.getUserInfo()!=null ||
            !("https".equalsIgnoreCase(uri.getScheme()) || "http".equalsIgnoreCase(uri.getScheme())))
            throw new IllegalArgumentException("请输入视频链接");
        String host = uri.getHost().toLowerCase(Locale.ROOT);
        MediaSource domestic=NativeLive.parse(host,uri.getRawPath());
        if(domestic!=null)return domestic;
        if (host.equals("youtu.be") || host.equals("youtube.com") || host.equals("www.youtube.com") ||
            host.equals("m.youtube.com") || host.equals("www.youtube-nocookie.com")) {
            String path=uri.getPath();
            String id="";
            if(host.equals("youtu.be")) id=path.substring(Math.min(1,path.length()));
            else if(path.matches("/live/[A-Za-z0-9_-]{11}/?"))
                return new MediaSource("https://www.youtube.com/live/"+path.split("/")[2],"");
            else if(path.equals("/watch")) {
                for(String field:(uri.getRawQuery()==null?"":uri.getRawQuery()).split("&"))
                    if(field.startsWith("v=")) id=field.substring(2);
            } else {
                var match=Pattern.compile("/(?:embed|shorts)/([A-Za-z0-9_-]{11})/?").matcher(path);
                if(match.matches()) id=match.group(1);
            }
            if(!id.matches("[A-Za-z0-9_-]{11}")) throw new IllegalArgumentException("请复制单个 YouTube 视频地址");
            return new MediaSource("https://www.youtube.com/watch?v="+id, "");
        }
        if (host.equals("live.bilibili.com")) {
            var match = Pattern.compile("/([1-9][0-9]{0,18})/?").matcher(uri.getRawPath());
            if (!match.matches()) throw new IllegalArgumentException("请复制含数字房间号的 B 站直播间地址");
            String room = match.group(1);
            return new MediaSource("https://live.bilibili.com/"+room,"","/api/bilibili/live/"+room+"/index.m3u8");
        }
        if (host.equals("b23.tv") || host.equals("bilibili.com") || host.endsWith(".bilibili.com")) {
            var match = BILI.matcher(uri.getPath());
            if (!match.matches() || host.equals("b23.tv")) throw new IllegalArgumentException("请在 B 站打开视频，再复制含 BV 或 av 编号的播放页地址");
            String id = match.group(1);
            String part = "";
            for (String field : (uri.getQuery()==null ? "" : uri.getQuery()).split("&"))
                if (field.matches("p=[1-9][0-9]{0,4}")) part = "&"+field;
            return new MediaSource("https://www.bilibili.com/video/"+id+"/"+(part.isEmpty()?"":"?"+part.substring(1)), "");
        }
        if (host.equals("v.qq.com") || host.endsWith(".v.qq.com") || host.equals("url.cn")) {
            var match = TENCENT.matcher(uri.getPath());
            if (!match.matches() || host.equals("url.cn")) throw new IllegalArgumentException("请复制腾讯视频具体一集的 v.qq.com 播放页地址");
            return new MediaSource("https://v.qq.com/x/page/"+match.group(1)+".html",
                "https://v.qq.com/txp/iframe/player.html?vid="+match.group(1)+"&auto=0");
        }
        return new MediaSource(input, "");
    }
}
