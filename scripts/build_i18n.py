#!/usr/bin/env python3
"""Build localized en/, ja/, ko/ static pages and localized SVGs from index.html + i18n/*.json."""
from __future__ import annotations

import argparse
import hashlib
import html as html_lib
import json
import pathlib
import re
import sys
from html.parser import HTMLParser

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE_URL = "https://www.waytoagi.com/partnership/"
LANGS = ("en", "ja", "ko")

VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}
SVG_SELF_TAGS = {
    "path", "rect", "image", "circle", "line", "polygon", "polyline", "ellipse",
}
SVG_ATTR_CASE = {
    "viewbox": "viewBox",
    "preserveaspectratio": "preserveAspectRatio",
}
INLINE_TAGS = {"br", "mark", "small", "span", "strong", "b", "i", "em", "time"}
CONTAINER_TAGS = {
    "div", "article", "section", "figure", "dl", "ul", "ol", "header",
    "nav", "main", "dialog", "body", "html", "head",
}
CN_RE = re.compile(r"[\u4e00-\u9fff]")


class Node:
    def __init__(self, tag: str | None = None, attrs: list[tuple[str, str | None]] | None = None, text: str | None = None):
        self.tag = tag
        self.attrs: list[tuple[str, str | None]] = list(attrs) if attrs else []
        self.text = text
        self.children: list[Node] = []

    def get_attr(self, name: str) -> str | None:
        for k, v in self.attrs:
            if k == name:
                return v
        return None

    def set_attr(self, name: str, value: str | None) -> None:
        for i, (k, _) in enumerate(self.attrs):
            if k == name:
                self.attrs[i] = (k, value)
                return
        self.attrs.append((name, value))

    def remove_attr(self, name: str) -> None:
        self.attrs = [(k, v) for k, v in self.attrs if k != name]

    def has_class(self, cls: str) -> bool:
        val = self.get_attr("class") or ""
        return cls in val.split()

    def inner_html(self) -> str:
        return "".join(c.to_html() for c in self.children)

    def text_content(self) -> str:
        if self.tag is None:
            return self.text or ""
        return "".join(c.text_content() for c in self.children)

    def set_inner_html(self, fragment: str) -> None:
        parsed = parse_html(fragment)
        self.children = parsed.children

    def to_html(self) -> str:
        if self.tag is None:
            return self.text or ""
        parts = []
        for k, v in self.attrs:
            kk = SVG_ATTR_CASE.get(k, k)
            if v is None:
                parts.append(f" {kk}")
            else:
                parts.append(f' {kk}="{v}"')
        attr_str = "".join(parts)
        if self.tag in VOID_TAGS:
            return f"<{self.tag}{attr_str}>"
        if self.tag in SVG_SELF_TAGS and not self.children:
            return f"<{self.tag}{attr_str}/>"
        return f"<{self.tag}{attr_str}>{self.inner_html()}</{self.tag}>"


class TreeBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.root = Node("__root__")
        self.stack = [self.root]

    def handle_decl(self, decl: str) -> None:
        self.stack[-1].children.append(Node(text=f"<!{decl}>"))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = Node(tag, attrs)
        self.stack[-1].children.append(node)
        if tag not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.stack[-1].children.append(Node(tag, attrs))

    def handle_endtag(self, tag: str) -> None:
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break

    def handle_data(self, data: str) -> None:
        self.stack[-1].children.append(Node(text=data))

    def handle_entityref(self, name: str) -> None:
        self.stack[-1].children.append(Node(text=f"&{name};"))

    def handle_charref(self, name: str) -> None:
        self.stack[-1].children.append(Node(text=f"&#{name};"))


def parse_html(source: str) -> Node:
    tb = TreeBuilder()
    tb.feed(source)
    return tb.root


def walk(node: Node):
    yield node
    for child in node.children:
        yield from walk(child)


