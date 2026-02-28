import argparse
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright


# Kakao 로그인 화면에서 ID 입력 필드를 찾기 위한 후보 셀렉터들.
ID_SELECTORS = [
    "input#loginId--1",
    "input[name='loginId']",
    "input[id*='loginId']",
    "input[type='email']",
    "input[autocomplete='username']",
]

# Kakao 로그인 화면에서 비밀번호 입력 필드를 찾기 위한 후보 셀렉터들.
PW_SELECTORS = [
    "input#password--2",
    "input[name='password']",
    "input[type='password']",
    "input[autocomplete='current-password']",
]

# 제출(로그인) 버튼 셀렉터 후보들.
SUBMIT_SELECTORS = [
    "button.btn_g.highlight.submit",
    "button[type='submit']",
    "button:has-text('\\ub85c\\uadf8\\uc778')",
    "button:has-text('Login')",
]

# 티스토리 로그인 페이지에서 "카카오계정으로 로그인" 진입 버튼 후보들.
KAKAO_ENTRY_SELECTORS = [
    "a.btn_login.link_kakao_id",
    "a.link_kakao_id",
    "button:has-text('\\uce74\\uce74\\uc624\\uacc4\\uc815\\uc73c\\ub85c \\ub85c\\uadf8\\uc778')",
    "a:has-text('\\uce74\\uce74\\uc624\\uacc4\\uc815\\uc73c\\ub85c \\ub85c\\uadf8\\uc778')",
    "a:has-text('Kakao Account Login')",
]

# 일부 플로우에서 나타나는 "다른 계정으로 로그인" 전환 버튼 후보들.
ALT_ACCOUNT_SELECTORS = [
    "button:has-text('\\ub2e4\\ub978 \\uacc4\\uc815\\uc73c\\ub85c \\ub85c\\uadf8\\uc778')",
    "a:has-text('\\ub2e4\\ub978 \\uacc4\\uc815\\uc73c\\ub85c \\ub85c\\uadf8\\uc778')",
]

# ID 입력 후 다음 단계로 넘어가는 버튼 후보들.
NEXT_SELECTORS = [
    "button:has-text('\\ub2e4\\uc74c')",
    "button:has-text('Next')",
]


def safe_url(page) -> str:
    try:
        return page.url
    except Exception:
        return "<unavailable>"


def log_nav(func_name: str, before_url: str, page, action: str) -> None:
    after_url = safe_url(page)
    if before_url != after_url:
        print(f"[nav] {func_name} | {action} | {before_url} -> {after_url}")


def log_trace(func_name: str, message: str) -> None:
    print(f"[trace] {func_name} | {message}")


def click_with_fallback(loc) -> bool:
    """
    Prefer a fast Playwright click, then fallback to DOM-dispatched click.
    This prevents long stalls on pages where actionability checks hang.
    """
    try:
        loc.click(force=True, timeout=1800)
        return True
    except Exception:
        pass

    try:
        loc.dispatch_event("click")
        return True
    except Exception:
        return False


def parse_args() -> argparse.Namespace:
    # CLI 옵션 파싱: 목표 URL, 세션 파일 경로, headless, keep-open.
    parser = argparse.ArgumentParser(
        description="Auto login to Tistory and open target URL."
    )
    parser.add_argument(
        "--target-url",
        default="https://www.tistory.com/",
        help="URL to open after login (e.g. https://<blog>.tistory.com/manage).",
    )
    parser.add_argument(
        "--state-file",
        default="tistory_state.json",
        help="Playwright storage_state file path.",
    )
    parser.add_argument("--headless", action="store_true", help="Run in headless mode.")
    parser.add_argument(
        "--keep-open",
        action="store_true",
        help="Keep browser open after completion.",
    )
    return parser.parse_args()


def validate_target_url(url: str) -> None:
    # URL 형식 자체가 잘못된 경우를 조기에 차단한다.
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(
            "Invalid --target-url: provide a full URL, e.g. "
            "https://learning-sunny.tistory.com/manage"
        )

    lowered = url.lower()
    # README 예시 placeholder를 실수로 그대로 넣는 경우를 차단한다.
    if "<" in url or ">" in url or "your-blog" in lowered or "example" in lowered:
        raise ValueError(
            "Invalid --target-url: placeholder detected. "
            "Use a real blog URL, e.g. https://learning-sunny.tistory.com/manage"
        )

    # 의도한 대상이 티스토리 블로그 관리 페이지이므로 도메인을 제한한다.
    if "tistory.com" not in parsed.netloc.lower():
        raise ValueError(
            "Invalid --target-url: expected a tistory.com domain, e.g. "
            "https://learning-sunny.tistory.com/manage"
        )


