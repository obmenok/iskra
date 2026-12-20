#!/usr/bin/env python3
"""
Пересборка HTML-страниц выпусков из data/{year}/{slug}.json прямо внутри GitHub Actions
после правок через веб-редактор admin.html (запускается автоматически перед Pagefind).
Не требует SQLite или внешних библиотек — только стандартный Python 3.
"""

import html
import json
import re
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"

MONTHS_RU = {
    1: "января", 2: "февраля", 3: "марта", 4: "апреля",
    5: "мая", 6: "июня", 7: "июля", 8: "августа",
    9: "сентября", 10: "октября", 11: "ноября", 12: "декабря",
}


def format_date_ru(iso_date):
    if not iso_date:
        return ""
    parts = str(iso_date).split("-")
    if len(parts) != 3:
        return str(iso_date)
    try:
        y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
        return f"{d} {MONTHS_RU.get(m, str(m))} {y} г."
    except ValueError:
        return str(iso_date)


def page_shell(title: str, description: str, body_html: str, prefix: str = "../../") -> str:
    return f"""<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(title)}</title>
  <meta name="description" content="{html.escape(description)}">
  <link rel="stylesheet" href="{prefix}assets/archive.css">
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <a class="brand" href="{prefix}index.html">
        <strong>«Опаринская искра»</strong>
        <span>Архив 1941–1959</span>
      </a>
      <nav class="nav-links">
        <a href="{prefix}index.html">Все годы</a>
        <a href="{prefix}search.html">Поиск по архиву</a>
        <a href="https://obmenok.github.io/">← Все вятские газеты</a>
        <button class="btn-tool" type="button" onclick="changeFont(-1)" title="Уменьшить шрифт">A−</button>
        <button class="btn-tool" type="button" onclick="changeFont(1)" title="Увеличить шрифт">A+</button>
        <button class="btn-tool" type="button" onclick="toggleTheme()" title="Светлая / тёмная тема">Тема</button>
      </nav>
    </div>
  </header>
  {body_html}
  <footer class="footer">
    Электронный архив газеты «Опаринская искра» (1941–1959) · Сканы: КОУНБ им. А. И. Герцена ·
    <a href="{prefix}qa_review.html">Контроль качества OCR</a> ·
    <a href="https://obmenok.github.io/">Цифровой архив вятской прессы</a>
  </footer>
  <script src="{prefix}assets/archive.js"></script>
</body>
</html>
"""


def is_classified_ad(article: dict, page_num: int, total_pages: int) -> bool:
    head = (article.get("headline") or "").strip().lower()
    text = (article.get("text") or "").strip().lower()
    author = (article.get("author") or "").strip().lower()
    if "<table" in text or text.count("|") >= 8:
        return False
    if re.search(r"(?:^|\b)(объявлени|извещени|требуют?ся|прода[её]тся|утерян|ушла\s+гончая|доводится\s+до\s+сведения|подписывайтесь\s+на\s+свой\s+журнал|штемпельно-каучуковая|выплачено\s+\d+\s+руб)", head + " " + text[:180]):
        return True
    if page_num == total_pages and len(text) < 420:
        has_personal_author = bool(re.search(r"^[а-яё]\.\s*[а-яё]{3,}", author))
        if not has_personal_author and re.search(
            r"(?:^|\b)(дирекция|контора\s+связи|мастерская|райотдел|союзпечать|сберкасса|райком\s+вкп|райисполком|райпотребсоюз|сельпо)\b",
            author + " " + text[-90:],
        ):
            return True
    return False


def sanitize_html_table(raw_html: str) -> str:
    m = re.search(r"<table\b[^>]*>.*?</table>", raw_html, flags=re.I | re.S)
    if not m:
        return ""
    tbl = m.group(0)
    tbl = re.sub(r"<(/?)(?:table|thead|tbody|tfoot|tr|th|td)\b[^>]*>", lambda g: _clean_table_tag(g), tbl, flags=re.I)
    tbl = re.sub(r"<script\b[^>]*>.*?</script>", "", tbl, flags=re.I | re.S)
    tbl = re.sub(r"<table\b[^>]*>", '<table class="article-table">', tbl, count=1, flags=re.I)
    tbl = _balance_table_header_colspans(tbl)
    return f'<div class="article-table-wrap">{tbl}</div>'


