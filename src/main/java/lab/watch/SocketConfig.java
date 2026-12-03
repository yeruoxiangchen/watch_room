package lab.watch;

import org.springframework.context.annotation.Configuration;
import org.springframework.web.socket.config.annotation.*;

@Configuration
@EnableWebSocket
class SocketConfig implements WebSocketConfigurer {
    private final RoomSocket socket;
    SocketConfig(RoomSocket socket) { this.socket = socket; }
    @Override public void registerWebSocketHandlers(WebSocketHandlerRegistry registry) {
        registry.addHandler(socket, "/ws/rooms/*");
    }
}