def is_inline_only(node: Node, allow_button: bool = False) -> bool:
    allowed = INLINE_TAGS | ({"button"} if allow_button else set())
    for c in node.children:
        if c.tag is not None:
            if c.tag not in allowed:
                return False
            if not is_inline_only(c, allow_button=allow_button):
                return False
    return True


def collect_slide_units(slide: Node) -> tuple[list[Node], list[tuple[Node, str]]]:
    """Return (html_unit_nodes, attr_targets) containing Chinese inside a slide."""
    html_nodes: list[Node] = []
    attr_targets: list[tuple[Node, str]] = []

    def visit_attrs(n: Node) -> None:
        if n.tag is None:
            return
        for attr in ("aria-label", "alt", "title"):
            val = n.get_attr(attr)
            if val and CN_RE.search(val):
                attr_targets.append((n, attr))

    def visit(n: Node) -> None:
        if n.tag is None:
            return
        visit_attrs(n)
        if n.tag in ("svg", "script", "style"):
            for d in n.children:
                for sub in walk(d):
                    visit_attrs(sub)
            return
        txt = n.text_content()
        if not CN_RE.search(txt):
            for c in n.children:
                visit(c)
            return
        allow_btn = n.tag == "p"
        if n.tag not in CONTAINER_TAGS and is_inline_only(n, allow_button=allow_btn):
            html_nodes.append(n)
            # Still inspect attrs on inline descendants (e.g. button inside p)
            for c in n.children:
                for sub in walk(c):
                    visit_attrs(sub)
            return
        for c in n.children:
            visit(c)

    visit(slide)
    return html_nodes, attr_targets


def find_slides(root: Node) -> list[Node]:
    return [n for n in walk(root) if n.tag == "section" and n.has_class("slide")]


def dump_source_catalog(output_path: pathlib.Path) -> None:
    src = (ROOT / "index.html").read_text(encoding="utf-8")
    root = parse_html(src)
    slides = find_slides(root)
    catalog: dict = {"slides": {}, "common_attrs": {}, "deck_content": {}}
    attr_freq: dict[str, int] = {}

    raw_slide_data = {}
    for slide in slides:
        sid = slide.get_attr("id")
        html_nodes, attr_targets = collect_slide_units(slide)
        html_map = {}
        for n in html_nodes:
            inner = n.inner_html()
            html_map[inner] = inner
        attrs_list = []
        for n, attr in attr_targets:
            if n is slide and attr == "aria-label":
                continue
            val = n.get_attr(attr) or ""
            attr_freq[val] = attr_freq.get(val, 0) + 1
            attrs_list.append(val)
        raw_slide_data[sid] = {
            "aria": slide.get_attr("aria-label") or "",
            "html": html_map,
            "attrs_list": attrs_list,
        }

    common = {k for k, v in attr_freq.items() if v >= 3}
    catalog["common_attrs"] = {k: k for k in sorted(common)}
    for sid, info in raw_slide_data.items():
        per_attrs = {}
        for val in info["attrs_list"]:
            if val not in common:
                per_attrs[val] = val
        catalog["slides"][sid] = {
            "aria": info["aria"],
            "html": info["html"],
            "attrs": per_attrs,
        }

    deck_node = next(n for n in walk(root) if n.tag == "script" and n.get_attr("id") == "deck-content")
    catalog["deck_content"] = json.loads(deck_node.text_content())

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote source catalog to {output_path} ({len(slides)} slides)")


def esc_xml(text: str) -> str:
    return html_lib.escape(text, quote=True)