def _clean_table_tag(m: re.Match) -> str:
    full = m.group(0)
    if full.startswith("</"):
        tag = re.match(r"</([a-z]+)", full, re.I).group(1).lower()
        return f"</{tag}>"
    tag = re.match(r"<([a-z]+)", full, re.I).group(1).lower()
    attrs = []
    if tag in ("th", "td"):
        for attr in ("colspan", "rowspan"):
            am = re.search(rf'\b{attr}\s*=\s*["\']?(\d+)', full, re.I)
            if am:
                val = int(am.group(1))
                if 1 <= val <= 30:
                    attrs.append(f'{attr}="{val}"')
    return f"<{tag}{' ' + ' '.join(attrs) if attrs else ''}>"


def _balance_table_header_colspans(tbl: str) -> str:
    tr_matches = list(re.finditer(r"<tr\b[^>]*>(.*?)</tr>", tbl, flags=re.I | re.S))
    if len(tr_matches) < 3:
        return tbl

    def _row_cells(inner: str):
        out = []
        for cm in re.finditer(r"<(th|td)\b([^>]*)>(.*?)</\1>", inner, flags=re.I | re.S):
            attrs = cm.group(2)
            cs = int(m.group(1)) if (m := re.search(r'colspan="(\d+)"', attrs, re.I)) else 1
            rs = int(m.group(1)) if (m := re.search(r'rowspan="(\d+)"', attrs, re.I)) else 1
            out.append((cm.group(1).lower(), cs, rs, cm.start(), cm.end(), cm.group(0)))
        return out

    row_widths = [sum(c[1] for c in _row_cells(tr.group(1))) for tr in tr_matches]
    body_widths = [w for w in row_widths[2:] if w > 0]
    if not body_widths:
        return tbl
    target_cols = max(set(body_widths), key=body_widths.count)
    r0_cells = _row_cells(tr_matches[0].group(1))
    r1_cells = _row_cells(tr_matches[1].group(1))
    if not r0_cells or not r1_cells:
        return tbl
    if not any(c[2] > 1 for c in r0_cells):
        return tbl
    r0_sum = sum(c[1] for c in r0_cells)
    missing = target_cols - r0_sum
    if missing > 0:
        last_tag, last_cs, last_rs, s0, e0, full_cell = r0_cells[-1]
        if last_rs == 1:
            new_cs = last_cs + missing
            if 'colspan="' in full_cell:
                new_cell = re.sub(r'colspan="\d+"', f'colspan="{new_cs}"', full_cell, count=1)
            else:
                new_cell = full_cell.replace(f"<{last_tag}", f'<{last_tag} colspan="{new_cs}"', 1)
            tr0_inner = tr_matches[0].group(1)
            new_tr0 = tr0_inner[:s0] + new_cell + tr0_inner[e0:]
            tbl = tbl[: tr_matches[0].start(1)] + new_tr0 + tbl[tr_matches[0].end(1) :]
    return tbl


def format_inline_html(text: str) -> str:
    esc = html.escape(text)
    esc = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", esc)
    esc = re.sub(r"&lt;(b|strong)&gt;(.*?)&lt;/\1&gt;", r"<strong>\2</strong>", esc, flags=re.I)
    return esc