def needs_login(url: str) -> bool:
    # 현재 URL이 로그인/인증 단계인지 판단한다.
    u = url.lower()
    return (
        "accounts.kakao.com" in u
        or "kauth.kakao.com" in u
        or "/auth/login" in u
        or "/weblogin/" in u
    )


def has_login_form(page) -> bool:
    # 메인 문서 + iframe 범위에서 로그인 폼 존재 여부를 확인한다.
    selectors = ID_SELECTORS + PW_SELECTORS + ["div.login_kakaomail form"]
    scopes = [page] + list(getattr(page, "frames", []))
    for scope in scopes:
        for selector in selectors:
            try:
                if scope.locator(selector).first.is_visible(timeout=150):
                    return True
            except Exception:
                continue
    return False


def wait_any(page, selectors: list[str], timeout_ms: int = 15000) -> str:
    # 여러 셀렉터 중 하나라도 visible 상태가 되면 즉시 반환한다.
    start = time.time()
    while (time.time() - start) * 1000 < timeout_ms:
        scopes = [page] + list(getattr(page, "frames", []))
        for scope in scopes:
            for selector in selectors:
                try:
                    scope.locator(selector).first.wait_for(state="visible", timeout=800)
                    return selector
                except Exception:
                    continue
        page.wait_for_timeout(200)
    raise PlaywrightTimeoutError(f"No visible selector found: {selectors}")


def wait_editable(page, selectors: list[str], timeout_ms: int = 12000) -> str:
    # 보이기만 하는 필드가 아니라 실제 입력 가능한 필드를 찾는다.
    start = time.time()
    while (time.time() - start) * 1000 < timeout_ms:
        scopes = [page] + list(getattr(page, "frames", []))
        for scope in scopes:
            for selector in selectors:
                loc = scope.locator(selector).first
                try:
                    if loc.count() == 0:
                        continue
                    if loc.is_visible(timeout=300) and loc.is_enabled() and loc.is_editable():
                        return selector
                except Exception:
                    continue
        page.wait_for_timeout(200)
    raise PlaywrightTimeoutError(f"No editable selector found: {selectors}")


def any_visible(page, selectors: list[str], timeout_ms: int = 1200) -> bool:
    # 짧은 시간 동안 어떤 셀렉터라도 보이면 True.
    start = time.time()
    while (time.time() - start) * 1000 < timeout_ms:
        scopes = [page] + list(getattr(page, "frames", []))
        for scope in scopes:
            for selector in selectors:
                try:
                    if scope.locator(selector).first.is_visible(timeout=120):
                        return True
                except Exception:
                    continue
        page.wait_for_timeout(100)
    return False


def fill_field(page, selectors: list[str], value: str) -> bool:
    # 다양한 입력 방식(fill/type/JS 주입)을 순차 시도해 입력 성공률을 높인다.
    scopes = [page] + list(getattr(page, "frames", []))
    for scope in scopes:
        for selector in selectors:
            loc = scope.locator(selector)
            try:
                count = loc.count()
            except Exception:
                continue
            for i in range(count):
                item = loc.nth(i)
                try:
                    item.wait_for(state="visible", timeout=1200)
                    try:
                        item.scroll_into_view_if_needed(timeout=800)
                    except Exception:
                        pass
                    item.click(timeout=1000, force=True)
                    # 1차: 표준 fill
                    item.fill(value, timeout=2000)
                    try:
                        if item.input_value(timeout=800) == value:
                            return True
                    except Exception:
                        pass
                    # 2차: type(키 입력) 방식
                    try:
                        item.press("Control+A", timeout=800)
                    except Exception:
                        pass
                    item.type(value, delay=90, timeout=3500)
                    try:
                        typed = item.input_value(timeout=800)
                        if typed == value or (value and len(typed) > 0):
                            return True
                    except Exception:
                        return True
                    continue
                except Exception:
                    try:
                        handle = item.element_handle(timeout=1000)
                        if handle is None:
                            continue
                        # 3차: DOM value 직접 주입 + input/change 이벤트 발생
                        scope.evaluate(
                            """([el, v]) => {
                                el.focus();
                                el.value = v;
                                el.dispatchEvent(new Event('input', { bubbles: true }));
                                el.dispatchEvent(new Event('change', { bubbles: true }));
                            }""",
                            [handle, value],
                        )
                        return True
                    except Exception:
                        continue
    return False


