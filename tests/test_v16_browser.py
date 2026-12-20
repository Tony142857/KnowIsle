"""v1.6 温润极光玻璃风双主题浏览器、交互特效与真实 DeepSeek LLM 全链路质量门槛。"""

import json
import os
import re
import time
from pathlib import Path

import pytest

sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
expect = pytest.importorskip("playwright.sync_api").expect

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "tests" / "artifacts" / "v16"
DOCS_SHOTS = ROOT / "docs" / "images" / "v16"
AXE = (ROOT / "tests" / "fixtures" / "browser" / "axe-4.10.3.min.js").read_text(encoding="utf-8")
AXE_URL = "/__v16_axe__.js"
BASE = os.environ.get("V16_BASE_URL", os.environ.get("BASE_URL", "http://host.docker.internal:8080"))
REQUIRE_CSP = os.environ.get("V16_REQUIRE_CSP", os.environ.get("REQUIRE_CSP", "1")) == "1"

ACCOUNTS = {
    "student": ("20260001", "zhangsan@demo.stu.example.edu.cn"),
    "reviewer": ("20260101", "lisi@demo.stu.example.edu.cn"),
    "reviewer2": ("20260102", "wangwu@demo.stu.example.edu.cn"),
    "builder": ("20260201", "zhaoliu@demo.stu.example.edu.cn"),
    "admin": ("20230001", "admin@stu.example.edu.cn"),
}
VIEWPORTS = ((360, 800), (390, 844), (768, 1024), (1280, 900), (1440, 960))
_SESSION_COOKIES: dict[str, list[dict]] = {}


def docs_shot(page, name: str) -> None:
    DOCS_SHOTS.mkdir(parents=True, exist_ok=True)
    page.evaluate("() => document.fonts.ready")
    page.wait_for_timeout(650)
    page.screenshot(path=str(DOCS_SHOTS / f"{name}.png"), full_page=True)


def set_theme(page, theme: str) -> None:
    page.evaluate(
        """(t) => {
          localStorage.setItem('zhiyu:theme', t);
          document.documentElement.dataset.theme = t;
          window.dispatchEvent(new CustomEvent('zy:theme-change', {detail: {theme: t}}));
        }""",
        theme,
    )
    page.wait_for_timeout(180)


def login(page, role: str) -> None:
    cached = _SESSION_COOKIES.get(role)
    if cached is not None:
        page.context.clear_cookies()
        page.context.add_cookies(cached)
        page.goto(BASE + "/", wait_until="domcontentloaded")
        return

    page.context.clear_cookies()
    student_no, email = ACCOUNTS[role]
    payload = {}
    for attempt in range(4):
        response = page.request.post(
            BASE + "/api/auth/email/code",
            data={"student_no": student_no, "email": email},
        )
        if response.status != 429:
            payload = response.json()
            break
        ctype = response.headers.get("content-type", "")
        wait_sec = 13
        if "json" in ctype:
            body_json = response.json()
            match = re.search(r"(\d+)\s*秒", body_json.get("detail", ""))
            if match:
                wait_sec = int(match.group(1)) + 1
        assert attempt < 3, f"发码持续限流: {response.status} {response.text()}"
        page.wait_for_timeout(wait_sec * 1000)

    assert "dev_code" in payload, payload
    verified = page.request.post(
        BASE + "/api/auth/email/verify",
        data={"student_no": student_no, "email": email, "code": payload["dev_code"]},
    )
    if verified.status == 429:
        page.wait_for_timeout(13000)
        verified = page.request.post(
            BASE + "/api/auth/email/verify",
            data={"student_no": student_no, "email": email, "code": payload["dev_code"]},
        )
    assert verified.ok, verified.text()
    body = verified.json()
    assert not body.get("need_profile"), body
    _SESSION_COOKIES[role] = page.context.cookies()
    page.goto(BASE + "/", wait_until="domcontentloaded")


def json_get(page, path: str) -> dict:
    return page.evaluate(
        """async (p) => {
          const r = await fetch(new URL(p, location.origin));
          if (!r.ok) throw new Error(p + ': ' + r.status);
          return r.json();
        }""",
        path,
    )