def render_article_body(body_txt: str) -> str:
    if not body_txt:
        return ""
    blocks = re.split(r"\n\s*\n", body_txt.strip())
    out = []
    for blk in blocks:
        blk = blk.strip()
        if not blk:
            continue
        if "<table" in blk.lower() and "</table>" in blk.lower():
            pre, rest = re.split(r"(?=<table\b)", blk, maxsplit=1, flags=re.I)
            tbl_m = re.search(r"<table\b[^>]*>.*?</table>", rest, flags=re.I | re.S)
            if pre.strip():
                out.append(f"<p>{format_inline_html(pre.strip())}</p>")
            if tbl_m:
                out.append(sanitize_html_table(tbl_m.group(0)))
                post = rest[tbl_m.end() :].strip()
                if post:
                    out.append(f"<p>{format_inline_html(post)}</p>")
            continue
        lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
        i = 0
        while i < len(lines):
            ln = lines[i]
            if ln.count("|") >= 2:
                tbl_lines = []
                while i < len(lines) and lines[i].count("|") >= 2:
                    tbl_lines.append(lines[i])
                    i += 1
                rows = []
                for tl in tbl_lines:
                    cells = [c.strip() for c in tl.strip("|").split("|")]
                    if all(re.fullmatch(r"[-:\s]+", c or "-") for c in cells):
                        continue
                    rows.append(cells)
                if rows:
                    ncols = max(len(r) for r in rows)
                    thead = "".join(f"<th>{format_inline_html(c)}</th>" for c in rows[0] + [""] * (ncols - len(rows[0])))
                    tbody_rows = []
                    for r in rows[1:]:
                        tds = "".join(f"<td>{format_inline_html(c)}</td>" for c in r + [""] * (ncols - len(r)))
                        tbody_rows.append(f"<tr>{tds}</tr>")
                    out.append(
                        f'<div class="article-table-wrap"><table class="article-table">'
                        f'<thead><tr>{thead}</tr></thead><tbody>{"".join(tbody_rows)}</tbody></table></div>'
                    )
                continue
            out.append(f"<p>{format_inline_html(ln)}</p>")
            i += 1
    return "".join(out)


def render_zone_svg_shapes(raw_boxes: list, art_id: str, tip: str):
    shapes = []
    has_box = False
    if not isinstance(raw_boxes, list):
        return shapes, False
    if len(raw_boxes) == 4 and all(isinstance(v, (int, float)) for v in raw_boxes):
        raw_boxes = [raw_boxes]
    tip_esc = html.escape(tip)
    for b in raw_boxes:
        if isinstance(b, list) and len(b) == 4 and all(isinstance(v, (int, float)) for v in b):
            y1, x1, y2, x2 = [max(0.0, min(1000.0, float(v))) for v in b]
            if y2 > y1 + 3 and x2 > x1 + 3:
                has_box = True
                shapes.append(
                    f'<rect class="scan-zone" data-art="{art_id}" '
                    f'x="{x1:.1f}" y="{y1:.1f}" width="{(x2-x1):.1f}" height="{(y2-y1):.1f}">'
                    f"<title>{tip_esc}</title></rect>"
                )
        elif isinstance(b, dict) and isinstance(b.get("poly"), list) and len(b["poly"]) >= 3:
            pts = []
            for pt in b["poly"]:
                if isinstance(pt, list) and len(pt) == 2 and all(isinstance(v, (int, float)) for v in pt):
                    px = max(0.0, min(1000.0, float(pt[0])))
                    py = max(0.0, min(1000.0, float(pt[1])))
                    pts.append(f"{px:.1f},{py:.1f}")
            if len(pts) >= 3:
                has_box = True
                shapes.append(
                    f'<polygon class="scan-zone" data-art="{art_id}" points="{" ".join(pts)}">'
                    f"<title>{tip_esc}</title></polygon>"
                )
    return shapes, has_box


