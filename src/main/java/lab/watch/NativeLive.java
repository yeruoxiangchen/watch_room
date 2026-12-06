package lab.watch;

import java.util.Set;
import java.util.regex.Pattern;

final class NativeLive {
    private static final Pattern ROOM = Pattern.compile("https://(?:www\\.huya\\.com/[A-Za-z0-9_-]{1,64}|www\\.douyu\\.com/[A-Za-z0-9_-]{1,64}|live\\.douyin\\.com/[0-9]{1,24}|www\\.youtube\\.com/live/[\\w-]{11})");
    static boolean matches(String source) { return ROOM.matcher(source).matches(); }
    static boolean youtubeWatch(String source) { return source.matches("https://www\\.youtube\\.com/watch\\?v=[\\w-]{11}"); }
    static MediaSource parse(String host,String path) {
        String name;
        if (Set.of("huya.com","www.huya.com","m.huya.com").contains(host)) name="www.huya.com";
        else if (Set.of("douyu.com","www.douyu.com","m.douyu.com").contains(host)) {
            name="www.douyu.com"; path=path.replaceFirst("^/(?:topic/[^/]+/|room/)","/");
        } else if (host.equals("live.douyin.com")) name=host;
        else if (Set.of("v.douyin.com","www.douyin.com","douyin.com","v.douyu.com").contains(host))
            throw new IllegalArgumentException("请打开分享链接并复制具体直播间地址");
        else return null;
        String source="https://"+name+path.replaceFirst("/$","");
        if (!matches(source)) throw new IllegalArgumentException("请复制具体直播间地址");
        return new MediaSource(source,"");
    }
}