def click_any(page, selectors: list[str]) -> bool:
    # 후보 버튼들 중 클릭 가능한 첫 요소를 클릭한다.
    scopes = [page] + list(getattr(page, "frames", []))
    for scope in scopes:
        for selector in selectors:
            loc = scope.locator(selector)
            try:
                count = loc.count()
            except Exception:
                continue
            for i in range(count):
                item = loc.nth(i)
                try:
                    item.wait_for(state="visible", timeout=1200)
                    try:
                        item.scroll_into_view_if_needed(timeout=800)
                    except Exception:
                        pass
                    item.click(timeout=2000, force=True)
                    return True
                except Exception:
                    continue
    return False


def find_login_form_page(context, fallback_page, timeout_ms: int = 10000):
    # 현재 브라우저 컨텍스트의 모든 페이지(팝업 포함)에서 로그인 폼 페이지를 찾는다.
    start = time.time()
    while (time.time() - start) * 1000 < timeout_ms:
        for pg in reversed(list(context.pages)):
            try:
                pg.wait_for_load_state("domcontentloaded", timeout=1200)
            except Exception:
                pass
            if has_login_form(pg):
                return pg
        fallback_page.wait_for_timeout(250)
    return fallback_page


def wait_for_login_transition(page, timeout_ms: int = 8000):
    # 로그인 관련 URL로 전환되는 시점을 기다린다.
    start = time.time()
    while (time.time() - start) * 1000 < timeout_ms:
        try:
            if needs_login(page.url):
                return page
        except Exception:
            pass
        page.wait_for_timeout(150)
    return page


def try_kakao_entry_once(page):
    log_trace("try_kakao_entry_once", "start")
    # 카카오 진입 버튼을 1회 시도한다. 팝업이 뜨는 경우도 처리한다.
    for selector in KAKAO_ENTRY_SELECTORS:
        log_trace("try_kakao_entry_once", f"check selector={selector}")
        loc = page.locator(selector).first
        try:
            # count()가 간헐적으로 블로킹되는 케이스가 있어, 짧은 visible 대기로 대체한다.
            loc.wait_for(state="visible", timeout=1200)
            log_trace("try_kakao_entry_once", "selector visible")
        except PlaywrightTimeoutError:
            log_trace("try_kakao_entry_once", "selector not visible")
            continue
        except Exception:
            log_trace("try_kakao_entry_once", "selector probe failed")
            continue

        pages_before = list(page.context.pages)
        before_url = safe_url(page)
        if not click_with_fallback(loc):
            log_trace("try_kakao_entry_once", "click failed")
            continue

        log_trace("try_kakao_entry_once", "clicked")

        # expect_page 대신 짧은 폴링으로 새 탭/팝업을 감지한다.
        popup = None
        start = time.time()
        while (time.time() - start) * 1000 < 4500:
            now_pages = list(page.context.pages)
            if len(now_pages) > len(pages_before):
                for candidate in reversed(now_pages):
                    if candidate not in pages_before:
                        popup = candidate
                        break
                if popup:
                    break

            # 현재 페이지 URL이 이미 로그인 도메인으로 바뀌면 팝업이 아닌 same-tab 전환이다.
            if safe_url(page) != before_url:
                break
            page.wait_for_timeout(120)

        if popup:
            log_trace("try_kakao_entry_once", "popup detected")
            try:
                popup.wait_for_load_state("domcontentloaded", timeout=5000)
            except Exception:
                pass
            return popup
        log_trace("try_kakao_entry_once", "no popup; continue in current page")

        page = wait_for_login_transition(page, timeout_ms=6000)
        page = find_login_form_page(page.context, page, timeout_ms=4000)
        if has_login_form(page):
            return page

    return page