def assert_layout(page, name: str, width: int, check_nav_height: bool = True) -> None:
    h1 = page.locator("h1")
    expect(h1).to_have_count(1)
    expect(h1.first).to_be_visible()
    if check_nav_height and width >= 1280:
        nav_box = page.locator("header nav").first.bounding_box()
        assert nav_box is not None and nav_box["height"] <= 72, (name, nav_box)

    overflow = page.evaluate("""() => {
      const root = document.documentElement;
      return {
        scroll: root.scrollWidth,
        client: root.clientWidth,
        offenders: [...document.querySelectorAll('body *')].filter(el => {
          if (el.closest('.pointer-events-none')) return false;
          const rect = el.getBoundingClientRect();
          return rect.width && (rect.right > root.clientWidth + 2 || rect.left < -2);
        }).slice(0, 5).map(el => el.tagName + '.' + el.className)
      };
    }""")
    assert overflow["scroll"] <= overflow["client"] + 2, (name, overflow)
    assert not overflow["offenders"], (name, overflow["offenders"])


def axe_violations(page) -> None:
    page.route(
        "**" + AXE_URL,
        lambda route: route.fulfill(status=200, content_type="application/javascript", body=AXE),
    )
    try:
        page.add_script_tag(url=BASE + AXE_URL)
        result = page.evaluate("""async () => {
          const tags = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'];
          const report = await axe.run(document, {runOnly: {type: 'tag', values: tags}});
          return report.violations.filter(v => ['critical', 'serious'].includes(v.impact))
            .map(v => ({
              id: v.id,
              impact: v.impact,
              description: v.description,
              targets: v.nodes.slice(0, 3).map(n => n.target.join(' '))
            }));
        }""")
    finally:
        page.unroute("**" + AXE_URL)
    assert result == [], json.dumps(result, ensure_ascii=False, indent=2)


def discover(page, role: str) -> dict[str, str | None]:
    page.goto(BASE + "/", wait_until="domcontentloaded")
    majors = json_get(page, "/api/majors")["items"]
    courses = json_get(page, "/api/courses?size=100")["items"]
    resources = json_get(page, "/api/resources?size=50")["items"] if role != "anonymous" else []
    posts = json_get(page, "/api/posts?size=100")["items"]
    major_id = majors[0]["id"] if majors else 1
    course_id = resources[0]["course_id"] if resources else (courses[0]["id"] if courses else 1)
    resource_id = None
    post_id = posts[0]["id"] if posts else 1
    source_id = None
    for item in resources:
        page.goto(f"{BASE}/resources/{item['id']}", wait_until="domcontentloaded")
        links = page.locator('a[href^="/documents/"]')
        if links.count() == 0:
            continue
        href = links.first.get_attribute("href") or ""
        m = re.search(r"/documents/(\d+)/source", href)
        if not m:
            continue
        candidate = int(m.group(1))
        if page.request.get(f"{BASE}/documents/{candidate}/source").status == 200:
            resource_id = item["id"]
            source_id = candidate
            break
    return {
        "index": "/",
        "login": "/login",
        "404": "/no-such-page-v16",
        "majors": "/majors",
        "major_detail": f"/majors/{major_id}",
        "course_detail": f"/courses/{course_id}",
        "resource_detail": f"/resources/{resource_id}" if resource_id else None,
        "document_source": f"/documents/{source_id}/source" if source_id else None,
        "library": "/library",
        "library_chat": f"/library/chat?course_id={course_id}",
        "library_review": f"/library/review?course_id={course_id}",
        "board": "/boards/qa",
        "post_new": "/posts/new?board=qa",
        "post_detail": f"/posts/{post_id}",
        "search": "/search",
        "me": "/me",
        "review": "/review",
        "admin_review": "/admin/review",
        "admin": "/admin",
    }


def page_routes(role: str) -> dict[str, bool]:
    return {
        "index": True, "login": True, "404": True, "majors": True,
        "major_detail": True, "course_detail": True, "resource_detail": role != "anonymous",
        "document_source": role != "anonymous", "library": role != "anonymous",
        "library_chat": role != "anonymous", "library_review": role != "anonymous",
        "board": True, "post_new": role != "anonymous", "post_detail": True,
        "search": role != "anonymous", "me": role != "anonymous",
        "review": role in {"reviewer", "admin"}, "admin_review": role == "admin",
        "admin": role == "admin",
    }


