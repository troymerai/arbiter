package com.arbiter.web;

import jakarta.validation.Valid;
import jakarta.validation.constraints.Email;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;
import org.springframework.security.core.Authentication;
import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.validation.BindingResult;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.ModelAttribute;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestParam;

@Controller
class AccountController {

    record JoinForm(
            @NotBlank(message = "초대 코드를 입력해 주세요.") @Size(max = 100, message = "초대 코드가 너무 깁니다.") String code,
            @NotBlank(message = "이메일을 입력해 주세요.") @Email(message = "이메일 형식이 올바르지 않습니다.")
            @Size(max = 200, message = "이메일이 너무 깁니다.") String email,
            @NotBlank(message = "이름을 입력해 주세요.") @Size(max = 40, message = "이름은 40자 이하로 입력해 주세요.") String displayName,
            @NotBlank(message = "비밀번호를 입력해 주세요.")
            @Size(min = 10, max = 64, message = "비밀번호는 10자 이상 64자 이하로 입력해 주세요.") String password) {
    }

    private final Invites invites;
    private final Members members;

    AccountController(Invites invites, Members members) {
        this.invites = invites;
        this.members = members;
    }

    @GetMapping("/login")
    String login() {
        return "login";
    }

    @GetMapping("/join")
    String join(Model model) {
        model.addAttribute("form", new JoinForm("", "", "", ""));
        return "join";
    }

    @PostMapping("/join")
    String join(@Valid @ModelAttribute("form") JoinForm form, BindingResult errors) {
        if (!errors.hasErrors()) {
            try {
                invites.join(form.code(), form.email(), form.displayName(), form.password());
                return "redirect:/login?joined";
            } catch (IllegalArgumentException e) {
                errors.reject("join", e.getMessage());
            }
        }
        return "join";
    }

    @GetMapping("/invites")
    String invites() {
        return "invites";
    }

    @PostMapping("/invites")
    String invite(@RequestParam(defaultValue = "false") boolean team, Authentication who, Model model) {
        model.addAttribute("code", invites.create(team ? "TEAM" : "MEMBER", members.idOf(who)));
        return "invites";
    }
}