def click_kakao_entry(page):
    # 티스토리 로그인 화면에서 카카오 로그인 화면으로 진입한다.
    log_trace("click_kakao_entry", f"start url={safe_url(page)}")
    start_url = safe_url(page)
    if "tistory.com/auth/login" not in page.url.lower():
        log_nav("click_kakao_entry", start_url, page, "skip:not-tistory-login")
        return page

    # 일부 세션은 hash 상태에서 멈추므로 "진입 재시도 + 복구"를 반복한다.
    login_url = page.url.split("#")[0]
    for idx in range(3):
        log_trace("click_kakao_entry", f"attempt={idx + 1}")
        before_try = safe_url(page)
        page = try_kakao_entry_once(page)
        log_nav("click_kakao_entry", before_try, page, "try_kakao_entry_once")

        before_find = safe_url(page)
        page = find_login_form_page(page.context, page, timeout_ms=5000)
        log_nav("click_kakao_entry", before_find, page, "find_login_form_page")
        if has_login_form(page):
            log_trace("click_kakao_entry", "login form detected")
            return page

        # 복구: 뒤로가기 후 동일 로그인 URL을 새로 열어 상태를 초기화한다.
        before_back = safe_url(page)
        try:
            page.go_back(timeout=4000)
        except Exception:
            pass
        log_nav("click_kakao_entry", before_back, page, "go_back")
        page.wait_for_timeout(700)
        before_goto = safe_url(page)
        try:
            page.goto(login_url, wait_until="domcontentloaded")
        except Exception:
            pass
        log_nav("click_kakao_entry", before_goto, page, "goto(login_url)")
        page.wait_for_timeout(700)

    before_last = safe_url(page)
    page = find_login_form_page(page.context, page, timeout_ms=5000)
    log_nav("click_kakao_entry", before_last, page, "final find_login_form_page")
    log_trace("click_kakao_entry", "end")
    return page


def recover_kakao_login_stall(page, attempts: int = 2):
    """
    로그인 페이지가 멈춘 상태일 때 사용자의 수동 행동을 자동으로 재현한다.
    Reproduce the manual workaround:
    - go back from stuck Kakao login page
    - return to tistory login page
    - click Kakao-entry again
    """
    for i in range(attempts):
        print(f"[login] recovery attempt {i + 1}: back -> re-enter")
        before_back = safe_url(page)
        try:
            page.go_back(timeout=5000)
        except Exception:
            pass
        log_nav("recover_kakao_login_stall", before_back, page, "go_back")
        page.wait_for_timeout(800)
        before_goto = safe_url(page)
        try:
            # Ensure we are on a stable tistory login URL before re-clicking entry button.
            page.goto(
                "https://www.tistory.com/auth/login",
                wait_until="domcontentloaded",
            )
        except Exception:
            pass
        log_nav(
            "recover_kakao_login_stall",
            before_goto,
            page,
            "goto(tistory-login)",
        )
        page.wait_for_timeout(600)
        before_entry = safe_url(page)
        page = click_kakao_entry(page)
        log_nav("recover_kakao_login_stall", before_entry, page, "click_kakao_entry")
        before_wait = safe_url(page)
        page = wait_for_login_transition(page, timeout_ms=10000)
        log_nav(
            "recover_kakao_login_stall", before_wait, page, "wait_for_login_transition"
        )
        before_find = safe_url(page)
        page = find_login_form_page(page.context, page, timeout_ms=10000)
        log_nav("recover_kakao_login_stall", before_find, page, "find_login_form_page")
        try:
            ensure_login_page_responsive(page, timeout_ms=4000)
            print("[login] recovery succeeded")
            return page
        except Exception:
            continue
    return page


def diagnostic(page) -> str:
    # 장애 분석용으로 현재 문서/프레임의 입력필드와 폼 정보를 수집한다.
    try:
        data = page.evaluate(
            """() => ({
                title: document.title,
                url: location.href,
                inputs: Array.from(document.querySelectorAll('input')).slice(0, 15).map(i => ({
                    id: i.id || '', name: i.name || '', type: i.type || '', cls: i.className || ''
                })),
                forms: Array.from(document.querySelectorAll('form')).slice(0, 6).map(f => ({
                    id: f.id || '', cls: f.className || '', action: f.action || f.getAttribute('action') || ''
                }))
            })"""
        )
        frame_infos = []
        for fr in list(getattr(page, "frames", []))[:6]:
            try:
                frame_infos.append(
                    {
                        "url": fr.url,
                        "name": fr.name,
                        "input_count": fr.locator("input").count(),
                        "form_count": fr.locator("form").count(),
                    }
                )
            except Exception:
                continue
        return str({"main": data, "frames": frame_infos})
    except Exception as exc:
        return f"diagnostic failed: {exc}"