def esc_attr(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace('"', "&quot;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def build_ruc_svg(lang: str, cfg: dict) -> str:
    font = cfg["font"]
    cards = cfg["cards"]
    fills = ["#C9FF53", "#FFD6FF", "#D486FF", "#C9FF53", "#0033FF"]
    ink_colors = ["black", "black", "black", "black", "white"]
    xs = [70, 263, 456, 649, 842]
    card_elems = []
    for i, card in enumerate(cards):
        x = xs[i]
        num = f"{i + 1:02d}"
        ink = ink_colors[i]
        lines = card["lines"]
        fs = card.get("font_size", 22)
        if len(lines) == 1:
            label_svg = (
                f'<text x="{x + 16}" y="362" font-family="{esc_xml(font)}" '
                f'font-size="{fs}" font-weight="600" fill="{ink}">{esc_xml(lines[0])}</text>'
            )
        else:
            label_svg = (
                f'<text x="{x + 16}" y="344" font-family="{esc_xml(font)}" '
                f'font-size="{fs}" font-weight="600" fill="{ink}">{esc_xml(lines[0])}</text>'
                f'<text x="{x + 16}" y="372" font-family="{esc_xml(font)}" '
                f'font-size="{fs}" font-weight="600" fill="{ink}">{esc_xml(lines[1])}</text>'
            )
        card_elems.append(
            f'<rect x="{x}" y="250" width="180" height="150" fill="{fills[i]}"/>'
            f'<text x="{x + 16}" y="301" font-family="{esc_xml(font)}" font-size="39" fill="{ink}">{num}</text>'
            f"{label_svg}"
        )
    title_fs = cfg.get("title_size", 39)
    sub_fs = cfg.get("subtitle_size", 22)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1100" height="520" viewBox="0 0 1100 520" lang="{lang}">'
        '<rect width="1100" height="520" fill="#EFEFEF"/>'
        '<rect x="30" y="30" width="1040" height="460" fill="white"/>'
        f'<text x="70" y="92" font-family="{esc_xml(font)}" font-size="22" fill="#626262">{esc_xml(cfg["kicker"])}</text>'
        f'<text x="70" y="153" font-family="{esc_xml(font)}" font-size="{title_fs}" font-weight="bold" fill="#000">{esc_xml(cfg["title"])}</text>'
        f'<text x="70" y="196" font-family="{esc_xml(font)}" font-size="{sub_fs}" fill="#000">{esc_xml(cfg["subtitle"])}</text>'
        + "".join(card_elems)
        + f'<text x="70" y="450" font-family="{esc_xml(font)}" font-size="19" fill="#626262">{esc_xml(cfg["footer"])}</text>'
        "</svg>"
    )


def build_yunnan_svg(lang: str, cfg: dict) -> str:
    src = (ROOT / "assets/maps/tinder-yunnan-route.svg").read_text(encoding="utf-8")
    out = src
    # Add lang attribute on root <svg>
    out = out.replace("<svg ", f'<svg lang="{lang}" ', 1)
    # Replace title & desc
    out = re.sub(
        r"<title id=\"title\">.*?</title>",
        f'<title id="title">{esc_xml(cfg["title"])}</title>',
        out,
        count=1,
        flags=re.S,
    )
    out = re.sub(
        r"<desc id=\"desc\">.*?</desc>",
        f'<desc id="desc">{esc_xml(cfg["desc"])}</desc>',
        out,
        count=1,
        flags=re.S,
    )
    # Replace specific map labels with safe anchors/sizes
    replacements = [
        (
            '<text x="28" y="35" font-size="17" fill="#626262">云南中西部 · 支教足迹</text>',
            f'<text x="28" y="35" font-size="17" fill="#626262">{esc_xml(cfg["header"])}</text>',
        ),
        (
            '<text x="765" y="252" text-anchor="start" font-size="22" font-weight="600" fill="#111" stroke="white" stroke-width="5" paint-order="stroke">昆明 · 宜良</text>',
            f'<text x="862" y="252" text-anchor="end" font-size="{cfg["label_size"]}" font-weight="600" fill="#111" stroke="white" stroke-width="5" paint-order="stroke">{esc_xml(cfg["stops"][0])}</text>',
        ),
        (
            '<text x="650" y="342" text-anchor="end" font-size="22" font-weight="600" fill="#111" stroke="white" stroke-width="5" paint-order="stroke">昆明 · 安宁</text>',
            f'<text x="655" y="342" text-anchor="end" font-size="{cfg["label_size"]}" font-weight="600" fill="#111" stroke="white" stroke-width="5" paint-order="stroke">{esc_xml(cfg["stops"][1])}</text>',
        ),
        (
            '<text x="487" y="140" text-anchor="middle" font-size="22" font-weight="600" fill="#111" stroke="white" stroke-width="5" paint-order="stroke">楚雄 · 姚安</text>',
            f'<text x="487" y="140" text-anchor="middle" font-size="{cfg["label_size"]}" font-weight="600" fill="#111" stroke="white" stroke-width="5" paint-order="stroke">{esc_xml(cfg["stops"][2])}</text>',
        ),
        (
            '<text x="140" y="78" text-anchor="middle" font-size="22" font-weight="600" fill="#111" stroke="white" stroke-width="5" paint-order="stroke">怒江 · 泸水</text>',
            f'<text x="148" y="78" text-anchor="middle" font-size="{cfg["label_size"]}" font-weight="600" fill="#111" stroke="white" stroke-width="5" paint-order="stroke">{esc_xml(cfg["stops"][3])}</text>',
        ),
        (
            '<text x="369" y="267" text-anchor="middle" font-size="22" font-weight="600" fill="#111" stroke="white" stroke-width="5" paint-order="stroke">大理 · 弥渡</text>',
            f'<text x="369" y="267" text-anchor="middle" font-size="{cfg["label_size"]}" font-weight="600" fill="#111" stroke="white" stroke-width="5" paint-order="stroke">{esc_xml(cfg["stops"][4])}</text>',
        ),
        (
            '<text x="35" y="307" font-size="14" fill="#626262">云南省 · 区域位置</text>',
            f'<text x="35" y="307" font-size="11.5" fill="#626262">{esc_xml(cfg["minimap"])}</text>',
        ),
        (
            '<text x="226" y="426" font-size="14" fill="#626262">点位按所在区县示意；连线表示到访顺序，不代表实际行车道路。</text>',
            f'<text x="226" y="426" font-size="{cfg.get("footnote_size", 13)}" fill="#626262">{esc_xml(cfg["footnote"])}</text>',
        ),
    ]
    for old, new in replacements:
        if old not in out:
            raise RuntimeError(f"Expected Yunnan SVG snippet not found: {old}")
        out = out.replace(old, new, 1)
    if lang == "en" and CN_RE.search(out):
        raise RuntimeError("Chinese remained in English Yunnan SVG!")
    return out


def _star_svg(cx: float, cy: float) -> str:
    return (
        f'<polygon points="{cx},{cy-11} {cx+3.2},{cy-3.5} {cx+11.2},{cy-3.5} '
        f'{cx+4.8},{cy+1.4} {cx+7.2},{cy+9.2} {cx},{cy+4.5} {cx-7.2},{cy+9.2} '
        f'{cx-4.8},{cy+1.4} {cx-11.2},{cy-3.5} {cx-3.2},{cy-3.5}" '
        'fill="#F5B800" stroke="#D99B00" stroke-width="1"/>'
    )


def _medal_svg(cx: float, cy: float, rank: int) -> str:
    colors = {1: ("#F7C948", "#C88A00", "#8A5A00"), 2: ("#D9DDE3", "#8E96A4", "#4A5260"), 3: ("#DF9C63", "#A4612B", "#6B3A10")}
    fill, stroke, text_c = colors[rank]
    return (
        f'<path d="M{cx-6},{cy-16} L{cx-1},{cy-7} L{cx-5},{cy-7} L{cx-10},{cy-16} Z" fill="#D94B4B"/>'
        f'<path d="M{cx+6},{cy-16} L{cx+1},{cy-7} L{cx+5},{cy-7} L{cx+10},{cy-16} Z" fill="#3B7DDD"/>'
        f'<circle cx="{cx}" cy="{cy+2}" r="10.5" fill="{fill}" stroke="{stroke}" stroke-width="1.4"/>'
        f'<text x="{cx}" y="{cy+6.5}" text-anchor="middle" font-size="12.5" font-weight="700" fill="{text_c}">{rank}</text>'
    )


def build_qianwen_scores_svg(lang: str, cfg: dict) -> str:
    font = cfg["font"]
    cols = cfg["headers"]
    rows = cfg["rows"]
    # Table geometry inside 1236 x 484 rounded white card with subtle shadow
    col_x = [54, 248, 434, 626, 822, 1002, 1182]
    row_y = [54, 134, 208, 282, 356, 430]

    grid_lines = []
    for y in row_y:
        grid_lines.append(f'<line x1="{col_x[0]}" y1="{y}" x2="{col_x[-1]}" y2="{y}" stroke="#D8DCE2" stroke-width="1.5"/>')
    for x in col_x:
        grid_lines.append(f'<line x1="{x}" y1="{row_y[0]}" x2="{x}" y2="{row_y[-1]}" stroke="#D8DCE2" stroke-width="1.5"/>')

    header_texts = []
    hdr_fs = cfg.get("header_size", 24)
    for i, label in enumerate(cols):
        tx = col_x[i] + 22
        ty = 103
        header_texts.append(
            f'<text x="{tx}" y="{ty}" font-family="{esc_xml(font)}" font-size="{hdr_fs}" '
            f'font-weight="700" fill="#1D2129">{esc_xml(label)}</text>'
        )

    score_data = [
        ("5.0", True, "4.9", False, "5.0", True, "4.8", False, "4.9", 1, True),
        ("4.7", False, "4.8", False, "4.6", False, "4.7", False, "4.7", 2, False),
        ("4.7", False, "4.8", False, "4.6", False, "4.7", False, "4.7", 2, False),
        ("4.6", False, "4.7", False, "4.5", False, "4.6", False, "4.6", 3, False),
    ]
    body_elems = []
    name_fs = cfg.get("name_size", 25)
    for r_idx, (name, data) in enumerate(zip(rows, score_data)):
        ty = row_y[r_idx + 1] + 46
        bold = data[10]
        fw = "700" if bold else "400"
        body_elems.append(
            f'<text x="{col_x[0] + 22}" y="{ty}" font-family="{esc_xml(font)}" font-size="{name_fs}" '
            f'font-weight="{fw}" fill="#1D2129">{esc_xml(name)}</text>'
        )
        vals = [(data[0], data[1]), (data[2], data[3]), (data[4], data[5]), (data[6], data[7]), (data[8], False)]
        for c_idx, (val, has_star) in enumerate(vals):
            tx = col_x[c_idx + 1] + 22
            cell_fw = "700" if (bold and (has_star or c_idx == 4)) else "400"
            body_elems.append(
                f'<text x="{tx}" y="{ty}" font-family="{esc_xml(font)}" font-size="26" '
                f'font-weight="{cell_fw}" fill="#1D2129">{val}</text>'
            )
            if has_star:
                body_elems.append(_star_svg(tx + 62, ty - 7))
            if c_idx == 4:
                body_elems.append(_medal_svg(tx + 64, ty - 8, data[9]))

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1236" height="484" viewBox="0 0 1236 484" lang="{lang}" role="img" aria-label="{esc_xml(cfg["aria"])}">'
        "<defs>"
        '<filter id="cardShadow" x="-4%" y="-8%" width="108%" height="122%">'
        '<feDropShadow dx="0" dy="8" stdDeviation="14" flood-color="#000000" flood-opacity="0.09"/>'
        "</filter>"
        "</defs>"
        '<rect width="1236" height="484" fill="#FFFFFF"/>'
        '<rect x="28" y="24" width="1180" height="432" rx="28" fill="#FFFFFF" filter="url(#cardShadow)" stroke="#EEF0F4" stroke-width="1"/>'
        + "".join(grid_lines)
        + "".join(header_texts)
        + "".join(body_elems)
        + "</svg>"
    )


