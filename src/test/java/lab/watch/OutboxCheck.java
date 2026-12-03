package lab.watch;

import java.util.*;
import java.util.concurrent.*;
import java.util.function.Consumer;
import org.springframework.web.socket.CloseStatus;

/** Controlled transport comparison: hold only the slow viewer's write for 40 ms. */
public final class OutboxCheck {
    static final int COUNT = 30;
    static final int WRITE_MS = 40;
    static final int INTERVAL_MS = 8;

    static void require(boolean value, String message) {
        if (!value) throw new AssertionError(message);
    }

    static void invariants() {
        var writes = new ArrayList<String>();
        var completions = new ArrayDeque<Consumer<Boolean>>();
        var closes = new ArrayList<CloseStatus>();
        var transport = new SessionOutbox.Transport() {
            public void write(String text, Consumer<Boolean> done) { writes.add(text); completions.add(done); }
            public void close(CloseStatus reason) { closes.add(reason); }
        };
        var box = new SessionOutbox(Runnable::run, transport);
        box.snapshot(1,"1");
        for (int i=2; i<=100; i++) box.snapshot(i, Integer.toString(i));
        box.snapshot(5,"stale");
        box.reply("ack-1",false);
        box.reply("conflict",false);
        require(writes.equals(List.of("1")), "only one in-flight write");
        while (!completions.isEmpty()) completions.remove().accept(true);
        require(writes.equals(List.of("1","ack-1","conflict","100")), "preserve receipts and latest version");
        box.reply("missing",true);
        require(closes.isEmpty(),"terminal response must be flushed");
        completions.remove().accept(true);
        require(closes.equals(List.of(CloseStatus.NORMAL)),"terminal close");
        box = new SessionOutbox(Runnable::run, transport);
        box.snapshot(1,"in-flight");
        for (int i=0; i<=SessionOutbox.MAX_REPLIES; i++) box.reply("ack",false);
        require(closes.get(1).equals(CloseStatus.SESSION_NOT_RELIABLE),"reply overflow must disconnect");
        completions.remove().accept(true);
        require(completions.isEmpty(),"closed session emitted another frame");
    }

    static void commentPriority() {
        var writes = new ArrayList<String>();
        var completions = new ArrayDeque<Consumer<Boolean>>();
        var box = new SessionOutbox(Runnable::run, new SessionOutbox.Transport() {
            public void write(String text, Consumer<Boolean> done) { writes.add(text); completions.add(done); }
            public void close(CloseStatus reason) { throw new AssertionError(reason); }
        });
        box.comment("old-client");
        require(writes.isEmpty(), "legacy client must only receive playback frames");
        box.enableComments();
        for (int i=0; i<=80; i++) box.comment("c" + i);
        box.commentAck("sent");
        box.snapshot(2,"snapshot");
        box.reply("pause",false);
        while (!completions.isEmpty()) completions.remove().accept(true);
        var expected = new ArrayList<>(List.of("c0", "pause", "snapshot", "sent"));
        for (int i=81-SessionOutbox.MAX_COMMENTS; i<=80; i++) expected.add("c" + i);
        require(writes.equals(expected), "playback priority and bounded comment FIFO");
    }

    record Result(double p95, int fastCount, int slowCount) {}
    static Result run(boolean asynchronous) throws Exception {
        var delivery = Executors.newSingleThreadScheduledExecutor();
        var publication = Executors.newSingleThreadExecutor();
        var writers = Executors.newFixedThreadPool(2);
        long[] sent = new long[COUNT];
        List<Double> delays = Collections.synchronizedList(new ArrayList<>());
        List<Integer> slow = Collections.synchronizedList(new ArrayList<>());
        var finalDeliveries = new CountDownLatch(2);
        try {
            var slowTransport = new SessionOutbox.Transport() {
                public void write(String text, Consumer<Boolean> done) {
                    int i = Integer.parseInt(text);
                    delivery.schedule(() -> {
                        slow.add(i); done.accept(true);
                        if (i == COUNT-1) finalDeliveries.countDown();
                    }, WRITE_MS, TimeUnit.MILLISECONDS);
                }
                public void close(CloseStatus reason) { throw new AssertionError(reason); }
            };
            var fastTransport = new SessionOutbox.Transport() {
                public void write(String text, Consumer<Boolean> done) {
                    int i = Integer.parseInt(text);
                    delays.add((System.nanoTime()-sent[i])/1e6); done.accept(true);
                    if (i == COUNT-1) finalDeliveries.countDown();
                }
                public void close(CloseStatus reason) { throw new AssertionError(reason); }
            };
            var slowBox = new SessionOutbox(writers, slowTransport);
            var fastBox = new SessionOutbox(writers, fastTransport);
            for (int i=0; i<COUNT; i++) {
                int version = i;
                String text = Integer.toString(i);
                sent[i] = System.nanoTime();
                publication.submit(() -> {
                    if (asynchronous) {
                        slowBox.snapshot(version,text);
                        fastBox.snapshot(version,text);
                    } else {
                        // Previous fan-out: a synchronous send to the slow viewer precedes the next viewer.
                        var done = new CompletableFuture<Boolean>();
                        slowTransport.write(text, done::complete);
                        done.join();
                        fastTransport.write(text, ignored -> {});
                    }
                });
                Thread.sleep(INTERVAL_MS);
            }
            require(finalDeliveries.await(5,TimeUnit.SECONDS),"final version not delivered");
            require(slow.get(slow.size()-1) == COUNT-1, "slow viewer did not converge");
            var sorted = new ArrayList<>(delays);
            sorted.sort(null);
            return new Result(sorted.get((95*sorted.size()+99)/100-1), sorted.size(), slow.size());
        } finally { publication.shutdownNow(); writers.shutdownNow(); delivery.shutdownNow(); }
    }
    public static void main(String[] args) throws Exception {
        invariants();
        commentPriority();
        var before = run(false);
        var after = run(true);
        require(after.slowCount < COUNT && after.p95 < before.p95, "slow viewer was not isolated");
        System.out.printf(Locale.ROOT,
            "{\"scenario\":\"simulated transport; slow viewer first\",\"updates\":%d,\"interval_ms\":%d,\"injected_write_ms\":%d," +
            "\"sequential_fast_p95_ms\":%.2f,\"isolated_fast_p95_ms\":%.2f,\"fast_snapshots_received\":%d," +
            "\"slow_snapshots_received\":%d,\"latest_delivered\":true,\"receipts_and_bounds_passed\":true}%n",
            COUNT,INTERVAL_MS,WRITE_MS,before.p95,after.p95,after.fastCount,after.slowCount);
    }
}