def ensure_login_page_responsive(page, timeout_ms: int = 5000) -> None:
    """
    로그인 페이지는 열렸지만 입력이 불가능한 "멈춤 상태"를 조기 감지한다.
    (사용자 체감: 페이지는 보이는데 아무 동작도 안 됨)
    """
    try:
        wait_editable(page, PW_SELECTORS + ID_SELECTORS, timeout_ms=timeout_ms)
        return
    except PlaywrightTimeoutError as exc:
        pass

    details = {"url": page.url, "diag": diagnostic(page)}
    try:
        # 가시성/활성 상태를 추가로 수집해 원인 파악에 도움을 준다.
        details["visibility_probe"] = page.evaluate(
            """() => {
                const sels = [
                    "input#loginId--1",
                    "input[name='loginId']",
                    "input#password--2",
                    "input[name='password']",
                    "button.btn_g.highlight.submit",
                    "button[type='submit']"
                ];
                const out = {};
                for (const s of sels) {
                    const el = document.querySelector(s);
                    if (!el) {
                        out[s] = { found: false };
                        continue;
                    }
                    const st = window.getComputedStyle(el);
                    const rect = el.getBoundingClientRect();
                    out[s] = {
                        found: true,
                        disabled: !!el.disabled,
                        readOnly: !!el.readOnly,
                        display: st.display,
                        visibility: st.visibility,
                        opacity: st.opacity,
                        pointerEvents: st.pointerEvents,
                        w: Math.round(rect.width),
                        h: Math.round(rect.height)
                    };
                }
                return out;
            }"""
        )
    except Exception:
        pass

    raise RuntimeError(
        "Login page opened, but no interactable id/password field within 5 seconds.\n"
        "Possible causes: iframe focus/overlay/captcha/security challenge.\n"
        f"{details}"
    ) from exc


