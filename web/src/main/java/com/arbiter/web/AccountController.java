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
            @NotBlank(message = "초대 코드를 적어 주세요.") @Size(max = 100, message = "초대 코드가 너무 길어요.") String code,
            @NotBlank(message = "이메일을 적어 주세요.") @Email(message = "이메일 주소가 맞는지 확인해 주세요.")
            @Size(max = 200, message = "이메일이 너무 길어요.") String email,
            @NotBlank(message = "이름을 적어 주세요.") @Size(max = 40, message = "이름은 40자까지 적을 수 있어요.") String displayName,
            @NotBlank(message = "비밀번호를 적어 주세요.")
            @Size(min = 10, max = 64, message = "비밀번호는 10자에서 64자 사이로 정해 주세요.") String password) {
    }

    record ChangeForm(
            @NotBlank(message = "지금 비밀번호를 적어 주세요.") String now,
            @NotBlank(message = "새 비밀번호를 적어 주세요.")
            @Size(min = 10, max = 64, message = "새 비밀번호는 10자에서 64자 사이로 정해 주세요.") String next) {
    }

    record ResetForm(
            @NotBlank(message = "이메일을 적어 주세요.") @Size(max = 200, message = "이메일이 너무 길어요.") String email,
            @NotBlank(message = "코드를 적어 주세요.") @Size(max = 100, message = "코드가 너무 길어요.") String code,
            @NotBlank(message = "새 비밀번호를 적어 주세요.")
            @Size(min = 10, max = 64, message = "새 비밀번호는 10자에서 64자 사이로 정해 주세요.") String next) {
    }

    private final Invites invites;
    private final Members members;
    private final Passwords passwords;

    AccountController(Invites invites, Members members, Passwords passwords) {
        this.invites = invites;
        this.members = members;
        this.passwords = passwords;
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

    @GetMapping("/password")
    String password(Model model) {
        model.addAttribute("form", new ChangeForm("", ""));
        return "password";
    }

    @PostMapping("/password")
    String password(@Valid @ModelAttribute("form") ChangeForm form, BindingResult errors, Authentication who) {
        if (!errors.hasErrors()) {
            try {
                passwords.change(who.getName(), form.now(), form.next());
                return "redirect:/login?changed";
            } catch (IllegalArgumentException e) {
                errors.reject("password", e.getMessage());
            }
        }
        return "password";
    }

    @GetMapping("/reset")
    String reset(Model model) {
        model.addAttribute("form", new ResetForm("", "", ""));
        return "reset";
    }

    @PostMapping("/reset")
    String reset(@Valid @ModelAttribute("form") ResetForm form, BindingResult errors) {
        if (!errors.hasErrors()) {
            try {
                passwords.reset(form.email(), form.code(), form.next());
                return "redirect:/login?changed";
            } catch (IllegalArgumentException e) {
                errors.reject("reset", e.getMessage());
            }
        }
        return "reset";
    }

    @GetMapping("/reset-codes")
    String resetCodes() {
        return "reset-codes";
    }

    @PostMapping("/reset-codes")
    String resetCode(@RequestParam String email, Authentication who, Model model) {
        model.addAttribute("email", email);
        try {
            model.addAttribute("code", passwords.code(email, members.idOf(who)));
        } catch (IllegalArgumentException e) {
            model.addAttribute("problem", e.getMessage());
        }
        return "reset-codes";
    }
}
