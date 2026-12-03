package lab.watch;

import java.nio.file.Path;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Configuration;
import org.springframework.web.servlet.config.annotation.*;

@Configuration
class MediaConfig implements WebMvcConfigurer {
    private final Path media;
    MediaConfig(@Value("${watch.media}") String path) { media = Path.of(path); }
    @Override public void addResourceHandlers(ResourceHandlerRegistry registry) {
        registry.addResourceHandler("/media/**").addResourceLocations(media.toUri().toString());
    }
}
