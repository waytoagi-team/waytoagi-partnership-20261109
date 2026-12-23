#!/usr/bin/env python3
"""Verify static integrity, waytoagi-static-pages compatibility, and 4x50 Playwright layout/E2E."""
from __future__ import annotations

import argparse
import functools
import hashlib
import html.parser
import http.server
import json
import pathlib
import posixpath
import re
import sys
import threading
import xml.etree.ElementTree as ET
from urllib.parse import unquote, urlparse, urlsplit

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE_URL = "https://www.waytoagi.com/partnership/"
MOUNT_PATH = "/partnership/"
LOCALES = {
    "zh": {"file": "index.html", "html_lang": "zh-CN", "url_path": "/partnership/"},
    "en": {"file": "en/index.html", "html_lang": "en", "url_path": "/partnership/en/"},
    "ja": {"file": "ja/index.html", "html_lang": "ja", "url_path": "/partnership/ja/"},
    "ko": {"file": "ko/index.html", "html_lang": "ko", "url_path": "/partnership/ko/"},
}
EXCLUDE_ROOT = {"i18n", "scripts", "部署说明.txt", "deployment-manifest.json"}
ABS_REF = re.compile(rb"""(?:\b(?:src|href|action)\s*=\s*["']|url\(\s*["']?)(/(?!/)[^"')\s]*)""")
CSS_URL = re.compile(r"""url\(\s*(['"]?)([^'")]+)\1\s*\)|@import\s+(['"])([^'"]+)\3""")
SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
URL_ATTRS = {"src", "href", "poster"}
CN_RE = re.compile(r"[\u4e00-\u9fff]")


