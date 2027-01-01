package com.arbiter.web;

import org.springframework.context.event.EventListener;
import org.springframework.security.authentication.event.AuthenticationFailureBadCredentialsEvent;
import org.springframework.security.authentication.event.AuthenticationSuccessEvent;
import org.springframework.stereotype.Component;

import java.time.Duration;
import java.time.Instant;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

/** 비밀번호를 마구 넣어 보는 것을 막는다. 한 이메일로 10번 틀리면 10분 동안 맞는 비밀번호도 받지 않는다. */
@Component
class LoginGuard {

    static final int TRIES = 10;
    static final Duration REST = Duration.ofMinutes(10);
    private static final int REMEMBERED = 10_000;

    private record Misses(int count, Instant last) {
        boolean old() {
            return last.plus(REST).isBefore(Instant.now());
        }
    }

    private final Map<String, Misses> missed = new ConcurrentHashMap<>();

    boolean locked(String email) {
        Misses m = missed.get(key(email));
        return m != null && m.count() >= TRIES && !m.old();
    }

    @EventListener
    void wrong(AuthenticationFailureBadCredentialsEvent event) {
        miss(event.getAuthentication().getName());
    }

    /** 비밀번호를 바꾸거나 다시 정하는 화면도 같은 방법으로 막는다. who 앞에 화면 이름을 붙여 로그인과 따로 센다. */
    void miss(String who) {
        if (missed.size() >= REMEMBERED) {
            missed.values().removeIf(Misses::old);
        }
        missed.merge(key(who), new Misses(1, Instant.now()),
                (a, b) -> a.old() ? b : new Misses(a.count() + 1, b.last()));
    }

    @EventListener
    void right(AuthenticationSuccessEvent event) {
        clear(event.getAuthentication().getName());
    }

    void clear(String who) {
        missed.remove(key(who));
    }

    private static String key(String email) {
        return email.strip().toLowerCase(Locale.ROOT);
    }
}