def render_issue_from_data(data: dict) -> str:
    yr = data["year"]
    slug = data["issue_slug"]
    img_base = (data.get("image_base_url") or "/media").rstrip("/")
    pgs = data.get("pages") or []

    prev_link = ""
    if data.get("prev"):
        p_iss = data["prev"]
        prev_link = f'<a data-nav="prev" href="../../{p_iss["year"]}/{p_iss["slug"]}/index.html">← № {html.escape(p_iss["slug"])} ({p_iss["year"]})</a>'
    next_link = ""
    if data.get("next"):
        n_iss = data["next"]
        next_link = f'<a data-nav="next" href="../../{n_iss["year"]}/{n_iss["slug"]}/index.html">№ {html.escape(n_iss["slug"])} ({n_iss["year"]}) →</a>'

    date_human = format_date_ru(data.get("issue_date"))
    dow = f" ({data['day_of_week']})" if data.get("day_of_week") else ""
    num_label = data.get("continuous_no") or f"№ {slug}"
    issue_heading = f"«Опаринская искра» · {num_label}"
    if date_human:
        issue_heading += f" от {date_human}"

    tab_buttons = [f'<button class="page-tab" type="button">Полоса {p["page_num"]}</button>' for p in pgs]
    pane_blocks = []

    for p in pgs:
        pnum = p["page_num"]
        img_url = p.get("img_url") or f"{img_base}/pages/{yr}/{slug}/{pnum}.webp"
        arts = p.get("articles") or []
        zone_shapes = []

        if arts:
            engine_lbl = p.get("engine") or "AI OCR"
            if p.get("manual_edited"):
                pr_lbl = " · вычитано редактором"
            elif p.get("is_proofread"):
                pr_lbl = " · вычитано ИИ-корректором"
            else:
                pr_lbl = ""
            art_html = []
            for a_idx, a in enumerate(arts, start=1):
                art_id = f"art-p{pnum}-{a_idx}"
                h_txt = (a.get("headline") or "").strip()
                au_txt = (a.get("author") or "").strip()
                body_txt = (a.get("text") or "").strip()
                tip = h_txt or f"Заметка #{a_idx}"
                shapes, has_box = render_zone_svg_shapes(a.get("boxes") or [], art_id, tip)
                zone_shapes.extend(shapes)

                locate_btn = (
                    f'<button class="btn-locate" type="button" data-art="{art_id}" title="Подсветить на скане">На скане</button>'
                    if has_box
                    else ""
                )
                if h_txt:
                    head_row = f'<div class="article-head-row"><h2>{html.escape(h_txt)}</h2>{locate_btn}</div>'
                elif locate_btn:
                    head_row = f'<div class="article-head-row" style="margin-bottom:4px">{locate_btn}</div>'
                else:
                    head_row = ""
                p_els = render_article_body(body_txt)
                au_el = f'<div class="article-author">{html.escape(au_txt)}</div>' if au_txt else ""
                art_html.append(f'<article class="article-item" id="{art_id}">{head_row}{p_els}{au_el}</article>')

            hint_zones = " · кликните по заметке на скане, чтобы перейти к тексту" if zone_shapes else ""
            badge = f'<div class="ocr-badge">Распознано: {html.escape(engine_lbl)}{pr_lbl} · статей: {len(arts)}{hint_zones}</div>'
            text_inner = badge + "".join(art_html)
        else:
            text_inner = '<div class="pending-note">Текст этой полосы ещё находится в очереди автоматического распознавания. Скан доступен для чтения слева.</div>'

        scan_qs = urllib.parse.urlencode(
            {"img": img_url, "title": f"«Опаринская искра» · {num_label} ({yr}) · полоса {pnum}"}
        )
        zones_btn = '<button class="btn-tool" type="button" data-toggle-zones>Рамки: Вкл</button>' if zone_shapes else ""
        svg_overlay = (
            f'<svg class="scan-overlay" viewBox="0 0 1000 1000" preserveAspectRatio="none">{"".join(zone_shapes)}</svg>'
            if zone_shapes
            else ""
        )
        pane_blocks.append(
            f"""<div class="page-pane">
  <div class="viewer-box">
    <div class="viewer-bar">
      <span>Полоса {pnum} из {len(pgs)} · <span class="zoom-label">100%</span></span>
      <div>
        {zones_btn}
        <button class="btn-tool" type="button" data-zoom="out">−</button>
        <button class="btn-tool" type="button" data-zoom="fit">100%</button>
        <button class="btn-tool" type="button" data-zoom="in">+</button>
        <a class="btn-tool" href="../../scan.html?{html.escape(scan_qs)}" target="_blank" rel="noopener">Открыть скан ↗</a>
      </div>
    </div>
    <div class="viewer-stage"><div class="scan-wrap"><img src="{html.escape(img_url)}" alt="Опаринская искра {yr} № {html.escape(slug)} полоса {pnum}" loading="lazy">{svg_overlay}</div></div>
  </div>
  <div class="text-box">{text_inner}</div>
</div>"""
        )

    body_html = f"""<main class="wrap-wide" data-pagefind-body data-pagefind-meta="title:{html.escape(issue_heading)}" data-pagefind-filter="Год:{yr}">
  <div class="issue-head">
    <div>
      <div class="kicker"><a href="../../index.html">Архив</a> / <a href="../index.html">{yr} год</a> / Выпуск {html.escape(slug)}</div>
      <h1>{html.escape(issue_heading)}{html.escape(dow)}</h1>
    </div>
    <nav class="issue-nav">{prev_link}{next_link}</nav>
  </div>
  <div class="page-tabs">{"".join(tab_buttons)}</div>
  {"".join(pane_blocks)}
</main>"""

    return page_shell(
        f"{issue_heading} — Опаринская искра",
        f"Выпуск газеты Опаринская искра {num_label} за {yr} год ({len(pgs)} полос).",
        body_html,
        prefix="../../",
    )


