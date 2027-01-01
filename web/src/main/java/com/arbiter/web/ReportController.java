package com.arbiter.web;

import org.springframework.http.HttpStatus;
import org.springframework.security.core.Authentication;
import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.ControllerAdvice;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.ModelAttribute;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.server.ResponseStatusException;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.json.JsonMapper;

import java.util.Map;

/** 검증 하나의 진행 상태와 보고서, 그리고 전체 시험 횟수. */
@Controller
class ReportController {

    private final Members members;
    private final Verifications verifications;
    private final JsonMapper json;

    ReportController(Members members, Verifications verifications, JsonMapper json) {
        this.members = members;
        this.verifications = verifications;
        this.json = json;
    }

    @GetMapping("/verifications/{id}")
    String report(@PathVariable long id, Authentication who, Model model) {
        // 남의 번호와 없는 번호는 똑같이 404다. 번호가 있는지도 알려 주지 않는다
        Verifications.Row row = verifications.one(members.idOf(who), id)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        model.addAttribute("row", row);
        if (!row.moving()) {
            verifications.markSeen(id);
            model.addAttribute("unseen", verifications.unseen(who.getName()));  // 방금 본 것을 뺀다
        }
        verifications.tracked(id).ifPresent(s -> model.addAttribute("strategy", s));
        verifications.page(id).ifPresent(text -> {
            Map<String, Object> page = json.readValue(text, new TypeReference<>() {
            });
            model.addAttribute("page", page);
            model.addAttribute("equity", json.writeValueAsString(page.get("equity")));
        });
        return "report";
    }

    @GetMapping("/ledger")
    String ledger(Model model) {
        model.addAttribute("totals", verifications.totals());
        return "ledger";
    }

    /** 모든 화면의 위쪽에 보이는 새 결과 수. */
    @ControllerAdvice
    static class Bell {

        private final Verifications verifications;

        Bell(Verifications verifications) {
            this.verifications = verifications;
        }

        @ModelAttribute("unseen")
        long unseen(Authentication who) {
            return who == null ? 0 : verifications.unseen(who.getName());
        }
    }
}
