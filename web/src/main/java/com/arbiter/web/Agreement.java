package com.arbiter.web;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.CacheControl;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.core.Authentication;
import org.springframework.stereotype.Controller;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.servlet.HandlerInterceptor;
import org.springframework.web.servlet.config.annotation.InterceptorRegistry;
import org.springframework.web.servlet.config.annotation.ResourceHandlerRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

import java.time.Duration;

/** 투자 권유가 아니라는 안내에 동의한 회원만 다른 화면을 쓴다. 안내문을 고치면 VERSION을 올려 다시 묻는다. */
@Controller
class Agreement {

    static final int VERSION = 2;
    private static final String DONE = "agreed";

    private final JdbcClient db;

    Agreement(JdbcClient db) {
        this.db = db;
    }

    boolean agreed(String email) {
        return db.sql("SELECT agreed FROM members WHERE email = ?").param(email).query(Integer.class).single() >= VERSION;
    }

    @GetMapping("/agree")
    String show(Authentication who) {
        return agreed(who.getName()) ? "redirect:/market" : "agree";
    }

    @PostMapping("/agree")
    String agree(@RequestParam(defaultValue = "false") boolean ok, Authentication who) {
        if (!ok) {
            return "redirect:/agree?need";
        }
        db.sql("UPDATE members SET agreed = ?, agreed_at = now() WHERE email = ?").params(VERSION, who.getName()).update();
        return "redirect:/market";
    }

    @Configuration
    static class Guard implements WebMvcConfigurer, HandlerInterceptor {

        private final Agreement agreement;

        Guard(Agreement agreement) {
            this.agreement = agreement;
        }

        @Override
        public void addInterceptors(InterceptorRegistry registry) {
            registry.addInterceptor(this).excludePathPatterns("/agree", "/login", "/join", "/reset", "/error", "/*.css", "/*.js", "/fonts/**");
        }

        /** 글꼴은 2MB라 한 번 받으면 다시 받지 않게 한다. 글꼴을 바꾸면 파일 이름도 바꾼다. */
        @Override
        public void addResourceHandlers(ResourceHandlerRegistry registry) {
            registry.addResourceHandler("/fonts/**").addResourceLocations("classpath:/static/fonts/")
                    .setCacheControl(CacheControl.maxAge(Duration.ofDays(365)));
        }

        @Override
        public boolean preHandle(HttpServletRequest request, HttpServletResponse response, Object handler) throws Exception {
            if (request.getUserPrincipal() == null || request.isUserInRole("GUEST")  // 손님은 들어오는 화면에서 읽는다
                    || request.getSession().getAttribute(DONE) != null) {
                return true;
            }
            if (agreement.agreed(request.getUserPrincipal().getName())) {
                request.getSession().setAttribute(DONE, true);
                return true;
            }
            response.sendRedirect(request.getContextPath() + "/agree");
            return false;
        }
    }
}