def main():
    if not DATA_DIR.exists():
        print("data/ directory not found, skipping rebuild.")
        return
    rebuilt = 0
    qa_entries = []
    qa_by_issue = {}
    for jf in sorted(DATA_DIR.glob("*/*.json")):
        data = json.loads(jf.read_text(encoding="utf-8"))
        yr = data["year"]
        slug = data["issue_slug"]
        out_html = ROOT / str(yr) / slug / "index.html"
        out_html.parent.mkdir(parents=True, exist_ok=True)
        out_html.write_text(render_issue_from_data(data), encoding="utf-8")
        rebuilt += 1

        has_qa = False
        for p in data.get("pages") or []:
            fl = (p.get("qa_flags") or "").strip()
            if fl:
                has_qa = True
                qa_entries.append((yr, slug, p["page_num"], fl, p.get("engine") or ""))
        qa_by_issue[(str(yr), str(slug))] = has_qa

    # Обновляем флаг qa в data/manifest.json (чтобы [QA] исчезал из списка в admin.html)
    manifest_p = DATA_DIR / "manifest.json"
    if manifest_p.exists():
        man = json.loads(manifest_p.read_text(encoding="utf-8"))
        for yr_s, items in (man.get("years") or {}).items():
            for it in items:
                key = (str(yr_s), str(it.get("slug")))
                if key in qa_by_issue:
                    it["qa"] = qa_by_issue[key]
        manifest_p.write_text(json.dumps(man, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    # Пересобираем qa_review.html с актуальным списком флагов
    qa_rows = "".join(
        f'<tr><td><a href="{y}/{html.escape(s)}/index.html#p{p}">{y} / № {html.escape(s)} / стр. {p}</a></td>'
        f"<td>{html.escape(fl)}</td><td>{html.escape(eng)}</td></tr>"
        for y, s, p, fl, eng in qa_entries
    )
    qa_body = f"""<main class="wrap">
  <h1>Контроль качества OCR ({len(qa_entries)} отмеченных полос)</h1>
  <table style="width:100%;border-collapse:collapse;font-family:sans-serif;font-size:14px">
    <thead><tr><th align="left">Полоса</th><th align="left">Флаги QA</th><th align="left">Модель</th></tr></thead>
    <tbody>{qa_rows or '<tr><td colspan="3">Проблемных полос пока нет.</td></tr>'}</tbody>
  </table>
</main>"""
    (ROOT / "qa_review.html").write_text(
        page_shell("QA-контроль — Опаринская искра", "Список полос с флагами контроля качества.", qa_body, prefix=""),
        encoding="utf-8",
    )
    print(f"Rebuilt {rebuilt} issue HTML pages from data/*.json (QA flags remaining: {len(qa_entries)})")


if __name__ == "__main__":
    main()