def upload_and_wait(card, page, fixture_path: Path) -> int:
    card.locator('[data-upload-course], [data-slot="upload-toggle"]').first.click()
    card.locator('input[type="file"]').first.set_input_files(str(fixture_path))
    with page.expect_response(
        lambda r: r.request.method == "POST" and re.search(r"/api/documents/?$", r.url),
        timeout=60000,
    ) as resp_info:
        card.locator('button:has-text("开始上传"), [data-slot="upload-button"]').first.click()
    resp = resp_info.value
    assert resp.status < 400, resp.text()
    doc_id = int(resp.json()["document_id"])
    status = {}
    for _ in range(120):
        status = json_get(page, f"/api/documents/{doc_id}/status")
        if status.get("status") == "failed":
            raise AssertionError(f"文档解析失败: {status}")
        if status.get("status") == "parsed" and status.get("chunk_count", 0) > 0:
            break
        page.wait_for_timeout(500)
    else:
        raise AssertionError(f"文档解析超时: {status}")
    page.wait_for_timeout(600)
    return doc_id


def test_v16_all_pages_dual_theme_viewports_axe_and_csp():
    errors: list[str] = []
    failures: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
        for role in ("anonymous", "student", "reviewer", "builder", "admin"):
            context = browser.new_context(
                viewport={"width": 1280, "height": 900}, ignore_https_errors=True
            )
            page = context.new_page()

            def on_console(msg, pg=page):
                expected_404 = msg.location.get("url") == BASE + "/no-such-page-v16"
                expected_429 = "/api/auth/email/code" in msg.text and "429" in msg.text
                if msg.type == "error" and not expected_404 and not expected_429:
                    errors.append(f"console:{pg.url}:{msg.text}@{msg.location.get('url')}")

            def on_page_error(exc, pg=page):
                errors.append(f"pageerror:{pg.url}:{exc}")

            def on_request(req):
                if not req.url.startswith((BASE, "data:", "blob:")):
                    errors.append(f"external:{req.url}")

            page.on("console", on_console)
            page.on("pageerror", on_page_error)
            page.on("request", on_request)

            if role != "anonymous":
                login(page, role)

            routes = {k: v for k, v in discover(page, role).items() if v and page_routes(role)[k]}
            for name, path in routes.items():
                for width, height in VIEWPORTS:
                    try:
                        page.set_viewport_size({"width": width, "height": height})
                        set_theme(page, "light")
                        response = page.goto(BASE + path, wait_until="networkidle")
                        status = response.status if response else None
                        assert response and status < 500, (role, name, status)
                        if REQUIRE_CSP:
                            csp = response.headers.get("content-security-policy", "")
                            assert "default-src 'self'" in csp, csp
                            assert "script-src 'self' 'unsafe-eval'" in csp, csp

                        assert_layout(page, f"{role}:{name}:light:{width}", width)
                        if width in (390, 1280):
                            axe_violations(page)

                        set_theme(page, "dark")
                        assert_layout(page, f"{role}:{name}:dark:{width}", width)
                        if width in (390, 1280):
                            axe_violations(page)

                        set_theme(page, "light")
                    except Exception as exc:
                        failures.append(f"{role}:{name}:{width}\n{exc}")

                if role == "anonymous" and name == "login":
                    page.set_viewport_size({"width": 1440, "height": 960})
                    set_theme(page, "light")
                    docs_shot(page, "login-light-desktop")
                elif role == "student" and name == "index":
                    page.set_viewport_size({"width": 1440, "height": 960})
                    set_theme(page, "light")
                    docs_shot(page, "home-light-desktop")
                    set_theme(page, "dark")
                    docs_shot(page, "home-dark-desktop")
                    set_theme(page, "light")
                elif role == "student" and name == "course_detail":
                    page.set_viewport_size({"width": 1440, "height": 960})
                    set_theme(page, "light")
                    docs_shot(page, "course-light-desktop")
                elif role == "admin" and name == "admin_review":
                    page.set_viewport_size({"width": 1440, "height": 960})
                    set_theme(page, "light")
                    docs_shot(page, "review-desktop")
            context.close()
        browser.close()
    problems = errors + failures
    assert problems == [], "\n\n".join(problems)