def login_kakao(page, user_id: str, password: str):
    # 카카오 로그인 전체 플로우:
    # 1) 카카오 진입 2) 폼 감지/복구 3) 입력 4) 제출 5) 리다이렉트 확인
    log_trace("login_kakao", "start")
    print(f"[login] start: {page.url}")
    page.wait_for_load_state("domcontentloaded")
    before_entry = safe_url(page)
    page = click_kakao_entry(page)
    log_nav("login_kakao", before_entry, page, "click_kakao_entry")
    print(f"[login] after kakao-entry click: {page.url}")
    before_wait = safe_url(page)
    page = wait_for_login_transition(page, timeout_ms=10000)
    log_nav("login_kakao", before_wait, page, "wait_for_login_transition")
    before_find = safe_url(page)
    page = find_login_form_page(page.context, page, timeout_ms=12000)
    log_nav("login_kakao", before_find, page, "find_login_form_page")
    print(f"[login] login-form page: {page.url}")
    log_trace("login_kakao", "checking responsive login page")
    try:
        ensure_login_page_responsive(page, timeout_ms=5000)
    except RuntimeError:
        # 일부 세션은 1회 뒤로가기/재진입 전까지 폼이 멈춘다.
        log_trace("login_kakao", "responsive check failed; start recovery")
        page = recover_kakao_login_stall(page, attempts=2)
        ensure_login_page_responsive(page, timeout_ms=5000)

    # 계정 선택 UI가 먼저 나오면 로그인 폼으로 전환한다.
    if click_any(page, ALT_ACCOUNT_SELECTORS):
        before_alt_wait = safe_url(page)
        page = wait_for_login_transition(page, timeout_ms=8000)
        log_nav("login_kakao", before_alt_wait, page, "wait_after_alt_account")
        before_alt_find = safe_url(page)
        page = find_login_form_page(page.context, page, timeout_ms=10000)
        log_nav("login_kakao", before_alt_find, page, "find_after_alt_account")

    try:
        wait_any(page, PW_SELECTORS + ID_SELECTORS + ALT_ACCOUNT_SELECTORS, timeout_ms=22000)
        if any_visible(page, ALT_ACCOUNT_SELECTORS, timeout_ms=800):
            click_any(page, ALT_ACCOUNT_SELECTORS)
            page = find_login_form_page(page.context, page, timeout_ms=10000)
        wait_any(page, SUBMIT_SELECTORS, timeout_ms=15000)
    except PlaywrightTimeoutError as exc:
        raise RuntimeError(
            "Could not find Kakao login form fields.\n"
            f"URL: {page.url}\n"
            f"{diagnostic(page)}"
        ) from exc

    id_ok = fill_field(page, ID_SELECTORS, user_id)
    print(f"[login] id filled: {id_ok}")
    pw_ok = fill_field(page, PW_SELECTORS, password)
    print(f"[login] pw filled: {pw_ok}")

    # ID 입력 후 비밀번호 입력 단계가 분리된 화면이면 Next를 1회 누른다.
    if id_ok and not pw_ok:
        click_any(page, NEXT_SELECTORS)
        page = find_login_form_page(page.context, page, timeout_ms=8000)
        pw_ok = fill_field(page, PW_SELECTORS, password)

    # 일부 세션은 비밀번호만 요구하므로 pw 기준으로만 최종 판정한다.
    if not pw_ok:
        raise RuntimeError(
            "Found login form, but failed to fill id/password.\n"
            f"URL: {page.url}\n"
            f"{diagnostic(page)}"
        )

    # 브라우저 값이 실제로 반영됐는지 한번 더 검증한다.
    values = page.evaluate(
        """() => ({
            idv: (document.querySelector("input[name='loginId'],input[id*='loginId']") || {}).value || '',
            pwv: ((document.querySelector("input[name='password'],input[type='password']") || {}).value || '').length
        })"""
    )
    if int(values.get("pwv", 0)) == 0:
        raise RuntimeError("Input values were not persisted in fields.")

    submitted = False
    # 1차 제출: 버튼 클릭
    if click_any(page, SUBMIT_SELECTORS):
        submitted = True
        print("[login] submit clicked")
    else:
        print("[login] submit button click failed")

    # 2차 제출: Enter 키 (포커스/상태 이슈로 클릭이 무시되는 경우 대비)
    if needs_login(page.url):
        try:
            page.keyboard.press("Enter")
            submitted = True
            print("[login] Enter pressed")
        except Exception:
            pass

    # 3차 제출: form.requestSubmit()/submit() 직접 호출
    if needs_login(page.url):
        scopes = [page] + list(getattr(page, "frames", []))
        for scope in scopes:
            try:
                did = bool(
                    scope.evaluate(
                        """() => {
                            const form = document.querySelector("div.login_kakaomail form, form");
                            if (!form) return false;
                            if (typeof form.requestSubmit === "function") {
                                form.requestSubmit();
                            } else {
                                form.submit();
                            }
                            return true;
                        }"""
                    )
                )
            except Exception:
                continue
            if did:
                submitted = True
                print("[login] form submit fallback executed")
                break

    if not submitted:
        raise RuntimeError("Failed to submit login form.")

    print("[login] waiting for redirect after submit")
    # 인증 처리 후 티스토리로 돌아올 때까지 잠시 대기한다.
    before_redirect_wait = safe_url(page)
    try:
        page.wait_for_url(lambda u: not needs_login(u), timeout=20000)
    except Exception:
        pass
    log_nav("login_kakao", before_redirect_wait, page, "wait_for_url(not needs_login)")

    try:
        page.wait_for_load_state("domcontentloaded", timeout=5000)
    except Exception:
        pass

    if needs_login(page.url):
        # 여전히 로그인 URL이면 화면 오류 문구를 수집해 포함한다.
        login_error = ""
        try:
            login_error = page.evaluate(
                """() => {
                    const cands = [
                        ".txt_error",
                        ".desc_error",
                        ".item_tf .txt_info",
                        ".screen_out + .txt_info"
                    ];
                    for (const s of cands) {
                        const el = document.querySelector(s);
                        if (el && el.textContent) return el.textContent.trim();
                    }
                    return "";
                }"""
            ) or ""
        except Exception:
            pass

        extra = f" login_error={login_error!r}" if login_error else ""
        raise RuntimeError(
            "Submitted login form, but still on Kakao auth page.\n"
            f"URL: {page.url}.{extra}\n"
            f"{diagnostic(page)}"
        )
    log_trace("login_kakao", "end")
    return page


