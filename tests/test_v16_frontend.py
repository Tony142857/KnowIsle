"""v1.6 温润极光玻璃风、叠影琉璃书屿 Logo、Lucide 1.75px 图标、前端构建产物与 Lenis 隔离契约。"""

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
        assert not re.search(r'="[^"]*\|tojson\b(?!\|forceescape)', text), (
            f"{name}: unescaped |tojson inside double-quoted HTML attribute"
        )
        assert "hero-island-canvas" not in text, f"{name}: legacy v1.5 constellation canvas"
        assert "constellation" not in text, f"{name}: legacy v1.5 constellation artifact"


def test_v16_lucide_icons_brand_logo_and_index_showcase():
    icons_text = read(TEMPLATES / "_icons.html")
    icons_body = re.sub(r"\{#.*?#\}", "", icons_text, flags=re.S)
    assert 'stroke-width="1.75"' in icons_body
    assert 'stroke-width="1.8"' not in icons_body
    assert "<text" not in icons_body
    assert "extract-lucide.mjs" in icons_text

    brand_text = read(TEMPLATES / "_brand.html")
    assert "brand-mark-wrap" in brand_text
    assert "叠影琉璃书屿" in brand_text

    index_text = read(TEMPLATES / "index.html")
    assert "showcase-stage" in index_text
    assert "heroShowcase()" in index_text
    for tab_label in ("AI 溯源问答", "考前智能自测", "课程共建沉淀"):
        assert tab_label in index_text

    favicon = STATIC / "favicon.svg"
    ico = ROOT / "client" / "assets" / "icon.ico"
    png = ROOT / "client" / "assets" / "icon-256.png"
    for asset in (favicon, ico, png):
        assert asset.exists() and asset.stat().st_size > 0, f"invalid icon asset: {asset}"


def test_v16_dist_bundles_and_vendor_manifest_integrity():
    dist_css = STATIC / "dist" / "app.css"
    assert dist_css.exists() and dist_css.stat().st_size > 20_000
    css_text = read(dist_css)
    assert 'data-theme="light"' in css_text or "data-theme=light" in css_text
    assert 'data-theme="dark"' in css_text or "data-theme=dark" in css_text
    for token in (
        ".glass-card",
        "--glass-surface",
        ".showcase-stage",
        ".aurora-canvas",
    ):
        assert token in css_text, f"dist/app.css missing {token}"

    dist_fx = STATIC / "dist" / "fx.min.js"
    assert dist_fx.exists() and dist_fx.stat().st_size > 5_000
    fx_text = read(dist_fx)
    for symbol in ("initAurora", "initPointerFx", "initSmoothScroll", "stopScroll", "startScroll"):
        assert symbol in fx_text, f"dist/fx.min.js missing {symbol}"

    manifest_path = STATIC / "vendor" / "MANIFEST.json"
    assert manifest_path.exists()
    manifest = json.loads(read(manifest_path))
    names = {lib["name"] for lib in manifest["libraries"]}
    expected_libs = {
        "gsap",
        "katex",
        "canvas-confetti",
        "lenis",
        "@floating-ui/dom",
        "@fontsource/outfit",
        "@fontsource/plus-jakarta-sans",
        "@fontsource/jetbrains-mono",
    }
    assert expected_libs.issubset(names), f"missing libs: {expected_libs - names}"

    gsap_lib = next(lib for lib in manifest["libraries"] if lib["name"] == "gsap")
    gsap_paths = {f["path"] for f in gsap_lib["files"]}
    assert "app/web/static/vendor/gsap/Flip.min.js" in gsap_paths

    for lib in manifest["libraries"]:
        has_license = any("LICENSE" in f["path"] for f in lib["files"])
        assert has_license, f"library {lib['name']} missing LICENSE record"
        for entry in lib["files"]:
            file_path = ROOT / entry["path"]
            assert file_path.exists(), f"missing vendored file: {entry['path']}"
            raw = file_path.read_bytes()
            assert len(raw) == entry["size"], f"size mismatch: {entry['path']}"
            digest = hashlib.sha256(raw).hexdigest()
            assert digest == entry["sha256"], f"sha256 mismatch: {entry['path']}"


def test_v16_internal_scroll_regions_isolate_lenis_wheel():
    required_prevent = (
        "base.html",
        "_components.html",
        "course_detail.html",
        "resource_detail.html",
        "library.html",
        "library_chat.html",
        "me.html",
        "review.html",
        "admin_review.html",
        "admin.html",
    )
    for tpl in required_prevent:
        assert "data-lenis-prevent" in read(TEMPLATES / tpl), (
            f"{tpl} must declare data-lenis-prevent on modal/internal scroll container"
        )