def test_v16_keyboard_zoom_forced_colors_and_reduced_motion():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
        context = browser.new_context(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
        page = context.new_page()
        login(page, "student")
        routes = discover(page, "student")

        for path in (routes["index"], routes["course_detail"]):
            page.goto(BASE + path, wait_until="networkidle")
            assert page.locator('script[src*="gsap.min.js"]').count() == 0
            assert page.locator('script[src*="ScrollTrigger.min.js"]').count() == 0
            assert page.locator('script[src*="Flip.min.js"]').count() == 0
            assert page.locator('script[src*="fx.min.js"]').count() == 0
            assert page.locator("h1").first.evaluate("el => getComputedStyle(el).opacity") == "1"

        page.goto(BASE + "/", wait_until="networkidle")
        page.keyboard.press("Tab")
        active_tag = page.evaluate("document.activeElement && document.activeElement.tagName")
        assert active_tag in {"A", "BUTTON", "INPUT"}

        page.keyboard.press("Control+k")
        expect(page.locator("#zy-cmd-input")).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.locator("#zy-cmd-input")).to_be_hidden()

        # 200% 浏览器缩放等效重排（1280×900 → 640×450 CSS 视口，WCAG 1.4.10 Reflow）
        page.set_viewport_size({"width": 640, "height": 450})
        assert_layout(page, "home-zoom-200", 640, check_nav_height=False)
        page.goto(BASE + "/library", wait_until="networkidle")
        assert_layout(page, "library-zoom-200", 640, check_nav_height=False)

        page.set_viewport_size({"width": 1280, "height": 900})
        page.emulate_media(forced_colors="active")
        assert_layout(page, "library-forced-colors", 1280, check_nav_height=False)
        browser.close()


def test_v16_aurora_showcase_and_course_flip():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
        context = browser.new_context(viewport={"width": 1440, "height": 960})
        page = context.new_page()

        # 1. 暖色手册插画加载、外观预览取消与账号主题持久化
        page.goto(BASE + "/", wait_until="networkidle")
        cover = page.locator("#hero-stage img")
        expect(cover).to_be_visible()
        assert cover.evaluate("img => img.complete && img.naturalWidth > 0")
        original = page.locator("html").get_attribute("data-tone")
        page.locator("nav [data-appearance-open]").first.click()
        dialog = page.locator("#appearance")
        expect(dialog).to_be_visible()
        expect(dialog.locator('[name="tone"]')).to_have_count(5)
        dialog.get_by_label("薄荷绿").check()
        expect(page.locator("html")).to_have_attribute("data-tone", "mint")
        dialog.get_by_role("button", name="取消", exact=True).click()
        expect(page.locator("html")).to_have_attribute("data-tone", original)
        set_theme(page, "light")
        page.locator(".theme-toggle:visible").first.click()
        assert page.evaluate("document.documentElement.dataset.theme") == "dark"
        assert page.evaluate("window.ZYJournal.read().mode") == "dark"
        page.reload(wait_until="networkidle")
        assert page.evaluate("document.documentElement.dataset.theme") == "dark"
        page.locator(".theme-toggle:visible").first.click()
        assert page.evaluate("document.documentElement.dataset.theme") == "light"

        # 2. 首页 3 Tab 交互展台（AI 溯源问答 / 考前智能自测 / 课程共建沉淀）
        showcase = page.locator('section[aria-label="产品能力实时体验台"]')
        showcase.scroll_into_view_if_needed()
        showcase.locator("button.cite-pill", has_text="[2]").click()
        expect(showcase).to_contain_text("已聚焦 [2]")

        showcase.get_by_role("tab", name="考前智能自测").click()
        showcase.locator("button.quiz-option", has_text="B").click()
        expect(showcase).to_contain_text("回答正确")
        expect(showcase).to_contain_text("100%")

        showcase.get_by_role("tab", name="课程共建沉淀").click()
        expect(showcase).to_contain_text("公共上架")

        # 3. 课程详情页网格/列表 Flip 切换
        login(page, "student")
        routes = discover(page, "student")
        page.goto(BASE + routes["course_detail"], wait_until="networkidle")
        grid = page.locator("#course-resource-grid")
        expect(grid).to_be_visible(timeout=10000)
        expect(grid).to_have_class(re.compile(r"\bsm:grid-cols-2\b"))

        page.get_by_role("button", name="列表", exact=True).click()
        expect(grid).to_have_class(re.compile(r"\bgrid-cols-1\b"), timeout=10000)
        page.get_by_role("button", name="网格", exact=True).click()
        expect(grid).to_have_class(re.compile(r"\bsm:grid-cols-2\b"), timeout=10000)

        browser.close()