def wait_until_logged_in(page, timeout_ms: int = 12000) -> bool:
    # 지정 시간 동안 로그인 해제(인증 URL 탈출) 여부를 폴링한다.
    start = time.time()
    while (time.time() - start) * 1000 < timeout_ms:
        if not needs_login(page.url):
            return True
        page.wait_for_timeout(300)
    return not needs_login(page.url)


def run() -> int:
    # 엔트리포인트: URL 검증 -> 환경변수 로드 -> 브라우저 실행 -> 로그인 -> 세션 저장
    log_trace("run", "start")
    args = parse_args()
    try:
        validate_target_url(args.target_url)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    load_dotenv()
    user_id = os.getenv("TISTORY_ID")
    password = os.getenv("TISTORY_PW")
    state_file = Path(args.state_file)

    with sync_playwright() as p:
        # 기존 상태 파일이 있으면 재사용해 재로그인 비용을 줄인다.
        browser = p.chromium.launch(headless=args.headless)
        context_kwargs = {}
        if state_file.exists():
            context_kwargs["storage_state"] = str(state_file.resolve())
        context = browser.new_context(**context_kwargs)
        page = context.new_page()

        # 목표 페이지로 먼저 이동하고, 로그인 페이지로 리디렉션되면 로그인 진행.
        before_start_goto = safe_url(page)
        page.goto(args.target_url, wait_until="domcontentloaded")
        log_nav("run", before_start_goto, page, "goto(target_url)")

        if needs_login(page.url):
            log_trace("run", "needs_login=True; entering login flow")
            if not user_id or not password:
                print("Set TISTORY_ID and TISTORY_PW in .env.", file=sys.stderr)
                browser.close()
                return 1
            try:
                page = login_kakao(page, user_id, password)
            except RuntimeError as exc:
                print(f"[login] auto-login failed: {exc}", file=sys.stderr)
                # keep-open이면 사용자가 직접 캡차/MFA를 마무리할 시간을 준다.
                if args.keep_open and needs_login(page.url):
                    print(
                        "Complete captcha/MFA manually in the open browser. "
                        "After login finishes, session will be saved automatically."
                    )
                    try:
                        while needs_login(page.url):
                            page.wait_for_timeout(1000)
                    except KeyboardInterrupt:
                        browser.close()
                        return 1
                else:
                    browser.close()
                    return 1
            wait_until_logged_in(page, timeout_ms=20000)
            if not needs_login(page.url):
                # 로그인 성공 후 원래 목표 URL로 재진입.
                before_final_goto = safe_url(page)
                page.goto(args.target_url, wait_until="domcontentloaded")
                log_nav("run", before_final_goto, page, "goto(target_url after login)")

        if needs_login(page.url):
            if args.keep_open:
                # 자동화가 끝까지 못 갔을 때 수동 완료 대기 모드.
                print(
                    "Still on auth page. Complete captcha/MFA manually in the open browser."
                )
                print("After completion, session will be saved automatically.")
                try:
                    while needs_login(page.url):
                        page.wait_for_timeout(1000)
                except KeyboardInterrupt:
                    browser.close()
                    return 1

                try:
                    before_keepopen_goto = safe_url(page)
                    page.goto(args.target_url, wait_until="domcontentloaded")
                except Exception:
                    pass
                log_nav("run", before_keepopen_goto, page, "goto(target_url keep-open)")
            else:
                print(
                    "Still on auth page. Complete captcha/MFA manually, then rerun.",
                    file=sys.stderr,
                )
                browser.close()
                return 1

        if needs_login(page.url):
            print(
                "Still on auth page. Complete captcha/MFA manually, then rerun.",
                file=sys.stderr,
            )
            browser.close()
            return 1

        # 다음 실행에서 재사용할 수 있도록 인증 상태를 저장한다.
        context.storage_state(path=str(state_file.resolve()))
        print(f"Done: {page.url}")
        print(f"Session saved: {state_file.resolve()}")

        if args.keep_open:
            print("Keeping browser open. Press Ctrl+C to exit.")
            try:
                while True:
                    page.wait_for_timeout(1000)
            except KeyboardInterrupt:
                pass

        browser.close()
    log_trace("run", "end")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
