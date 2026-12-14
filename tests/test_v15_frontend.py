"""v1.5 生产资产、双主题令牌、SVG/头像包与零外联 CSP 契约。"""

import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "app" / "web"
TEMPLATES = WEB / "templates"
STATIC = WEB / "static"
JS = STATIC / "js"

PAGE_NAMES = {
    "index", "login", "404", "majors", "major_detail", "course_detail", "resource_detail",
    "document_source", "library", "library_chat", "library_review", "board", "post_new",
    "post_detail", "search", "me", "review", "admin_review", "admin",
}
MACRO_NAMES = {"base", "_brand", "_components", "_page_header", "_icons", "_illustrations", "_precheck"}
ALL_TEMPLATES = PAGE_NAMES | MACRO_NAMES

LEGACY_PALETTE_RE = re.compile(
    r"(?:text|bg|border|divide|ring|from|to|via|hover:bg|hover:text|hover:border)-"
    r"(?:slate|gray|zinc|neutral|red|emerald|amber|green|blue|indigo|sky|rose|orange|yellow|teal|cyan)"
    r"-\d{2,3}"
)
INLINE_HANDLER_RE = re.compile(r"(?<![@\w:-])on(?:click|change|submit|load|error|keydown|input)\s*=")
EXTERNAL_URL_RE = re.compile(r"(?:src|href)=[\"']https?://")


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_all_26_templates_enforce_csp_semantic_tokens_and_zero_external_assets():
    html_files = {p.stem for p in TEMPLATES.glob("*.html")}
    assert ALL_TEMPLATES == html_files
    assert len(ALL_TEMPLATES) == 26

    for name in sorted(ALL_TEMPLATES):
        text = read(TEMPLATES / f"{name}.html")
        for tag in re.findall(r"<script\b[^>]*>", text):
            assert "src=" in tag or 'type="application/json"' in tag, f"{name}: inline script {tag}"
        assert not INLINE_HANDLER_RE.search(text), f"{name}: inline event handler"
        assert not re.search(r"(?<![:\w-])style\s*=", text), f"{name}: inline style="
        assert "bg-white" not in text, f"{name}: hardcoded bg-white"
        assert "ring-white" not in text, f"{name}: hardcoded ring-white"
        assert not EXTERNAL_URL_RE.search(text), f"{name}: external URL"
        assert not LEGACY_PALETTE_RE.search(text), f"{name}: legacy palette utility"
        # |tojson 输出双引号 JSON 字符串时，外层属性须使用单引号或配合 |forceescape，防 HTML 提前截断
        assert not re.search(r'="[^"]*\|tojson\b(?!\|forceescape)', text), (
            f"{name}: unescaped |tojson inside double-quoted HTML attribute"
        )


def test_vendor_manifest_local_assets_and_sha256_integrity():
    manifest_path = STATIC / "vendor" / "MANIFEST.json"
    assert manifest_path.exists()
    manifest = json.loads(read(manifest_path))
    names = {lib["name"] for lib in manifest["libraries"]}
    assert {
        "gsap",
        "katex",
        "@fontsource/plus-jakarta-sans",
        "@fontsource/jetbrains-mono",
    }.issubset(names)

    gsap_lib = next(lib for lib in manifest["libraries"] if lib["name"] == "gsap")
    katex_lib = next(lib for lib in manifest["libraries"] if lib["name"] == "katex")
    assert gsap_lib["version"] == "3.12.7"
    assert katex_lib["version"] == "0.16.47"

    total_files = 0
    for lib in manifest["libraries"]:
        for entry in lib["files"]:
            file_path = ROOT / entry["path"]
            assert file_path.exists(), f"missing vendored file: {entry['path']}"
            raw = file_path.read_bytes()
            assert len(raw) == entry["size"], f"size mismatch: {entry['path']}"
            digest = hashlib.sha256(raw).hexdigest()
            assert digest == entry["sha256"], f"sha256 mismatch: {entry['path']}"
            total_files += 1
    assert total_files >= 30


def test_brand_icons_and_8_builtin_avatars_exist():
    favicon = STATIC / "favicon.svg"
    ico = ROOT / "client" / "assets" / "icon.ico"
    png = ROOT / "client" / "assets" / "icon-256.png"
    for asset in (favicon, ico, png):
        assert asset.exists(), f"missing asset: {asset}"
        assert asset.stat().st_size > 0, f"empty asset: {asset}"

    for idx in range(1, 9):
        avatar = STATIC / "avatars" / f"island-{idx}.svg"
        assert avatar.exists(), f"missing avatar: {avatar}"
        content = read(avatar)
        assert "<svg" in content and len(content) > 64


def test_base_theme_init_first_and_compiled_dual_theme_css_without_play_cdn():
    base = read(TEMPLATES / "base.html")
    scripts = re.findall(r"<script\b[^>]*>", base)
    assert scripts, "base.html missing scripts"
    assert "/static/js/theme-init.js" in scripts[0], "theme-init.js must be first <script> in <head>"
    theme_pos = base.index("/static/js/theme-init.js")
    css_pos = base.index("/static/dist/app.css")
    assert theme_pos < css_pos, "theme-init.js must execute before stylesheet load"

    assert "/static/vendor/tailwind-3.4.16.js" not in base
    assert "/static/vendor/motion-10.18.0.min.js" not in base
    assert not (STATIC / "vendor" / "tailwind-3.4.16.js").exists()
    assert not (STATIC / "vendor" / "motion-10.18.0.min.js").exists()
    assert not (JS / "tailwind-config.js").exists()

    dist_css = STATIC / "dist" / "app.css"
    assert dist_css.exists() and dist_css.stat().st_size > 20_000
    css_text = read(dist_css)
    assert 'data-theme="light"' in css_text or "data-theme=light" in css_text
    assert 'data-theme="dark"' in css_text or "data-theme=dark" in css_text
    assert "--surface-page" in css_text and "--brand-bright" in css_text
