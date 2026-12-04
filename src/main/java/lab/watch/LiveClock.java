package lab.watch;

import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.util.Locale;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
class LiveClock {
    private final Path lastSegment;
    LiveClock(@Value("${watch.media}") String media) {
        lastSegment = Path.of(media, "live-clock", "59.ts");
    }

    @GetMapping(value="/api/live-clock/index.m3u8", produces="application/vnd.apple.mpegurl")
    ResponseEntity<String> playlist() {
        if (!Files.isRegularFile(lastSegment)) return ResponseEntity.notFound().build();
        long end = Instant.now().getEpochSecond();
        long first = end - 18;
        StringBuilder list = new StringBuilder("#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:1\n");
        list.append("#EXT-X-MEDIA-SEQUENCE:").append(first).append('\n');
        list.append("#EXT-X-DISCONTINUITY-SEQUENCE:").append(first / 60).append('\n');
        for (long sec = first; sec < end; sec++) {
            if (sec != first && sec % 60 == 0) list.append("#EXT-X-DISCONTINUITY\n");
            list.append("#EXT-X-PROGRAM-DATE-TIME:").append(Instant.ofEpochSecond(sec)).append('\n');
            list.append("#EXTINF:1.000,\n/media/live-clock/")
                .append(String.format(Locale.ROOT, "%02d.ts?t=%d%n", sec % 60, sec));
        }
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(list.toString());
    }
}