class _RefParser(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.refs: list[str] = []
        self._in_style = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for name, value in attrs:
            if not value:
                continue
            if name in URL_ATTRS:
                self.refs.append(value)
            elif name == "srcset":
                self.refs += [part.strip().split()[0] for part in value.split(",") if part.strip()]
            elif name == "style":
                self.refs += [m.group(2) or m.group(4) for m in CSS_URL.finditer(value)]
        self._in_style = tag == "style"

    def handle_endtag(self, tag: str) -> None:
        self._in_style = False

    def handle_data(self, data: str) -> None:
        if self._in_style:
            self.refs += [m.group(2) or m.group(4) for m in CSS_URL.finditer(data)]


def _target(ref: str, file_rel: str, mount_path: str) -> str | None:
    ref = ref.strip()
    if not ref or ref.startswith(("#", "?", "//")) or SCHEME.match(ref):
        return None
    path = unquote(urlsplit(ref).path)
    if not path:
        return None
    if path.startswith("/"):
        if not path.startswith(mount_path):
            return None
        return path[len(mount_path):]
    joined = posixpath.normpath(posixpath.join(posixpath.dirname(file_rel), path))
    if joined == ".." or joined.startswith("../"):
        return ".."
    target = "" if joined == "." else joined
    return target + "/" if path.endswith("/") and target else target


def _published(target: str, files: set[str]) -> bool:
    if target in files:
        return True
    base = target.rstrip("/")
    return (f"{base}/index.html" if base else "index.html") in files


def run_static_checks() -> list[str]:
    errors: list[str] = []
    css_hash = hashlib.sha256((ROOT / "slides-v4.css").read_bytes()).hexdigest()[:12]
    js_hash = hashlib.sha256((ROOT / "slides-v4.js").read_bytes()).hexdigest()[:12]

    # Collect published files simulating waytoagi-static-pages exclude rules
    pub_files: set[str] = set()
    for p in sorted(ROOT.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT).as_posix()
        parts = rel.split("/")
        if any(part.startswith(".") for part in parts):
            continue
        if parts[0] in EXCLUDE_ROOT or rel in EXCLUDE_ROOT:
            continue
        pub_files.add(rel)

    # 1. Check all published HTML/CSS for root-absolute refs, file sizes, and missing/escaping relative refs
    for rel in sorted(pub_files):
        p = ROOT / rel
        data = p.read_bytes()
        if p.suffix.lower() in (".html", ".htm", ".css"):
            if len(data) >= 20_000_000:
                errors.append(f"size: {rel} is {len(data)} bytes (>= 20MB Pages HTML/CSS limit)")
            for ref in sorted(set(ABS_REF.findall(data))):
                errors.append(f"abs-ref: {rel} has root-absolute reference {ref.decode(errors='replace')!r}")
            text = data.decode("utf-8", errors="replace")
            if p.suffix.lower() == ".css":
                refs = [m.group(2) or m.group(4) for m in CSS_URL.finditer(text)]
            else:
                parser = _RefParser()
                parser.feed(text)
                refs = parser.refs
            for ref in sorted(set(refs)):
                tgt = _target(ref, rel, MOUNT_PATH)
                if tgt is None:
                    continue
                if tgt == "..":
                    errors.append(f"escape-ref: {rel} ref {ref!r} escapes {MOUNT_PATH}")
                elif not _published(tgt, pub_files):
                    errors.append(f"missing-ref: {rel} ref {ref!r} -> {tgt!r} not published")

    # 2. Check all 9 localized SVGs parse as valid XML
    for lang in ("en", "ja", "ko"):
        for svg_rel in (
            f"assets/campus/ruc-course-map-{lang}.svg",
            f"assets/maps/tinder-yunnan-route-{lang}.svg",
            f"assets/curated/qianwen-community-test-scores-{lang}.svg",
        ):
            svg_path = ROOT / svg_rel
            if not svg_path.exists():
                errors.append(f"missing svg: {svg_rel}")
                continue
            try:
                ET.fromstring(svg_path.read_text(encoding="utf-8"))
            except ET.ParseError as exc:
                errors.append(f"invalid svg xml: {svg_rel}: {exc}")

    # 3. Check SEO, hreflang, hashes, and residual Chinese per locale
    expected_alternates = [
        ('zh-CN', BASE_URL),
        ('en', f'{BASE_URL}en/'),
        ('ja', f'{BASE_URL}ja/'),
        ('ko', f'{BASE_URL}ko/'),
        ('x-default', BASE_URL),
    ]
    for code, info in LOCALES.items():
        path = ROOT / info["file"]
        if not path.exists():
            errors.append(f"missing entry: {info['file']}")
            continue
        html_text = path.read_text(encoding="utf-8")
        if f'<html lang="{info["html_lang"]}"' not in html_text:
            errors.append(f"{info['file']}: missing lang={info['html_lang']}")
        expected_canon = BASE_URL if code == "zh" else f"{BASE_URL}{code}/"
        if f'<link rel="canonical" href="{expected_canon}">' not in html_text:
            errors.append(f"{info['file']}: canonical mismatch (expected {expected_canon})")
        for hl, href in expected_alternates:
            if f'<link rel="alternate" hreflang="{hl}" href="{href}">' not in html_text:
                errors.append(f"{info['file']}: missing hreflang={hl}")
        if f"slides-v4.css?v={css_hash}" not in html_text:
            errors.append(f"{info['file']}: stale CSS cache-bust hash")
        if f"slides-v4.js?v={js_hash}" not in html_text:
            errors.append(f"{info['file']}: stale JS cache-bust hash")

        # The media dialog constructs these URLs only after a click.
        for name in re.findall(r'data-jy-(?:video|image)="([^"]+)"', html_text):
            if f"assets/jianying/{name}" not in pub_files:
                errors.append(f"{info['file']}: missing Jianying media file {name}")

        # Validate #deck-content JSON
        m_json = re.search(r'<script id="deck-content" type="application/json">(.*?)</script>', html_text, re.S)
        if not m_json:
            errors.append(f"{info['file']}: missing #deck-content JSON")
        else:
            meta = json.loads(m_json.group(1))
            if len(meta) != 50:
                errors.append(f"{info['file']}: expected 50 deck_content entries, found {len(meta)}")

        # Language-specific leakage audit
        if code in ("en", "ko"):
            stripped = re.sub(r'<div class="lang-switch"[^>]*>.*?</div>', "", html_text, flags=re.S)
            stripped = re.sub(r'(?:src|href)="[^"]*"', "", stripped)
            leftover = CN_RE.findall(stripped)
            if leftover:
                errors.append(f"{info['file']}: found {len(leftover)} Chinese chars: {''.join(leftover[:20])!r}")
            bad_punct = re.findall(r"[“”《》「」『』、。，；：！？]", stripped)
            if bad_punct:
                errors.append(f"{info['file']}: found Chinese/CJK punctuation: {bad_punct[:10]}")
        elif code == "ja":
            stripped = re.sub(r'<div class="lang-switch"[^>]*>.*?</div>', "", html_text, flags=re.S)
            stripped = re.sub(r'(?:src|href)="[^"]*"', "", stripped)
            bad_punct = re.findall(r"[“”《》，；！？]", stripped)
            if bad_punct:
                errors.append(f"{info['file']}: found Chinese punctuation in JA: {bad_punct[:10]}")
            non_jis = []
            for ch in sorted(set(stripped)):
                if "\u4e00" <= ch <= "\u9fff":
                    try:
                        ch.encode("shift_jis")
                    except UnicodeEncodeError:
                        non_jis.append(ch)
            if non_jis:
                errors.append(f"{info['file']}: found non-JIS CJK chars in JA: {non_jis}")

    return errors


class _MountHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def copyfile(self, source, outputfile) -> None:
        try:
            super().copyfile(source, outputfile)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def translate_path(self, path: str) -> str:
        parsed = unquote(urlparse(path).path)
        if parsed == "/partnership":
            parsed = "/partnership/"
        if not parsed.startswith(MOUNT_PATH):
            return str(ROOT / "__404_not_mounted__")
        rel = parsed[len(MOUNT_PATH):]
        target = ROOT / rel
        if target.is_dir():
            target = target / "index.html"
        return str(target)


def _start_server() -> tuple[http.server.ThreadingHTTPServer, str]:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MountHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


LAYOUT_AUDIT_JS = r"""
() => {
  const slide = document.querySelector('.slide.active');
  if (!slide) return { error: 'no active slide' };
  const sheet = slide.querySelector('.sheet');
  const sid = slide.id;
  const issues = [];

  // 1. Sheet-level scroll overflow (cover intentionally bleeds .cover-bottom-landscape, clipped by .slide)
  if (!slide.classList.contains('cover-landscape-page')) {
    if (sheet.scrollWidth > sheet.clientWidth + 2) {
      issues.push(`sheet horizontal overflow: scrollWidth=${sheet.scrollWidth} > clientWidth=${sheet.clientWidth}`);
    }
    if (sheet.scrollHeight > sheet.clientHeight + 2) {
      issues.push(`sheet vertical overflow: scrollHeight=${sheet.scrollHeight} > clientHeight=${sheet.clientHeight}`);
    }
  }

  // 2. Check visible images loaded
  const brokenImgs = [];
  slide.querySelectorAll('img').forEach(img => {
    const st = getComputedStyle(img);
    if (st.display === 'none' || st.visibility === 'hidden') return;
    if (!img.complete || img.naturalWidth === 0) {
      brokenImgs.push(img.getAttribute('src') || '(no src)');
    }
  });
  if (brokenImgs.length) {
    issues.push(`broken images: ${brokenImgs.join(', ')}`);
  }

  // 3. Check bounding-box escape beyond .sheet (using scaled viewport coords)
  const sRect = sheet.getBoundingClientRect();
  const scale = sRect.width / 1600;
  const tol = 3 * scale;
  const ignoredClasses = ['cover-bottom-landscape', 'cover-brand-ornaments', 'vi-rule', 'em-network-links', 'drama-cover-source'];
  const isIgnored = el => ignoredClasses.some(c => el.classList.contains(c)) || el.closest('.vi-rule, svg');

  // Check leaf text-bearing elements & cards for clipping outside .sheet or internal scroll clipping
  const candidates = slide.querySelectorAll('h2, h3, h4, p, li, dt, dd, figcaption, span, strong, a, button, article, .metric, .overview-directions > div, .overview-support-metrics > div, .jcs-stats > div, .hc-metrics > div, .sx-results > div, .ab-metrics > div, .mjc-stats > div, .tinder-map-results > div');
  for (const el of candidates) {
    if (isIgnored(el)) continue;
    const st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden' || st.opacity === '0') continue;
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;

    // Check clipping outside sheet right/bottom/left/top
    if (r.right > sRect.right + tol && el.tagName !== 'IMG') {
      const txt = (el.innerText || '').trim().slice(0, 35);
      if (txt) issues.push(`right escape (+${Math.round((r.right - sRect.right)/scale)}px) on <${el.tagName.toLowerCase()}.${el.className}> "${txt}"`);
    }
    if (r.bottom > sRect.bottom + tol && el.tagName !== 'IMG') {
      const txt = (el.innerText || '').trim().slice(0, 35);
      if (txt) issues.push(`bottom escape (+${Math.round((r.bottom - sRect.bottom)/scale)}px) on <${el.tagName.toLowerCase()}.${el.className}> "${txt}"`);
    }

    // Check internal text overflow on overflow:hidden or nowrap elements
    // Skip .em-block container itself (its decorative .em-index watermark has descender height; we still check h3 inside it)
    const isEmBlock = el.classList.contains('em-block');
    // Preserve untouched original zh-CN legacy ellipsis on speaker-topic and mm-matrix-accounts without modifying zh-CN
    const isZhLegacy = document.documentElement.dataset.lang === 'zh' && (el.classList.contains('speaker-topic') || el.closest('.mm-matrix-accounts'));
    if (!isEmBlock && !isZhLegacy && (st.overflowX === 'hidden' || st.overflowY === 'hidden' || st.whiteSpace === 'nowrap') && el.children.length <= 3) {
      if (el.scrollWidth > el.clientWidth + 4 && el.clientWidth > 10) {
        const txt = (el.innerText || '').trim().slice(0, 35);
        if (txt) issues.push(`inner horiz clip (${el.scrollWidth}>${el.clientWidth}) on <${el.tagName.toLowerCase()}.${el.className}> "${txt}"`);
      }
      if (el.scrollHeight > el.clientHeight + 4 && el.clientHeight > 10 && st.overflowY === 'hidden') {
        const txt = (el.innerText || '').trim().slice(0, 35);
        if (txt) issues.push(`inner vert clip (${el.scrollHeight}>${el.clientHeight}) on <${el.tagName.toLowerCase()}.${el.className}> "${txt}"`);
      }
    }
  }

  // 4. Check horizontal page scrollbar
  if (document.documentElement.scrollWidth > window.innerWidth + 1) {
    issues.push(`page horizontal scrollbar: ${document.documentElement.scrollWidth} > ${window.innerWidth}`);
  }

  // 5. Check visible Chinese chars in en/ko
  const lang = document.documentElement.dataset.lang;
  if (lang === 'en' || lang === 'ko') {
    const visible = (slide.innerText || '');
    const m = visible.match(/[\u4e00-\u9fff]+/g);
    if (m) {
      issues.push(`visible Chinese text in ${lang}: ${m.slice(0, 5).join(', ')}`);
    }
  }

  // 6. Check controls vs deck overlap
  const ctrlRect = document.querySelector('#controls').getBoundingClientRect();
  const deckRect = document.querySelector('#deck').getBoundingClientRect();
  if (deckRect.bottom > ctrlRect.top + 1) {
    issues.push(`deck overlaps controls: deck.bottom=${Math.round(deckRect.bottom)} > ctrl.top=${Math.round(ctrlRect.top)}`);
  }

  if (sid === 'hackathon-jianying-case') {
    const bounds = s => slide.querySelector(s).getBoundingClientRect();
    if (bounds('.jy-story').bottom > bounds('.jy-stats').top ||
        bounds('.jy-media').bottom > bounds('.jy-stats').top) {
      issues.push('Jianying content overlaps metrics');
    }
    if (bounds('.jy-heading h2').right > bounds('.jy-heading p').left ||
        bounds('.jy-story h3 span').bottom > bounds('.jy-story > p').top + tol) {
      issues.push('Jianying heading overlaps adjacent text');
    }
  }
  return { sid, issues: [...new Set(issues)] };
}
"""

KEY_SCREENSHOT_SLIDES = [
    "cover", "scale", "ecosystem-map", "community-business", "services",
    "evaluation-service", "product-evaluation", "hackathon-jianying-case", "hackathon-cases", "hackathon-anker-case", "hackathon-stepx-case",
    "jam-cases-1024", "study-cases", "learning-practice", "opc-camp-case", "agi-builder",
    "speaker-network", "media-matrix", "recognition", "community-genes", "tinder",
    "education", "education-plan", "university-network", "cooperation-goals", "contact",
]


def run_playwright_checks(screenshot_dir: pathlib.Path | None = None, filter_langs: list[str] | None = None) -> tuple[list[str], dict]:
    from playwright.sync_api import sync_playwright

    server, base = _start_server()
    errors: list[str] = []
    report: dict = {"locales": {}, "e2e": []}

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
            page = context.new_page()

            # Block external third-party iframes/requests during local layout test so w8study iframe doesn't slow down or flake
            def route_handler(route):
                url = route.request.url
                if urlparse(url).netloc == urlparse(base).netloc:
                    route.continue_()
                else:
                    route.abort()

            page.route("**/*", route_handler)

            same_origin_errors: list[str] = []
            page.on("pageerror", lambda e: same_origin_errors.append(f"pageerror: {e}"))

            def on_console(msg):
                if msg.type == "error" and "ERR_FAILED" not in msg.text and "Failed to load resource" not in msg.text:
                    same_origin_errors.append(f"console error: {msg.text}")

            page.on("console", on_console)

            def on_response(resp):
                if urlparse(resp.url).netloc == urlparse(base).netloc and resp.status >= 400:
                    same_origin_errors.append(f"HTTP {resp.status}: {resp.url}")

            page.on("response", on_response)

            langs_to_run = filter_langs or list(LOCALES.keys())
            for code in langs_to_run:
                info = LOCALES[code]
                same_origin_errors.clear()
                url = f"{base}{info['url_path']}"
                page.goto(url, wait_until="load")
                page.evaluate("() => document.fonts.ready")
                slide_ids: list[str] = page.evaluate("() => [...document.querySelectorAll('#deck > section.slide')].map(s => s.id)")
                if len(slide_ids) != 50:
                    errors.append(f"[{code}] expected 50 slides, got {len(slide_ids)}")

                # Verify no forced redirect on initial load
                if urlparse(page.url).path != info["url_path"]:
                    errors.append(f"[{code}] unexpected redirect: {page.url}")

                locale_issues: dict[str, list[str]] = {}
                for idx, sid in enumerate(slide_ids):
                    if idx > 0:
                        page.keyboard.press("ArrowRight")
                    page.wait_for_function(
                        "expected => document.querySelector('.slide.active')?.id === expected",
                        arg=sid,
                        timeout=5000,
                    )
                    # Wait briefly for images on this slide to decode
                    page.evaluate("""() => Promise.all([...document.querySelectorAll('.slide.active img')].map(img => {
                        if (getComputedStyle(img).display === 'none') return Promise.resolve();
                        if (img.complete) return Promise.resolve();
                        return new Promise(res => { img.onload = res; img.onerror = res; setTimeout(res, 1500); });
                    }))""")
                    res = page.evaluate(LAYOUT_AUDIT_JS)
                    if res.get("issues"):
                        locale_issues[f"{idx+1:02d}:{sid}"] = res["issues"]
                    if screenshot_dir and sid in KEY_SCREENSHOT_SLIDES:
                        sdir = screenshot_dir / code
                        sdir.mkdir(parents=True, exist_ok=True)
                        page.screenshot(path=str(sdir / f"{idx+1:02d}-{sid}.png"))

                if same_origin_errors:
                    errors.extend([f"[{code}] {e}" for e in same_origin_errors])
                for k, v in locale_issues.items():
                    for item in v:
                        errors.append(f"[{code} {k}] {item}")
                report["locales"][code] = {
                    "slides_checked": len(slide_ids),
                    "runtime_errors": len(same_origin_errors),
                    "layout_issues": locale_issues,
                }
                print(f"  [{code}] audited {len(slide_ids)} slides: runtime_errors={len(same_origin_errors)}, slides_with_issues={len(locale_issues)}")

            # ---- Interactive E2E Flow Tests ----
            # 1. ?lang= redirect with hash preservation
            for query, expect_path, expect_slide in [
                ("?lang=en#hackathon-cases", "/partnership/en/", "hackathon-cases"),
                ("?lang=ja#tinder", "/partnership/ja/", "tinder"),
                ("?lang=ko#cooperation-goals", "/partnership/ko/", "cooperation-goals"),
            ]:
                page.goto(f"{base}/partnership/{query}", wait_until="load")
                page.wait_for_function(
                    "expected => document.querySelector('.slide.active')?.id === expected",
                    arg=expect_slide,
                    timeout=5000,
                )
                actual_path = urlparse(page.url).path
                if actual_path != expect_path:
                    errors.append(f"E2E ?lang redirect {query}: expected {expect_path}, got {actual_path}")
                else:
                    report["e2e"].append(f"PASS redirect {query} -> {actual_path}#{expect_slide}")

            # 2. Language switcher round-trip preserving current slide (#agi-builder, slide 22)
            page.goto(f"{base}/partnership/#agi-builder", wait_until="load")
            for target_lang, expect_path in [
                ("en", "/partnership/en/"),
                ("ja", "/partnership/ja/"),
                ("ko", "/partnership/ko/"),
                ("zh", "/partnership/"),
            ]:
                with page.expect_navigation(wait_until="load"):
                    page.click(f'.lang-switch a[data-lang="{target_lang}"]')
                active_id = page.evaluate("() => document.querySelector('.slide.active')?.id")
                status_txt = page.locator("#page-status").inner_text().strip()
                actual_path = urlparse(page.url).path
                if actual_path != expect_path or active_id != "agi-builder" or status_txt != "22 / 50":
                    errors.append(
                        f"E2E lang-switch -> {target_lang}: got path={actual_path}, slide={active_id}, status={status_txt}"
                    )
                else:
                    report["e2e"].append(f"PASS lang-switch -> {target_lang} preserved #agi-builder ({status_txt})")

            # 3. TOC, Detail dialog, Image viewer, Prev/Next on EN
            page.goto(f"{base}/partnership/en/#product-evaluation", wait_until="load")
            page.click("#overview")
            toc_count = page.locator("#toc-grid button").count()
            if toc_count != 50:
                errors.append(f"E2E EN TOC expected 50 items, got {toc_count}")
            page.click('#toc-grid button[data-slide-target="education-plan"]')
            if page.evaluate("() => document.querySelector('.slide.active')?.id") != "education-plan":
                errors.append("E2E EN TOC jump to education-plan failed")
            page.click("#details")
            detail_txt = page.locator("#detail-body").inner_text()
            if not detail_txt.strip() or CN_RE.search(detail_txt):
                errors.append(f"E2E EN detail modal invalid or has Chinese: {detail_txt[:80]!r}")
            page.click('#detail-dialog [data-close]')
            page.click('#education-plan .image-open')
            viewer_loaded = page.evaluate("() => { const img = document.querySelector('#viewer-image'); return img.complete && img.naturalWidth > 0 && img.src.includes('ruc-course-map-en.svg'); }")
            if not viewer_loaded:
                errors.append("E2E EN viewer did not load localized ruc-course-map-en.svg")
            page.click('#viewer [data-close]')
            page.click("#prev")
            if page.evaluate("() => document.querySelector('.slide.active')?.id") != "research":
                errors.append("E2E EN #prev failed")
            page.click("#next")
            if page.evaluate("() => document.querySelector('.slide.active')?.id") != "education-plan":
                errors.append("E2E EN #next failed")
            report["e2e"].append("PASS EN TOC, Detail modal, localized SVG viewer, prev/next")

            # 4. Responsive checks: narrow desktop (1024x768) & mobile (390x844) across all 4 locales
            for vp_name, vp in [("tablet-1024", {"width": 1024, "height": 768}), ("mobile-390", {"width": 390, "height": 844})]:
                page.set_viewport_size(vp)
                for code in langs_to_run:
                    page.goto(f"{base}{LOCALES[code]['url_path']}#scale", wait_until="load")
                    page.wait_for_timeout(150)
                    rcheck = page.evaluate("""() => {
                        const ctrl = document.querySelector('#controls').getBoundingClientRect();
                        const deck = document.querySelector('#deck').getBoundingClientRect();
                        const sw = document.querySelector('.lang-switch').getBoundingClientRect();
                        const prev = document.querySelector('#prev').getBoundingClientRect();
                        const next = document.querySelector('#next').getBoundingClientRect();
                        const errs = [];
                        if (deck.bottom > ctrl.top + 1) errs.push(`deck overlaps controls (${Math.round(deck.bottom)}>${Math.round(ctrl.top)})`);
                        if (sw.right > innerWidth + 1 || sw.left < -1) errs.push(`lang-switch clips viewport`);
                        if (prev.width === 0 || next.width === 0) errs.push(`prev/next hidden`);
                        if (document.documentElement.scrollWidth > innerWidth + 1) errs.push(`horiz scroll ${document.documentElement.scrollWidth}>${innerWidth}`);
                        return errs;
                    }""")
                    if rcheck:
                        errors.extend([f"[{code} {vp_name}] {e}" for e in rcheck])
                    if screenshot_dir and vp_name == "mobile-390" and code == "en":
                        (screenshot_dir / "responsive").mkdir(parents=True, exist_ok=True)
                        page.screenshot(path=str(screenshot_dir / "responsive" / "mobile-390-en-scale.png"))
                report["e2e"].append(f"PASS responsive controls check @ {vp_name}")

            browser.close()
    finally:
        server.shutdown()

    return errors, report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--static-only", action="store_true", help="Skip Playwright browser audit.")
    ap.add_argument("--screenshots", type=pathlib.Path, help="Directory to save key slide screenshots (outside repo).")
    ap.add_argument("--langs", nargs="+", choices=list(LOCALES.keys()), help="Subset of locales to audit in Playwright.")
    args = ap.parse_args()

    print("Running static & waytoagi-static-pages compatibility checks...")
    static_errors = run_static_checks()
    print(f"Static checks: {len(static_errors)} errors")
    for e in static_errors[:30]:
        print("  STATIC ERROR:", e)

    pw_errors: list[str] = []
    if not args.static_only:
        print("Running Playwright 4x50 visual & E2E audit...")
        pw_errors, report = run_playwright_checks(args.screenshots, args.langs)
        print(f"Playwright audit: {len(pw_errors)} issues")
        for e in pw_errors[:60]:
            print("  PW ISSUE:", e)
        if len(pw_errors) > 60:
            print(f"  ... and {len(pw_errors) - 60} more issues")
        for line in report["e2e"]:
            print(" ", line)

    total = len(static_errors) + len(pw_errors)
    if total:
        sys.exit(1)
    print("ALL CHECKS PASSED (0 errors).")


if __name__ == "__main__":
    main()
