package com.arbiter.web;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.time.LocalDate;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * 미국 변동성지수 VIX. 시카고옵션거래소(Cboe)가 로그인 없이 공개하는 날짜별 파일을 화면을 열 때마다 읽는다.
 * Cboe의 약관은 개인이 비영리로 보는 것만 허락하고 저장과 남에게 보이는 것을 막는다. 그래서 어디에도 저장하지 않고,
 * 밖에 공개하는 서버에서는 주소를 비워 끈다(docs/deploy.md).
 */
@Component
class Vix {

    private static final DateTimeFormatter DAY = DateTimeFormatter.ofPattern("MM/dd/yyyy");
    private static final int YEAR = 252;

    private record Ago(String title, int days) {
    }

    private record Close(LocalDate day, double value) {
    }

    private final HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(4)).build();
    private final String url;

    Vix(@Value("${arbiter.vix-url}") String url) {
        this.url = url.strip();
    }

    boolean on() {
        return !url.isEmpty();
    }

    /** 받지 못하면 비어 있다. 모양은 contracts의 Gauge와 같다. */
    Map<String, Object> gauge() {
        if (!on()) {
            return Map.of();
        }
        try {
            var reply = http.send(HttpRequest.newBuilder(URI.create(url)).timeout(Duration.ofSeconds(8)).build(),
                    HttpResponse.BodyHandlers.ofString());
            return reply.statusCode() == 200 ? gauge(reply.body()) : Map.of();
        } catch (IOException | RuntimeException e) {  // 모양이 바뀌어 읽지 못하는 것도 받지 못한 것으로 본다
            return Map.of();
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return Map.of();
        }
    }

    /** 날짜, 시가, 고가, 저가, 종가가 쉼표로 나뉘어 1990년부터 차례로 온다. */
    private static Map<String, Object> gauge(String csv) {
        List<Close> all = csv.lines().skip(1).filter(x -> !x.isBlank()).map(x -> x.split(","))
                .map(x -> new Close(LocalDate.parse(x[0], DAY), Double.parseDouble(x[4]))).toList();
        Close last = all.getLast();
        List<List<String>> before = new ArrayList<>();
        for (Ago x : List.of(new Ago("1주 전", 5), new Ago("1개월 전", 20), new Ago("1년 전", YEAR))) {
            if (all.size() > x.days()) {
                before.add(List.of(x.title(), say("%.2f", all.get(all.size() - 1 - x.days()).value())));
            }
        }
        return Map.of("title", "VIX", "text", "S&P 500 옵션 가격에 반영된 앞으로 30일의 예상 변동성입니다. 미국 주식시장이 불안할수록 높아집니다.",
                "as_of", last.day().toString(), "value", say("%.2f", last.value()),
                "change", say("%+.2f", last.value() - all.get(all.size() - 2).value()), "before", before,
                "line", all.subList(Math.max(0, all.size() - 1 - YEAR), all.size()).stream()
                        .map(x -> List.of(x.day().toString(), x.value())).toList());
    }

    private static String say(String form, double x) {
        return String.format(Locale.ROOT, form, Math.abs(x) < 0.005 ? 0.0 : x);
    }
}
