package lab.watch;

import java.util.ArrayDeque;
import java.util.concurrent.Executor;
import java.util.function.Consumer;
import org.springframework.web.socket.CloseStatus;

/** One outstanding asynchronous write per client. Playback replies take priority over the latest snapshot and best-effort comments. */
final class SessionOutbox {
    interface Transport {
        void write(String text, Consumer<Boolean> completed);
        void close(CloseStatus reason);
    }
    private record Frame(String text, boolean last) {}
    static final int MAX_REPLIES = 32;
    private final ArrayDeque<Frame> replies = new ArrayDeque<>();
    private final Executor dispatcher;
    private final Transport transport;
    static final int MAX_COMMENTS = 24;
    private final ArrayDeque<Frame> comments = new ArrayDeque<>();
    private static final int MAX_COMMENT_ACKS = 8;
    private final ArrayDeque<Frame> commentAcks = new ArrayDeque<>();
    private boolean acceptsComments, acceptsVoice;
    private final ArrayDeque<Frame> audio = new ArrayDeque<>();
    synchronized void voiceEnabled(boolean on) {
        acceptsVoice = on;
        if (!on) audio.clear();
    }
    synchronized void voice(String body, boolean roster) {
        if (closed || !acceptsVoice) return;
        if (roster) { reply(body,false); return; }
        if (audio.size() >= 12) audio.removeFirst();
        audio.addLast(new Frame(body,false));
        schedule();
    }
    private Frame snapshot;
    private long highestVersion = -1;
    private boolean busy, closed;

    SessionOutbox(Executor dispatcher, Transport transport) {
        this.dispatcher = dispatcher;
        this.transport = transport;
    }

    synchronized void snapshot(long version, String text) {
        if (closed || version <= highestVersion) return;
        highestVersion = version;
        snapshot = new Frame(text, false);
        schedule();
    }

    synchronized void reply(String text, boolean last) {
        if (closed) return;
        if (replies.size() >= MAX_REPLIES) {
            disconnect(CloseStatus.SESSION_NOT_RELIABLE);
            return;
        }
        replies.addLast(new Frame(text, last));
        schedule();
    }

    synchronized void enableComments() { acceptsComments = true; }

    synchronized void comment(String text) {
        if (closed || !acceptsComments) return;
        if (comments.size() == MAX_COMMENTS) comments.removeFirst();
        comments.addLast(new Frame(text, false));
        schedule();
    }

    synchronized void commentAck(String text) {
        if (closed || !acceptsComments) return;
        if (commentAcks.size() == MAX_COMMENT_ACKS) commentAcks.removeFirst();
        commentAcks.addLast(new Frame(text, false));
        schedule();
    }

    private void schedule() {
        if (busy) return;
        busy = true;
        dispatcher.execute(this::writeNext);
    }

    private void writeNext() {
        Frame next;
        synchronized (this) {
            if (closed) return;
            if (!replies.isEmpty()) next = replies.removeFirst();
            else if (snapshot != null) {
                next = snapshot;
                snapshot = null;
            } else if (!commentAcks.isEmpty()) next = commentAcks.removeFirst();
            else if (!comments.isEmpty()) next = comments.removeFirst();
            else next = audio.pollFirst();
            if (next == null) {
                busy = false;
                return;
            }
        }
        try {
            transport.write(next.text(), ok -> {
                if (!ok) disconnect(CloseStatus.SESSION_NOT_RELIABLE);
                else if (next.last()) disconnect(CloseStatus.NORMAL);
                else finishedWrite();
            });
        } catch (RuntimeException e) {
            disconnect(CloseStatus.SESSION_NOT_RELIABLE);
        }
    }

    private synchronized void finishedWrite() {
        busy = false;
        if (!closed && (snapshot != null || !replies.isEmpty() || !commentAcks.isEmpty() || !comments.isEmpty() || !audio.isEmpty())) schedule();
    }

    synchronized void clear() {
        closed = true;
        replies.clear();
        comments.clear();
        audio.clear();
        commentAcks.clear();
        snapshot = null;
    }
    private synchronized void disconnect(CloseStatus reason) {
        if (closed) return;
        clear();
        dispatcher.execute(() -> transport.close(reason));
    }
}
