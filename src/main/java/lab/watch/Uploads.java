package lab.watch;

import jakarta.servlet.http.HttpServletRequest;
import java.io.*;
import java.nio.channels.FileChannel;
import java.nio.file.*;
import java.util.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

@RestController
class Uploads {
    private static final long MIB = 1024L * 1024;
    private final Path files, work;
    Uploads(@Value("${watch.media}") String path) throws IOException {
        Path media = Files.createDirectories(Path.of(path)).toRealPath();
        files = Files.createDirectories(media.resolve("uploads"));
        work = Files.createDirectories(media.resolveSibling("upload-staging"));
    }

    // Both JVMs share this filesystem. Reserve declared bytes before accepting any body.
    private synchronized Path reserve(long size) throws IOException {
        try (var lockFile = FileChannel.open(work.resolve("quota.lock"), StandardOpenOption.CREATE, StandardOpenOption.WRITE);
             var lock = lockFile.lock()) {
            long used = 0;
            for (Path dir : List.of(files, work)) {
                try (var entries = Files.newDirectoryStream(dir)) {
                    for (Path entry : entries) {
                        if (entry.getFileName().toString().equals("quota.lock")) continue;
                        try {
                            if (dir.equals(work) && Files.getLastModifiedTime(entry).toMillis() < System.currentTimeMillis()-86400000L)
                                Files.deleteIfExists(entry);
                            else used += Files.size(entry);
                        } catch (NoSuchFileException ignored) { /* A concurrent writer completed. */ }
                    }
                }
            }
            if (used + size > 4 * 1024 * MIB || Files.getFileStore(work).getUsableSpace() < size + 256*MIB)
                throw new ResponseStatusException(HttpStatus.INSUFFICIENT_STORAGE,"上传空间已满");
            Path part = Files.createTempFile(work,"upload-",".part");
            try (var reservation = new RandomAccessFile(part.toFile(),"rw")) { reservation.setLength(size); }
            return part;
        }
    }

    private synchronized void publish(Path part, Path dest) throws IOException {
        try (var lockFile = FileChannel.open(work.resolve("quota.lock"), StandardOpenOption.WRITE);
             var lock = lockFile.lock()) { Files.move(part,dest,StandardCopyOption.ATOMIC_MOVE); }
    }

    @PostMapping(path="/api/uploads", consumes={"video/mp4","video/webm"})
    Map<String,String> upload(HttpServletRequest req) throws IOException {
        long size = req.getContentLengthLong();
        if (size<=0 || size>256*MIB) throw new ResponseStatusException(HttpStatus.PAYLOAD_TOO_LARGE);
        boolean mp4 = req.getContentType().startsWith("video/mp4");
        try (var in = req.getInputStream()) {
            byte[] head = in.readNBytes(12);
            boolean valid = head.length==12 && (mp4
                ? head[4]=='f' && head[5]=='t' && head[6]=='y' && head[7]=='p'
                : head[0]==0x1a && head[1]==0x45 && (head[2]&255)==0xdf && (head[3]&255)==0xa3);
            if (!valid) throw new ResponseStatusException(HttpStatus.UNSUPPORTED_MEDIA_TYPE);
            Path part = reserve(size);
            try {
                try (var out = Files.newOutputStream(part,StandardOpenOption.WRITE)) {
                    out.write(head);
                    byte[] buf = new byte[65536];
                    long remaining = size - head.length;
                    while (remaining>0) {
                        int count = in.read(buf,0,(int)Math.min(buf.length,remaining));
                        if (count<0) throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
                        out.write(buf,0,count);
                        remaining -= count;
                    }
                }
                String name = UUID.randomUUID() + (mp4?".mp4":".webm");
                publish(part,files.resolve(name));
                return Map.of("source","/media/uploads/"+name);
            } finally { Files.deleteIfExists(part); }
        }
    }
}
