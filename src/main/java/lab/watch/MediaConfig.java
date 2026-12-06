package lab.watch;

import java.nio.file.Path;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Configuration;
import org.springframework.web.servlet.config.annotation.*;

@Configuration
class MediaConfig implements WebMvcConfigurer {
    private final Path media;
    MediaConfig(@Value("${watch.media}") String path) { media = Path.of(path); }
    @Override public void addInterceptors(InterceptorRegistry registry) {
        registry.addInterceptor(new org.springframework.web.servlet.HandlerInterceptor() {
            @Override public boolean preHandle(jakarta.servlet.http.HttpServletRequest request,
                    jakarta.servlet.http.HttpServletResponse response, Object handler) throws java.io.IOException {
                if (request.getHeader("X-Watch-Public") == null) return true;
                response.sendError(404);
                return false;
            }
        }).addPathPatterns("/internal/**");
    }
    @Override public void addResourceHandlers(ResourceHandlerRegistry registry) {
        registry.addResourceHandler("/media/**").addResourceLocations(media.toUri().toString());
    }
}
