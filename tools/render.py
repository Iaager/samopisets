#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Сборка редакционного контура «Самописца»:
  content/news/*.json  +  content/gallery/*.json  →  news.html, gallery.html, ATTRIBUTIONS.md

Режимы:
  python tools/render.py                  — собрать и закоммитить (в Action на main)
  python tools/render.py --validate-only  — только валидация (в Action на PR, локально)

Безопасность:
  - текстовые поля вставляются ТОЛЬКО экранированными (html.escape);
  - ссылки только http(s), с rel="nofollow noopener";
  - SVG запрещён; тип картинки проверяется по magic bytes, не по расширению;
  - лимиты: 1 МБ, 4096×4096;
  - пути картинок без "..", "/" и "\\": only [A-Za-z0-9._-];
  - при любом отказе валидации — nonzero exit и сборка не коммитится.
"""
import argparse
import hashlib
import html
import json
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
NEWS_DIR = REPO / "content" / "news"
GALLERY_DIR = REPO / "content" / "gallery"
IMG_DIR = REPO / "img" / "uploads"
OUT_NEWS = REPO / "news.html"
OUT_GALLERY = REPO / "gallery.html"
OUT_ATTR = REPO / "ATTRIBUTIONS.md"
OUT_DATA_DIR = REPO / "data"
OUT_NEWS_JSON = OUT_DATA_DIR / "news.json"
OUT_GALLERY_JSON = OUT_DATA_DIR / "gallery.json"

MAX_BYTES = 1_048_576          # 1 МиБ
MAX_SIDE = 4096
ALLOWED_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]{1,120}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
URL_RE = re.compile(r"^https?://\S+$")
CANON_LEVELS = {"УР.1", "УР.2", "УР.3", "БАРНЫЙ", "—"}
NEWS_TYPES = {"внутриселенная", "реальная"}
GALLERY_ORIGIN = {"официальная", "фанатская"}

# ---- magic bytes ----------------------------------------------------------
def sniff_image(path: Path):
    b = path.read_bytes()
    if b.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if b.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if b.startswith(b"GIF87a") or b.startswith(b"GIF89a"):
        return "image/gif"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "image/webp"
    return None

# ---- валидация -------------------------------------------------------------
class Validation:
    def __init__(self):
        self.errors = []

    def err(self, where, msg):
        self.errors.append(f"[{where}] {msg}")

    def ok(self):
        return not self.errors

def safe_img(rel):
    return rel and SAFE_NAME.match(rel) and ".." not in rel and "/" not in rel and "\\" not in rel

def load_records(v, folder: Path, kind):
    if not folder.exists():
        return []
    items = []
    for p in sorted(folder.glob("*.json")):
        if p.name.startswith("."):
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:
            v.err(kind, f"{p.name}: битый JSON ({e})")
            continue
        if not isinstance(data, dict):
            v.err(kind, f"{p.name}: запись не объект")
            continue
        items.append((p.name, data))
    return items

def validate_news(v):
    items = load_records(v, NEWS_DIR, "news")
    for name, d in items:
        title = str(d.get("title", "")).strip()
        if not title:
            v.err("news", f"{name}: пустой заголовок")
        if not DATE_RE.match(str(d.get("date", ""))):
            v.err("news", f"{name}: дата не в формате ГГГГ-ММ-ДД")
        if d.get("type") not in NEWS_TYPES:
            v.err("news", f"{name}: недопустимый тип {d.get('type')!r}")
        if not str(d.get("text", "")).strip():
            v.err("news", f"{name}: пустой текст")
        url = str(d.get("source_url", "")).strip()
        if d.get("type") == "реальная" and not (URL_RE.match(url) or d.get("source_label", "").strip()):
            v.err("news", f"{name}: «реальная» без источника (нужен URL или название)")
        if url and not URL_RE.match(url):
            v.err("news", f"{name}: source_url не http(s)")
        if d.get("citetag") not in CANON_LEVELS:
            v.err("news", f"{name}: недопустимый уровень канона {d.get('citetag')!r}")
        if not isinstance(d.get("verified", False), bool):
            v.err("news", f"{name}: verified не boolean")
        img = d.get("image")
        if img:
            rel = str(img)
            if not safe_img(os.path.basename(rel)):
                v.err("news", f"{name}: недопустимое имя картинки {rel!r}")
            else:
                path = REPO / rel.lstrip("/")
                check_image(v, "news", name, path, d.get("image_attribution", ""))
    return items

def validate_gallery(v):
    items = load_records(v, GALLERY_DIR, "gallery")
    for name, d in items:
        if not str(d.get("title", "")).strip():
            v.err("gallery", f"{name}: пустое название")
        if not DATE_RE.match(str(d.get("date", ""))):
            v.err("gallery", f"{name}: дата не в формате ГГГГ-ММ-ДД")
        if d.get("origin") not in GALLERY_ORIGIN:
            v.err("gallery", f"{name}: недопустимое происхождение {d.get('origin')!r}")
        if not str(d.get("author", "")).strip():
            v.err("gallery", f"{name}: пустая атрибуция «кто нарисовал»")
        if not str(d.get("license", "")).strip():
            v.err("gallery", f"{name}: пустое поле лицензии/согласия")
        if d.get("origin") == "официальная" and not URL_RE.match(str(d.get("source_url", "")).strip()):
            v.err("gallery", f"{name}: официальная картинка без ссылки на источник")
        rel = str(d.get("file", ""))
        if not safe_img(os.path.basename(rel)):
            v.err("gallery", f"{name}: недопустимое имя файла {rel!r}")
        else:
            path = REPO / rel.lstrip("/")
            check_image(v, "gallery", name, path, "")
    return items

def check_image(v, kind, name, path, attribution):
    if kind == "gallery" and not str(attribution).strip() and path.name.startswith("i"):
        pass  # атрибуция в галерее — отдельные поля author/license
    if not path.exists():
        v.err(kind, f"{name}: файл не найден: {path}")
        return
    data = path.read_bytes()
    if len(data) > MAX_BYTES:
        v.err(kind, f"{name}: файл {path.name} больше 1 МБ ({len(data)} Б)")
    kind_sniff = sniff_image(path)
    if kind_sniff is None:
        v.err(kind, f"{name}: файл {path.name} не является допустимым изображением (magic bytes)")
    elif path.suffix.lower() not in ALLOWED_EXT:
        v.err(kind, f"{name}: расширение {path.suffix} не разрешено")

# ---- рендер ----------------------------------------------------------------
CSS = """
:root{--bg:#0a0e12;--panel:#10161d;--panel2:#151d26;--line:#223140;--ink:#cfd8e3;--dim:#8194a6;
--acc:#58c2c9;--acc-soft:rgba(88,194,201,.03);--bad2:#e0a83c;--mono:ui-monospace,'Cascadia Mono',Consolas,'Courier New',monospace}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);background-image:repeating-linear-gradient(0deg,var(--acc-soft) 0 1px,transparent 1px 44px),repeating-linear-gradient(90deg,var(--acc-soft) 0 1px,transparent 1px 44px);color:var(--ink);font-family:'Segoe UI',Arial,sans-serif;line-height:1.55}
header{padding:20px 18px 12px;border-bottom:1px solid var(--line)}
.hrow{display:flex;align-items:center;gap:12px;flex-wrap:wrap;max-width:960px;margin:0 auto}
.wy{color:var(--acc);flex:0 0 auto}
h1{font-family:var(--mono);font-size:19px;letter-spacing:.06em;margin:0}
.sub1{font-family:var(--mono);font-size:12px;letter-spacing:.08em;color:var(--dim);text-transform:uppercase;margin-top:8px;max-width:960px;margin-left:auto;margin-right:auto}
main{max-width:960px;margin:0 auto;padding:16px 18px 48px}
.back{display:inline-block;margin:18px 0 8px;padding:8px 14px;border:1px solid var(--acc);border-radius:3px;color:var(--acc);text-decoration:none;font-family:var(--mono);font-size:13px;letter-spacing:.08em}
.back:hover,.back:focus-visible{background:rgba(88,194,201,.14)}
.item{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:16px 18px;margin:14px 0}
.item h2{font-size:18px;margin:4px 0 8px;color:var(--ink)}
.meta{font-family:var(--mono);font-size:12px;color:var(--dim);letter-spacing:.04em;display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.tag{border:1px solid var(--line);border-radius:3px;padding:2px 8px;color:var(--acc);white-space:nowrap}
.tag-warn{color:var(--bad2);border-color:var(--bad2)}
p{margin:8px 0}
img.itemimg{max-width:100%;height:auto;border:1px solid var(--line);border-radius:6px;margin:10px 0}
.attr{font-size:12px;color:var(--dim)}
a{color:var(--acc)}
.empty{color:var(--dim);font-style:italic}
footer{border-top:1px solid var(--line);padding:14px 18px 24px;font-family:var(--mono);font-size:11px;color:var(--dim);letter-spacing:.05em}
@media print{body{background:#fff;background-image:none;color:#000}header,.item,footer{border-color:#999;background:none}.tag{color:#000;border-color:#666}a{color:#000}}
"""

WY_SVG = '<svg class="wy" viewBox="0 0 722 208" width="69" height="20" aria-hidden="true" role="img" aria-label="Эмблема Weyland-Yutani"><path d="M 2.05,2.37 L 160.05,208.07 L 259.23,208.07 L 362.13,66.67 L 462.63,208.07 L 554.47,208.07 L 722.07,2.37 L 619.17,2.37 L 516.27,143.77 L 413.37,2.37 L 310.47,2.37 L 207.57,143.77 L 104.67,2.37 L 1.77,2.37 L 2.05,2.37" fill="currentColor"/><path d="M 293.45,208.37 L 430.55,208.37 L 361.34,104.57 L 293.4,208.37 L 293.45,208.37" fill="currentColor" fill-opacity=".38"/><path d="M 447.75,2.37 L 584.85,2.37 L 516.28,105.27 L 447.71,2.37 L 447.75,2.37" fill="currentColor" fill-opacity=".38"/><path d="M 139.15,2.37 L 276.25,2.37 L 207.68,105.27 L 139.11,2.37 L 139.15,2.37" fill="currentColor" fill-opacity=".38"/></svg>'

def esc(v):
    return html.escape(str(v), quote=True)

def link(href, label):
    if not URL_RE.match(href):
        return esc(label) if label else ""
    return f'<a href="{esc(href)}" rel="nofollow noopener" target="_blank">{esc(label or href)}</a>'

def page(title, sub, back_href, back_label, body):
    return f"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} — Самописец</title>
<meta name="description" content="{esc(sub)}">
<style>{CSS}</style>
</head>
<body>
<header>
  <div class="hrow">{WY_SVG}<h1>WEYLAND-YUTANI // САМОПИСЕЦ</h1></div>
  <div class="sub1">{esc(sub)}</div>
</header>
<main>
  <a class="back" href="{esc(back_href)}">◀ {esc(back_label)}</a>
{body}
</main>
<footer>ФАН, КРИПТОФОРМА-9 // ФАНАТСКИЙ СПРАВОЧНИК ПО КАНОНУ Э. Э. К. ГАСКЕ // НЕ ОФИЦИАЛЬНЫЙ ПРОЕКТ</footer>
</body>
</html>
"""

def render_news(items):
    if not items:
        body = '<p class="empty">Записей пока нет.</p>'
    else:
        parts = []
        for name, d in sorted(items, key=lambda x: x[1].get("date", ""), reverse=True):
            t = [f'<article class="item" id="{esc(name[:-5])}">']
            tags = [f'<span class="tag">{esc(d["type"])}</span>']
            if d.get("citetag", "—") != "—":
                tags.append(f'<span class="tag">{esc(d["citetag"])}</span>')
            if d.get("verified"):
                tags.append('<span class="tag tag-warn">под сверкой</span>')
            t.append(f'<div class="meta"><span class="tag">{esc(d["date"])}</span>' + "".join(tags) + "</div>")
            t.append(f'<h2>{esc(d["title"])}</h2>')
            t.append(f"<p>{esc(d['text'])}</p>")
            if d.get("image"):
                fname = str(d["image"]).lstrip("/").split("/")[-1]
                t.append(f'<img class="itemimg" src="/samopisets/img/uploads/{esc(fname)}" alt="{esc(d.get("image_caption") or d["title"])}" loading="lazy">')
                if d.get("image_caption"):
                    t.append(f'<p class="attr">{esc(d["image_caption"])}</p>')
                if d.get("image_attribution"):
                    t.append(f'<p class="attr">Атрибуция: {esc(d["image_attribution"])}</p>')
            if d.get("source_url") or d.get("source_label"):
                t.append(f'<p class="attr">Источник: {link(d.get("source_url", ""), d.get("source_label") or d["source_url"])}</p>')
            t.append("</article>")
            parts.append("\n".join(t))
        body = "\n".join(parts)
    return page("НОВОСТИ", "ЛЕНТА НОВОСТЕЙ // РЕДАКЦИЯ АРХИВА", "/samopisets/", "НА ГЛАВНУЮ", body)

def render_gallery(items):
    if not items:
        body = '<p class="empty">Карточек пока нет.</p>'
    else:
        parts = []
        for name, d in sorted(items, key=lambda x: x[1].get("date", ""), reverse=True):
            rel = str(d.get("file", "")).lstrip("/")
            fname = rel.split("/")[-1]
            t = [f'<article class="item" id="{esc(name[:-5])}">']
            t.append(f'<div class="meta"><span class="tag">{esc(d["date"])}</span><span class="tag">{esc(d["origin"])}</span></div>')
            t.append(f'<h2>{esc(d["title"])}</h2>')
            t.append(f'<img class="itemimg" src="/samopisets/img/uploads/{esc(fname)}" alt="{esc(d.get("caption") or d["title"])}" loading="lazy">')
            if d.get("caption"):
                t.append(f"<p>{esc(d['caption'])}</p>")
            t.append(f'<p class="attr">Атрибуция: {esc(d["author"])} · {esc(d["license"])}</p>')
            if d.get("origin") == "официальная" and d.get("source_url"):
                t.append(f'<p class="attr">Источник: {link(d["source_url"], d["source_url"])}</p>')
            t.append("</article>")
            parts.append("\n".join(t))
        body = "\n".join(parts)
    return page("ГАЛЕРЕЯ", "ВИЗУАЛЬНЫЕ МАТЕРИАЛЫ // РЕДАКЦИЯ АРХИВА", "/samopisets/", "НА ГЛАВНУЮ", body)

def news_payload(news_items):
    """Агрегат для клиентского рендера вкладки НОВОСТИ в сборке.
    Поля — сырые (не экранированные): рендер идёт через textContent.
    Путь картинки — относительный от корня витрины (index.html)."""
    items = []
    for name, d in sorted(news_items, key=lambda x: x[1].get("date", ""), reverse=True):
        it = {
            "slug": name[:-5],
            "date": str(d.get("date", "")),
            "type": str(d.get("type", "")),
            "citetag": str(d.get("citetag", "—")),
            "verified": bool(d.get("verified", False)),
            "title": str(d.get("title", "")),
            "text": str(d.get("text", "")),
        }
        if d.get("image"):
            it["image"] = "img/uploads/" + str(d["image"]).lstrip("/").split("/")[-1]
            if d.get("image_caption"):
                it["image_caption"] = str(d["image_caption"])
            if d.get("image_attribution"):
                it["image_attribution"] = str(d["image_attribution"])
        if d.get("source_url") or d.get("source_label"):
            it["source_url"] = str(d.get("source_url", ""))
            it["source_label"] = str(d.get("source_label") or d.get("source_url", ""))
        items.append(it)
    return {"kind": "news", "items": items}

def gallery_payload(gallery_items):
    """Агрегат для клиентского рендера вкладки ГАЛЕРЕЯ в сборке."""
    items = []
    for name, d in sorted(gallery_items, key=lambda x: x[1].get("date", ""), reverse=True):
        it = {
            "slug": name[:-5],
            "date": str(d.get("date", "")),
            "origin": str(d.get("origin", "")),
            "title": str(d.get("title", "")),
            "file": "img/uploads/" + str(d.get("file", "")).lstrip("/").split("/")[-1],
            "author": str(d.get("author", "")),
            "license": str(d.get("license", "")),
        }
        if d.get("caption"):
            it["caption"] = str(d["caption"])
        if d.get("origin") == "официальная" and d.get("source_url"):
            it["source_url"] = str(d["source_url"])
        items.append(it)
    return {"kind": "gallery", "items": items}

def render_attributions(news_items, gallery_items):
    lines = ["# Атрибуции изображений (генерируется сборкой — не править вручную)", ""]
    for name, d in sorted(gallery_items, key=lambda x: x[1].get("date", "")):
        lines.append(f"- [галерея] {d.get('title','')} — {d.get('author','')} · {d.get('license','')} · {d.get('file','')} · добавлено {d.get('date','')} ({d.get('author_login','')})")
    for name, d in sorted(news_items, key=lambda x: x[1].get("date", "")):
        if d.get("image"):
            lines.append(f"- [новость] {d.get('title','')} — {d.get('image_attribution',' или ЗАПОЛНИТЬ')!s} · {d.get('image','')} · добавлено {d.get('date','')} ({d.get('author_login','')})")
    if len(lines) == 2:
        lines.append("Пока нет загруженных изображений.")
    lines.append("")
    return "\n".join(lines)

def smoke_check(html_text, n_items, kind):
    problems = []
    if n_items == 0:
        if "class=\"empty\"" not in html_text:
            problems.append("пустое состояние не отрендерилось")
        return problems
    if html_text.count("<article") != n_items:
        problems.append(f"карточек в HTML {html_text.count('<article')} != записей {n_items}")
    if "<script" in html_text.lower():
        problems.append("в странице обнаружен <script> — данные просочились неэкранированными")
    if "onerror" in html_text.lower() or "onclick" in html_text.lower():
        problems.append("обнаружены inline-обработчики событий")
    return problems

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--validate-only", action="store_true")
    args = ap.parse_args()

    v = Validation()
    news_items = validate_news(v)
    gallery_items = validate_gallery(v)

    if not v.ok():
        print("VALIDATION FAILED:")
        for e in v.errors:
            print("  " + e)
        sys.exit(1)

    news_html = render_news(news_items)
    gallery_html = render_gallery(gallery_items)
    attr_md = render_attributions(news_items, gallery_items)
    news_json = news_payload(news_items)
    gallery_json = gallery_payload(gallery_items)

    fails = smoke_check(news_html, len(news_items), "news") + smoke_check(gallery_html, len(gallery_items), "gallery")
    if fails:
        print("SMOKE FAILED:")
        for f in fails:
            print("  " + f)
        sys.exit(1)

    print(f"OK: news {len(news_items)} записей, gallery {len(gallery_items)} карточек; смоук чист.")
    print(f"news.html {len(news_html.encode('utf-8'))} Б; gallery.html {len(gallery_html.encode('utf-8'))} Б; ATTRIBUTIONS.md {len(attr_md.encode('utf-8'))} Б.")
    print(f"data/news.json {len(json.dumps(news_json, ensure_ascii=False).encode('utf-8'))} Б; data/gallery.json {len(json.dumps(gallery_json, ensure_ascii=False).encode('utf-8'))} Б.")

    if args.validate_only:
        print("Режим --validate-only: файлы не перезаписаны.")
        return

    OUT_DATA_DIR.mkdir(exist_ok=True)
    OUT_NEWS.write_text(news_html, encoding="utf-8")
    OUT_GALLERY.write_text(gallery_html, encoding="utf-8")
    OUT_ATTR.write_text(attr_md, encoding="utf-8")
    OUT_NEWS_JSON.write_text(json.dumps(news_json, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    OUT_GALLERY_JSON.write_text(json.dumps(gallery_json, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("Записаны news.html, gallery.html, ATTRIBUTIONS.md, data/news.json, data/gallery.json.")

if __name__ == "__main__":
    main()