def rewrite_relative_urls(root: Node, asset_map: dict[str, str], link_map: dict[str, str], css_hash: str, js_hash: str) -> None:
    """Prefix relative asset/brand/css/js paths with ../ and apply localized asset & link overrides."""
    for n in walk(root):
        if n.tag is None:
            continue
        for attr in ("src", "href", "poster"):
            val = n.get_attr(attr)
            if not val:
                continue
            if val in link_map:
                n.set_attr(attr, link_map[val])
                continue
            if val in asset_map:
                n.set_attr(attr, "../" + asset_map[val])
                continue
            if val.startswith(("assets/", "brand/")):
                n.set_attr(attr, "../" + val)
            elif val.startswith("slides-v4.css"):
                n.set_attr(attr, f"../slides-v4.css?v={css_hash}")
            elif val.startswith("slides-v4.js"):
                n.set_attr(attr, f"../slides-v4.js?v={js_hash}")


def build_locale(lang: str, css_hash: str, js_hash: str) -> None:
    i18n_path = ROOT / "i18n" / f"{lang}.json"
    data = json.loads(i18n_path.read_text(encoding="utf-8"))

    # 1. Generate localized SVGs
    svgs = data["svgs"]
    (ROOT / f"assets/campus/ruc-course-map-{lang}.svg").write_text(
        build_ruc_svg(lang, svgs["ruc_course_map"]), encoding="utf-8"
    )
    (ROOT / f"assets/maps/tinder-yunnan-route-{lang}.svg").write_text(
        build_yunnan_svg(lang, svgs["tinder_yunnan_route"]), encoding="utf-8"
    )
    (ROOT / f"assets/curated/qianwen-community-test-scores-{lang}.svg").write_text(
        build_qianwen_scores_svg(lang, svgs["qianwen_scores"]), encoding="utf-8"
    )

    # 2. Parse root index.html as exact structural template
    src_html = (ROOT / "index.html").read_text(encoding="utf-8")
    root = parse_html(src_html)

    html_el = next(n for n in walk(root) if n.tag == "html")
    html_el.set_attr("lang", data["html_lang"])
    html_el.set_attr("data-lang", lang)
    html_el.set_attr("data-asset-base", "../")

    # 3. Update <head> metadata
    meta = data["meta"]
    page_url = f"{BASE_URL}{lang}/"
    for n in walk(root):
        if n.tag == "title":
            n.set_inner_html(esc_xml(meta["title"]))
        elif n.tag == "meta":
            name = n.get_attr("name")
            prop = n.get_attr("property")
            if name == "description":
                n.set_attr("content", esc_attr(meta["description"]))
            elif prop == "og:locale":
                n.set_attr("content", data["og_locale"])
            elif prop == "og:title" or name == "twitter:title":
                n.set_attr("content", esc_attr(meta["title"]))
            elif prop == "og:description" or name == "twitter:description":
                n.set_attr("content", esc_attr(meta["description"]))
            elif prop == "og:url":
                n.set_attr("content", page_url)
        elif n.tag == "link" and n.get_attr("rel") == "canonical":
            n.set_attr("href", page_url)

    # 4. Translate global chrome (skip, deck, controls, dialogs)
    chrome = data["chrome"]
    for n in walk(root):
        if n.tag == "a" and n.has_class("skip"):
            n.set_inner_html(esc_xml(chrome["skip"]))
        elif n.tag == "main" and n.get_attr("id") == "deck":
            n.set_attr("aria-label", esc_attr(chrome["deck_aria"]))
        elif n.tag == "nav" and n.get_attr("id") == "controls":
            n.set_attr("aria-label", esc_attr(chrome["controls_aria"]))
        elif n.tag == "button" and n.get_attr("id") == "prev":
            n.set_attr("aria-label", esc_attr(chrome["prev_aria"]))
        elif n.tag == "button" and n.get_attr("id") == "next":
            n.set_attr("aria-label", esc_attr(chrome["next_aria"]))
        elif n.tag == "button" and n.get_attr("id") == "overview":
            n.set_inner_html(esc_xml(chrome["overview"]))
        elif n.tag == "button" and n.get_attr("id") == "details":
            n.set_inner_html(esc_xml(chrome["details"]))
        elif n.tag == "button" and n.get_attr("id") == "fullscreen":
            n.set_inner_html(esc_xml(chrome["fullscreen"]))
        elif n.tag == "button" and n.get_attr("id") == "print-deck":
            n.set_inner_html(esc_xml(chrome["print"]))
        elif n.tag == "span" and n.has_class("key-hint"):
            n.set_inner_html(esc_xml(chrome["key_hint"]))
        elif n.tag == "div" and n.has_class("lang-switch"):
            n.set_attr("aria-label", esc_attr(chrome["lang_switch_aria"]))
            lang_hrefs = {
                "zh": "../",
                "en": "./" if lang == "en" else "../en/",
                "ja": "./" if lang == "ja" else "../ja/",
                "ko": "./" if lang == "ko" else "../ko/",
            }
            for child in n.children:
                if child.tag == "a":
                    dl = child.get_attr("data-lang")
                    if dl in lang_hrefs:
                        child.set_attr("href", lang_hrefs[dl])
                        if dl == lang:
                            child.set_attr("aria-current", "page")
                        else:
                            child.remove_attr("aria-current")
        elif n.tag == "h2" and n.get_attr("id") == "toc-title":
            n.set_inner_html(esc_xml(chrome["toc_title"]))
        elif n.tag == "dialog" and n.get_attr("id") in ("toc", "detail-dialog", "viewer"):
            did = n.get_attr("id")
            aria_key = {
                "toc": "toc_close_aria",
                "detail-dialog": "detail_close_aria",
                "viewer": "viewer_close_aria",
            }[did]
            for sub in walk(n):
                if sub.tag == "button" and sub.get_attr("data-close") is None and any(k == "data-close" for k, _ in sub.attrs):
                    sub.set_attr("aria-label", esc_attr(chrome[aria_key]))
                    sub.set_inner_html(esc_xml(chrome["close_btn"]))

    # 5. Translate all slides strictly
    common_attrs: dict[str, str] = data.get("common_attrs", {})
    slides_data: dict[str, dict] = data["slides"]
    missing: list[str] = []

    for slide in find_slides(root):
        sid = slide.get_attr("id")
        if sid not in slides_data:
            missing.append(f"slide missing from i18n/{lang}.json: {sid}")
            continue
        sdata = slides_data[sid]
        slide.set_attr("aria-label", esc_attr(sdata["aria"]))
        html_map: dict[str, str] = sdata.get("html", {})
        attr_map: dict[str, str] = sdata.get("attrs", {})

        html_nodes, attr_targets = collect_slide_units(slide)
        matched_nodes: set[int] = set()
        for node in html_nodes:
            key = node.inner_html()
            if key not in html_map:
                missing.append(f"{lang}/{sid} missing html key: {key!r}")
            else:
                node.set_inner_html(html_map[key])
                matched_nodes.add(id(node))
        # Also apply explicit non-Chinese formatting overrides (e.g. 3000 -> 3,000)
        extra_keys = {k for k in html_map if not CN_RE.search(k)}
        if extra_keys:
            for node in walk(slide):
                if node.tag and node.tag not in CONTAINER_TAGS and id(node) not in matched_nodes:
                    key = node.inner_html()
                    if key in extra_keys:
                        node.set_inner_html(html_map[key])
        for node, attr in attr_targets:
            if node is slide and attr == "aria-label":
                continue
            val = node.get_attr(attr) or ""
            if val in attr_map:
                node.set_attr(attr, esc_attr(attr_map[val]))
            elif val in common_attrs:
                node.set_attr(attr, esc_attr(common_attrs[val]))
            else:
                missing.append(f"{lang}/{sid} missing attr ({attr}): {val!r}")

    if missing:
        msg = "\n".join(missing[:30])
        raise SystemExit(f"Missing {len(missing)} translations for {lang}:\n{msg}")

    # 6. Replace #deck-content JSON
    deck_node = next(n for n in walk(root) if n.tag == "script" and n.get_attr("id") == "deck-content")
    zh_meta = json.loads(deck_node.text_content())
    loc_meta = data["deck_content"]
    missing_meta = set(zh_meta.keys()) - set(loc_meta.keys())
    if missing_meta:
        raise SystemExit(f"{lang}: missing deck_content keys: {sorted(missing_meta)}")
    # Preserve exact key order of zh_meta
    ordered_meta = {k: loc_meta[k] for k in zh_meta.keys()}
    json_blob = json.dumps(ordered_meta, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    deck_node.children = [Node(text=json_blob)]

    # 7. Rewrite relative URLs & localized asset overrides
    rewrite_relative_urls(root, data.get("assets", {}), data.get("links", {}), css_hash, js_hash)

    # 8. Write <lang>/index.html
    out_dir = ROOT / lang
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "index.html"
    out_file.write_text(root.inner_html(), encoding="utf-8")
    print(f"Built {out_file.relative_to(ROOT)} ({out_file.stat().st_size:,} bytes)")


def sync_root_hashes(css_hash: str, js_hash: str) -> None:
    index_path = ROOT / "index.html"
    src = index_path.read_text(encoding="utf-8")
    updated = re.sub(r'slides-v4\.css\?v=[0-9a-f]+', f'slides-v4.css?v={css_hash}', src)
    updated = re.sub(r'slides-v4\.js\?v=[0-9a-f]+', f'slides-v4.js?v={js_hash}', updated)
    if updated != src:
        index_path.write_text(updated, encoding="utf-8")
        print(f"Updated index.html hashes: css={css_hash}, js={js_hash}")


def update_deployment_manifest() -> None:
    manifest_path = ROOT / "deployment-manifest.json"
    old = json.loads(manifest_path.read_text(encoding="utf-8"))
    exclude_dirs = {".git", "i18n", "scripts"}
    exclude_files = {"deployment-manifest.json", "部署说明.txt", ".DS_Store"}
    files = []
    for p in sorted(ROOT.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT).as_posix()
        parts = rel.split("/")
        if any(part.startswith(".") for part in parts):
            continue
        if parts[0] in exclude_dirs or rel in exclude_files:
            continue
        digest = hashlib.sha256(p.read_bytes()).hexdigest()
        files.append({"path": rel, "sha256": digest})
    manifest = {
        "created_at": old.get("created_at", "20261109-133418"),
        "slides": len(find_slides(parse_html((ROOT / "index.html").read_text(encoding="utf-8")))),
        "entry": "index.html",
        "locales": ["zh-CN", "en", "ja", "ko"],
        "entries": {
            "zh-CN": "index.html",
            "en": "en/index.html",
            "ja": "ja/index.html",
            "ko": "ko/index.html",
        },
        "files": files,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Updated deployment-manifest.json ({len(files)} files)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dump-source", type=pathlib.Path, help="Extract Chinese source catalog to a JSON file and exit.")
    ap.add_argument("--langs", nargs="+", default=list(LANGS), choices=LANGS, help="Locales to build.")
    ap.add_argument("--update-manifest", action="store_true", help="Also refresh deployment-manifest.json.")
    args = ap.parse_args()

    if args.dump_source:
        dump_source_catalog(args.dump_source)
        return

    css_hash = hashlib.sha256((ROOT / "slides-v4.css").read_bytes()).hexdigest()[:12]
    js_hash = hashlib.sha256((ROOT / "slides-v4.js").read_bytes()).hexdigest()[:12]
    sync_root_hashes(css_hash, js_hash)

    for lang in args.langs:
        build_locale(lang, css_hash, js_hash)

    if args.update_manifest:
        update_deployment_manifest()


if __name__ == "__main__":
    main()
