package lab.watch;

import org.redisson.Redisson;
import org.redisson.api.RedissonClient;
import org.redisson.config.Config;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.context.annotation.Bean;

@org.springframework.scheduling.annotation.EnableScheduling
@SpringBootApplication
public class App {
    public static void main(String[] args) { SpringApplication.run(App.class, args); }

    @Bean(destroyMethod = "shutdown")
    RedissonClient redis(@Value("${watch.redis}") String address) {
        Config config = new Config().setThreads(2).setNettyThreads(2);
        config.useSingleServer().setAddress(address).setConnectionMinimumIdleSize(1)
            .setConnectionPoolSize(8).setSubscriptionConnectionMinimumIdleSize(1);
        return Redisson.create(config);
    }
}