def test_v16_real_deepseek_e2e_and_screenshots():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        login(page, "student")

        # 1. Ctrl+K 命令面板检索与跳转
        page.goto(BASE + "/", wait_until="networkidle")
        page.keyboard.press("Control+k")
        expect(page.locator("#zy-cmd-input")).to_be_visible()
        page.locator("#zy-cmd-input").fill("数据结构")
        page.wait_for_timeout(500)
        cmd_item = page.locator(".cmd-palette button.cmd-item:visible").first
        expect(cmd_item).to_be_visible(timeout=10000)
        cmd_item.click()
        page.wait_for_load_state("domcontentloaded")

        # 2. 个人资料与内置头像编辑 + 顶栏实时联动
        page.goto(BASE + "/me", wait_until="networkidle")
        page.get_by_role("button", name="编辑资料与头像").click()
        expect(page.locator("#profile-modal")).to_be_visible()
        avatar_btn = page.get_by_role("button", name="选择岛屿头像 3")
        if avatar_btn.get_attribute("aria-pressed") != "true":
            avatar_btn.click()
        page.locator("#profile-grade").fill("2025级")
        page.get_by_role("button", name="保存资料").click()
        expect(page.locator("#profile-modal")).to_be_hidden(timeout=10000)
        top_avatar = page.locator("img[data-top-avatar]").first
        expect(top_avatar).to_have_attribute("src", "/static/avatars/island-3.svg")
        page.reload(wait_until="networkidle")
        expect(top_avatar).to_have_attribute("src", "/static/avatars/island-3.svg")

        # 3. 个人库建课 + 上传 LaTeX 课件 -> 真实 DeepSeek 流式问答 + KaTeX + 溯源 -> 截图 -> 历史 -> 复习
        course_name = f"v16 浏览器验收课程 {time.time_ns()}"
        page.goto(BASE + "/library", wait_until="networkidle")
        page.get_by_role("button", name="新建课程", exact=True).click()
        page.locator("#new-course").fill(course_name)
        page.get_by_role("button", name="创建课程", exact=True).click()
        expect(page.get_by_text(course_name, exact=True)).to_be_visible(timeout=10000)

        cards = page.locator("#semester-groups .glass-card, #sem-section-none .glass-card")
        card = cards.filter(has_text=course_name).first
        chat_href = card.locator('a[href^="/library/chat"]').first.get_attribute("href")
        m_course = re.search(r"course_id=(\d+)", chat_href or "")
        assert m_course, chat_href
        course_id = int(m_course.group(1))

        fixture = ARTIFACTS / "v16-formula-notes.md"
        fixture.parent.mkdir(parents=True, exist_ok=True)
        fixture.write_text(
            f"<!-- {course_name} -->\n# 请求分页与虚拟内存\n\n"
            "发生缺页中断时，有效访问时间（Effective Access Time, EAT）按如下公式计算：\n\n"
            "$$\\text{EAT} = (1 - p)\\cdot t_m + p\\cdot t_f$$\n\n"
            "其中 $p$ 为缺页率，$t_m$ 为内存访问时间，$t_f$ 为缺页中断处理时间。\n",
            encoding="utf-8",
        )
        doc_id = upload_and_wait(card, page, fixture)
        expect(card).to_contain_text("原文溯源")
        expect(card).to_contain_text("投稿到公共库")

        page.goto(f"{BASE}/library/chat?course_id={course_id}", wait_until="networkidle")
        page.locator("#chat-question").fill(
            "请严格使用原文中的 LaTeX 公式格式（含 $$...$$）写出有效访问时间 EAT 的计算式，"
            "并解释 p、t_m、t_f 的含义。"
        )
        page.get_by_role("button", name="发送", exact=True).click()
        expect(page.locator(".md-body:visible").first).to_be_visible(timeout=90000)
        expect(page.locator("body")).to_contain_text("tokens", timeout=90000)
        expect(page.locator("body")).to_contain_text("引用来源", timeout=30000)
        assert page.locator(".md-body .katex").count() >= 1, "Chat answer should render KaTeX DOM"

        # 截取真实渲染了 KaTeX 与引用的对话页精选截图
        page.set_viewport_size({"width": 1440, "height": 960})
        set_theme(page, "light")
        docs_shot(page, "chat-light-desktop")
        set_theme(page, "dark")
        docs_shot(page, "chat-dark-desktop")
        set_theme(page, "light")
        page.set_viewport_size({"width": 390, "height": 844})
        docs_shot(page, "chat-mobile")
        page.set_viewport_size({"width": 1280, "height": 900})

        first_citation = page.locator('a[href*="/documents/"][href*="/source"]').first
        with context.expect_page() as source_info:
            first_citation.click()
        src_page = source_info.value
        src_page.wait_for_load_state("domcontentloaded")
        expect(src_page.locator(".chunk-card").first).to_be_visible()
        src_page.close()

        # 刷新并从历史记录抽屉回看
        page.reload(wait_until="networkidle")
        if page.locator("#chat-history-drawer").is_hidden():
            page.get_by_role("button", name="历史").first.click()
        expect(page.locator("#chat-history-drawer")).to_be_visible()
        history_item = page.locator("#chat-history-drawer .chat-history-item").first
        expect(history_item).to_be_visible(timeout=10000)
        history_item.click()
        expect(page.get_by_text("历史回放")).to_be_visible(timeout=10000)
        expect(page.locator(".md-body:visible").first).to_be_visible()

        # 4. 复习大纲与互动习题
        page.goto(f"{BASE}/library/review?course_id={course_id}", wait_until="networkidle")
        page.get_by_role("button", name="生成复习大纲").click()
        expect(page.locator("#review-outline-print")).to_be_visible(timeout=90000)
        page.locator("#quiz-chapter").select_option(index=1)
        page.locator("#quiz-count").fill("3")
        page.get_by_role("button", name="生成习题").click()
        expect(page.get_by_text("查看答案与解析").first).to_be_visible(timeout=90000)
        if page.locator(".quiz-option").count():
            page.locator(".quiz-option").first.click()
            submit_btn = page.get_by_role("button", name="提交本题")
            if submit_btn.count():
                submit_btn.first.click()
                expect(page.locator("body")).to_contain_text(re.compile(r"回答正确|回答有误"))

        # 5. 投稿 -> 协审/终审（含延迟加载预览 iframe）
        page.goto(BASE + "/library", wait_until="networkidle")
        cards = page.locator("#semester-groups .glass-card, #sem-section-none .glass-card")
        card = cards.filter(has_text=course_name).first
        card.locator('button:has-text("投稿到公共库")').first.click()
        page.locator("#submit-title").fill(f"v16 虚拟内存公式讲义 {doc_id}")
        page.locator("#submit-course").select_option(index=1)
        with page.expect_response(
            lambda r: r.request.method == "POST" and re.search(r"/api/documents/\d+/submit$", r.url),
            timeout=30000,
        ) as sub_resp_info:
            page.get_by_role("button", name="提交投稿").click()
        sub_resp = sub_resp_info.value
        assert sub_resp.status < 400, sub_resp.text()
        task_id = int(sub_resp.json()["review_task_id"])
        expect(page.locator("#submit-title")).to_be_hidden(timeout=10000)

        login(page, "admin")
        task_stage = None
        for _ in range(60):
            tasks_data = json_get(page, "/api/admin/review/tasks")
            hit = next((it for it in tasks_data.get("items", []) if it.get("task_id") == task_id), None)
            if hit and hit.get("stage") in {"co_review", "final"}:
                task_stage = hit.get("stage")
                break
            page.wait_for_timeout(500)
        assert task_stage in {"co_review", "final"}, f"预检超时: task_id={task_id}"

        confirm_dlg = page.locator('[aria-labelledby="zy-confirm-title"]')
        login(page, "reviewer")
        page.goto(f"{BASE}/review?task={task_id}", wait_until="networkidle")
        if page.get_by_role("button", name="通过", exact=True).count():
            page.locator('textarea[aria-label="审核意见"]').fill("内容清晰，v16 协审通过")
            page.get_by_role("button", name="通过", exact=True).click()
            confirm_dlg.get_by_role("button", name="确认通过").click()
            page.wait_for_timeout(800)

        login(page, "admin")
        page.goto(BASE + "/admin/review", wait_until="networkidle")
        if page.locator(f"#final-task-{task_id}").count():
            task_card = page.locator(f"#final-task-{task_id}")
            task_card.get_by_role("button", name="展开并加载预览").click()
            expect(task_card.locator("iframe").first).to_be_visible()
            task_card.get_by_role("button", name="终审通过").click()
            confirm_dlg.get_by_role("button", name="终审通过").click()
            page.wait_for_timeout(800)
        elif page.locator(f"#co-task-{task_id}").count():
            page.locator(f"#co-task-{task_id}").get_by_role("button", name="直审通过").click()
            confirm_dlg.get_by_role("button", name="直审通过").click()
            page.wait_for_timeout(800)

        # 6. 发 QA 帖触发真实 LLM AI 首答 & 验证经验摘要卡片
        login(page, "student")
        page.goto(BASE + "/posts/new?board=qa", wait_until="networkidle")
        page.locator("#post-course").select_option(index=1)
        qa_title = f"v16 真实LLM首答验收 {time.time_ns()}"
        page.locator("#post-title").fill(qa_title)
        page.locator("#post-content").fill("请简述二叉树先序遍历与中序遍历在复习时最容易混淆的点。")
        page.get_by_role("button", name="发布", exact=True).click()
        page.wait_for_url(re.compile(r"/posts/\d+"), timeout=15000)
        expect(page.get_by_text("AI 助教首答")).to_be_visible(timeout=15000)
        expect(page.locator(".ai-card-brand .md-body")).to_be_visible(timeout=90000)

        page.goto(BASE + "/boards/experience", wait_until="networkidle")
        exp_ai_link = page.locator("article.glass-card a[href^='/posts/']").first
        expect(exp_ai_link).to_be_visible()
        exp_ai_link.click()
        expect(page.locator(".ai-card-accent")).to_be_visible(timeout=15000)

        # 7. 管理后台 KPI 总览、去套娃 6 KPI 玻璃卡与运营看板双主题 ECharts 截图
        login(page, "admin")
        page.set_viewport_size({"width": 1440, "height": 960})
        set_theme(page, "light")
        page.goto(BASE + "/admin", wait_until="networkidle")
        expect(page.locator('section[aria-label="治理关键指标"]')).to_be_visible()
        expect(page.get_by_text("待终审资源")).to_be_visible()

        page.goto(BASE + "/admin?tab=dashboard", wait_until="networkidle")
        expect(page.locator('div[role="img"] canvas').first).to_be_visible(timeout=15000)
        assert page.locator('[x-show="tab === \'dashboard\'"] .glass-card').count() >= 7
        page.wait_for_timeout(900)
        docs_shot(page, "admin-light-desktop")

        page.locator(".theme-toggle:visible").first.click()
        assert page.evaluate("document.documentElement.dataset.theme") == "dark"
        expect(page.locator('div[role="img"] canvas').first).to_be_visible(timeout=15000)
        page.wait_for_timeout(900)
        docs_shot(page, "admin-dark-desktop")

        page.locator(".theme-toggle:visible").first.click()
        browser.close()
