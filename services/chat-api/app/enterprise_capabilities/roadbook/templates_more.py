"""Additional roadbook visual directions: ink-wash (rb-ink) and sunny pop (rb-pop).

Kept apart from ``templates.py`` so the three original renderers stay focused.
Every renderer consumes the same prepared data structure produced by
``templates._prepare`` and returns one self-contained HTML document.
"""
from __future__ import annotations

from . import templates as base


def _head(title: str, name: str, css: str) -> list[str]:
    return [
        "<!doctype html>",
        "<html lang='zh-CN'>",
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{base._esc(title)} · {base._esc(name)}</title>",
        "<style>" + css + base._EXTRA_CSS + "</style>",
        "</head>",
    ]


# ---------------------------------------------------------------------------
# rb-ink — 水墨山河
# ---------------------------------------------------------------------------

_INK_CSS = """
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;background:#ded5c2;color:#25302c;font-family:"Songti SC","Noto Serif SC","STSong","SimSun",serif;line-height:1.8}
.rb-page{max-width:880px;margin:0 auto;background:#f7f1e3;background-image:radial-gradient(rgba(70,60,40,.06) 1px,transparent 1px);background-size:20px 20px;box-shadow:0 24px 70px rgba(35,30,20,.22)}
.rb-cover{position:relative;padding:68px 60px 42px;overflow:hidden}
.rb-seal{position:absolute;right:58px;top:64px;width:76px;height:76px;border:3px solid #b5452f;border-radius:12px;color:#b5452f;display:flex;align-items:center;justify-content:center;flex-direction:column;font-size:19px;font-weight:700;letter-spacing:6px;line-height:1.3;transform:rotate(-3deg);opacity:.92}
.rb-eyebrow{margin:0 0 14px;font-family:"Microsoft YaHei",sans-serif;font-size:12px;letter-spacing:.32em;color:#7d8a7f;text-transform:uppercase}
.rb-title{margin:0;font-size:clamp(34px,5.4vw,58px);line-height:1.22;letter-spacing:.06em;color:#1d2825;max-width:660px;font-weight:700}
.rb-date{margin:18px 0 0;font-family:"Microsoft YaHei",sans-serif;font-size:14px;color:#6f7c70;letter-spacing:.08em}
.rb-rule{height:0;border-top:1px solid #b9ae96;margin:28px 0 6px;position:relative}
.rb-rule::after{content:"";position:absolute;left:0;right:0;top:4px;border-top:1px solid #cfc5ae}
.rb-chips{list-style:none;margin:22px 0 0;padding:0;display:flex;flex-wrap:wrap;gap:10px 26px;font-family:"Microsoft YaHei",sans-serif;font-size:13.5px}
.rb-chip{display:flex;gap:8px;align-items:baseline;color:#4b564f}
.rb-chip span{color:#8b9387;letter-spacing:.08em}
.rb-chip b{font-weight:600;color:#24302c}
.rb-tags{list-style:none;margin:20px 0 0;padding:0;display:flex;flex-wrap:wrap;gap:8px}
.rb-tag{font-family:"Microsoft YaHei",sans-serif;font-size:12px;color:#7c5a3f;border:1px solid #cdbb9d;border-radius:999px;padding:2px 12px;background:rgba(255,252,244,.7)}
.rb-interests{margin:14px 0 0;font-family:"Microsoft YaHei",sans-serif;font-size:13px;color:#6d7568}
.rb-illus-note{margin:8px 0 0;font-family:"Microsoft YaHei",sans-serif;font-size:11.5px;color:#9a9f93;letter-spacing:.06em}
.rb-sec{padding:36px 60px 8px}
.rb-sec__head{display:flex;align-items:baseline;gap:16px;margin-bottom:6px}
.rb-sec__no{font-size:22px;color:#b5452f;font-weight:700;letter-spacing:.1em}
.rb-sec__head h2{margin:0;font-size:27px;letter-spacing:.14em;color:#1d2825;font-weight:700}
.rb-sec__en{font-family:"Microsoft YaHei",sans-serif;font-size:11px;letter-spacing:.28em;color:#9a9f93;margin-left:auto;text-transform:uppercase}
.rb-sec__sub{margin:0 0 18px;font-family:"Microsoft YaHei",sans-serif;font-size:13px;color:#7f877b;letter-spacing:.04em}
.rb-mapcard{background:#fbf7ec;border:1px solid #c9bda4;border-radius:4px;padding:16px 18px 12px;box-shadow:0 8px 26px rgba(70,55,35,.08)}
.rb-route-map{display:block;width:100%;max-width:720px;height:auto;margin:0 auto}
.rb-route-map .rm-halo{fill:none;stroke:#c9bda4;stroke-width:1.8;stroke-dasharray:3 6;stroke-linecap:round}
.rb-route-map .rm-dot{fill:#fbf7ec;stroke:#b5452f;stroke-width:3}
.rb-route-map .rm-node--1 .rm-dot{fill:#f3ecdc;stroke:#5f6f5a}
.rb-route-map .rm-node--2 .rm-dot{fill:#fbf7ec;stroke:#b08a55}
.rb-route-map .rm-num{fill:#24302c;font-family:'STKaiti','KaiTi','Songti SC',serif;font-size:25px;font-weight:700}
.rb-route-map .rm-city{fill:#24302c;font-family:'Songti SC','STSong',serif;font-size:27px;font-weight:700}
.rb-route-map .rm-days-bg{fill:#f3ecdc;stroke:#c9bda4;stroke-width:1}
.rb-route-map .rm-days-text{fill:#7a4326;font-family:"Microsoft YaHei",sans-serif;font-size:17px;font-weight:700}
.rb-route-map .rm-note{fill:#7f877b;font-family:"Microsoft YaHei",sans-serif;font-size:19.5px}
.rb-route-map .rm-link{fill:none;stroke:#b5452f;stroke-width:3;stroke-linecap:round;stroke-dasharray:1 9;marker-end:url(#rb-map-arrow)}
.rb-route-map .rm-arrow{fill:#b5452f}
.rb-legend{display:flex;flex-wrap:wrap;gap:6px 18px;align-items:center;margin-top:8px;font-family:"Microsoft YaHei",sans-serif;font-size:12px;color:#7a8277}
.rb-legend__dot{display:inline-block;width:9px;height:9px;border-radius:50%;background:#b5452f;margin-right:5px;vertical-align:middle}
.rb-legend__dash{display:inline-block;width:20px;border-top:2px dashed #8c9a8c;margin-right:5px;vertical-align:middle}
.rb-legend__note{margin-left:auto;color:#9a9f93}
.rb-geo-note{font-family:"Microsoft YaHei",sans-serif;font-size:12px;line-height:1.7;margin:6px 0 14px;color:#8b9286}
.rb-navlist{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:12px}
.rb-nav{display:flex;gap:14px;background:#fbf7ec;border:1px solid #d6cbb3;border-radius:4px;padding:14px 18px}
.rb-nav__icon{font-size:20px;line-height:1.4}
.rb-nav__body{flex:1;min-width:0}
.rb-nav__route{margin:0;font-size:15.5px;display:flex;flex-wrap:wrap;gap:8px;align-items:center;color:#24302c}
.rb-nav__route .arr{color:#b5452f}
.rb-nav__mode{font-family:"Microsoft YaHei",sans-serif;font-size:11.5px;color:#6f7c70;border:1px solid #c9bda4;border-radius:999px;padding:1px 9px;margin-left:6px}
.rb-nav__meta{margin:4px 0 0;font-family:"Microsoft YaHei",sans-serif;font-size:12px;color:#7f877b;display:flex;flex-wrap:wrap;gap:4px 16px}
.rb-nav__tip{margin:6px 0 0;font-size:13.5px;color:#4f5a52}
.rb-maplink{font-family:"Microsoft YaHei",sans-serif;font-size:12px;color:#b5452f;text-decoration:none;border-bottom:1px dotted #b5452f}
.rb-empty{background:#fbf7ec;border:1px dashed #c9bda4;border-radius:4px;padding:16px 18px;font-family:"Microsoft YaHei",sans-serif;font-size:13px;color:#7f877b}
.rb-days{display:flex;flex-direction:column;gap:26px}
.rb-day{display:flex;gap:22px;border-top:1px solid #d6cbb3;padding-top:22px}
.rb-day:first-child{border-top:0;padding-top:4px}
.rb-day__side{flex:0 0 86px;text-align:center}
.rb-day__big{display:block;font-size:52px;line-height:1;color:#b5452f;font-weight:700;letter-spacing:-.02em}
.rb-day__label{display:block;margin-top:6px;font-family:"Microsoft YaHei",sans-serif;font-size:11px;letter-spacing:.3em;color:#9a9f93}
.rb-day__main{flex:1;min-width:0}
.rb-day__main h2{margin:0;font-size:20px;letter-spacing:.06em;color:#1d2825}
.rb-day__main h3{margin:2px 0 12px;font-size:15px;font-weight:500;color:#6f7c70;letter-spacing:.06em}
.rb-items{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:14px}
.rb-item{display:flex;gap:14px}
.rb-item__time{flex:0 0 54px;font-family:"Microsoft YaHei",sans-serif;font-size:12px;color:#8b9286;padding-top:2px;letter-spacing:.04em}
.rb-item__main{flex:1;min-width:0}
.rb-item__head{display:flex;flex-wrap:wrap;align-items:baseline;gap:8px}
.rb-item__title{margin:0;font-size:16px;font-weight:700;color:#24302c;letter-spacing:.03em}
.rb-kind{font-family:"Microsoft YaHei",sans-serif;font-size:11px;color:#7c8a7c;border:1px solid #c9d0c0;border-radius:999px;padding:0 8px;white-space:nowrap}
.rb-item__detail{margin:4px 0 0;font-size:13.5px;color:#4f5a52}
.rb-daytip{margin-top:14px;padding:10px 14px;border-left:3px solid #b5452f;background:#f3ecdc;font-size:13px;color:#4b564f}
.rb-daytip__label{display:block;font-family:"Microsoft YaHei",sans-serif;font-size:11px;letter-spacing:.2em;color:#b5452f;margin-bottom:2px}
.rb-daytip p{margin:0}
.rb-empty-line{font-family:"Microsoft YaHei",sans-serif;font-size:13px;color:#8b9286}
.rb-prac{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
.rb-pcard{background:#fbf7ec;border:1px solid #d6cbb3;border-radius:4px;padding:16px 18px}
.rb-pcard--wide{grid-column:1/-1}
.rb-pcard h3{margin:0 0 8px;font-size:15.5px;letter-spacing:.08em;color:#1d2825}
.rb-pcard p{margin:0;font-size:13.5px;color:#4f5a52}
.rb-pcard ul{margin:0;padding-left:18px;font-size:13.5px;color:#4f5a52}
.rb-pcard li{margin:3px 0}
.rb-checks{list-style:none;padding-left:0!important}
.rb-checks li{position:relative;padding-left:20px}
.rb-checks li::before{content:"☐";position:absolute;left:0;color:#b5452f}
.rb-note__lead{margin-bottom:8px!important;color:#6f7c70!important}
.rb-budget{width:100%;border-collapse:collapse;font-family:"Microsoft YaHei",sans-serif;font-size:13px}
.rb-budget th{text-align:left;font-weight:600;color:#6f7c70;border-bottom:1px solid #c9bda4;padding:6px 8px}
.rb-budget td{border-bottom:1px dashed #d6cbb3;padding:6px 8px;color:#33403a;vertical-align:top}
.rb-budget td:last-child,.rb-budget th:last-child{text-align:right;white-space:nowrap}
.rb-budget-empty{font-family:"Microsoft YaHei",sans-serif;font-size:13px;color:#8b9286}
.rb-caveat{font-family:"Microsoft YaHei",sans-serif;font-size:11.5px;color:#9a9f93;margin-top:8px!important}
.rb-source-list{margin:0;padding-left:18px;font-family:"Microsoft YaHei",sans-serif;font-size:12.5px;color:#6f7c70}
.rb-source-list a{color:#8a5a3a;text-decoration:underline;text-underline-offset:2px}
.rb-src-none{font-family:"Microsoft YaHei",sans-serif;font-size:12.5px;color:#9a9f93}
.rb-disclaimer{margin:16px 0 0;font-family:"Microsoft YaHei",sans-serif;font-size:12px;color:#8b9286;border-top:1px solid #d6cbb3;padding-top:12px}
.rb-colophon{display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-top:8px;font-family:"Microsoft YaHei",sans-serif;font-size:11.5px;color:#9a9f93}
.rb-footer{text-align:center;font-family:"Microsoft YaHei",sans-serif;font-size:11.5px;letter-spacing:.2em;color:#9a9f93;padding:26px 20px 36px}
@media (max-width:720px){
  .rb-cover{padding:44px 26px 30px}
  .rb-seal{right:26px;top:40px;width:58px;height:58px;font-size:15px}
  .rb-sec{padding:28px 26px 6px}
  .rb-prac{grid-template-columns:1fr}
  .rb-day{gap:14px}
  .rb-day__side{flex-basis:58px}
  .rb-day__big{font-size:38px}
}
@media print{body{background:#fff}.rb-page{box-shadow:none}.rb-sec{break-inside:avoid-page}.rb-day{break-inside:avoid}}
"""


def _render_ink(d: dict) -> str:
    name = d.get("templateName") or base._TEMPLATE_NAMES["rb-ink"]
    title = d["title"]
    out: list[str] = []
    add = out.append
    out.extend(_head(title, name, _INK_CSS))
    add('<body class="rb-theme-ink">')
    add('<main class="rb-page">')

    # ---- cover ----
    add('<header class="rb-cover">')
    add('<div class="rb-seal" aria-hidden="true"><span>山</span><span>河</span></div>')
    add('<p class="rb-eyebrow">山水行记 · TRAVEL NOTES</p>')
    add(f'<h1 class="rb-title">{base._esc(title)}</h1>')
    if d["dateRange"]:
        add(f'<p class="rb-date">📅 {base._esc(d["dateRange"])}</p>')
    add('<div class="rb-rule" aria-hidden="true"></div>')
    if d["chips"]:
        add('<ul class="rb-chips">' + "".join(
            f'<li class="rb-chip"><span>{base._esc(c["label"])}</span><b>{base._esc(c["value"])}</b></li>'
            for c in d["chips"]
        ) + "</ul>")
    if d["tags"]:
        add('<ul class="rb-tags">' + "".join(f'<li class="rb-tag">#{base._esc(t)}</li>' for t in d["tags"]) + "</ul>")
    if d["interests"]:
        add(f'<p class="rb-interests">想体验：{base._esc(" · ".join(d["interests"]))}</p>')
    add("</header>")

    # ---- route ----
    add('<section class="rb-sec rb-route-sec" aria-labelledby="rb-ink-route">')
    add('<div class="rb-sec__head"><span class="rb-sec__no">壹</span>'
        '<h2 id="rb-ink-route">山水路线</h2><span class="rb-sec__en">The Route</span></div>')
    add('<p class="rb-sec__sub">一站一程，顺着这幅小图慢慢走。</p>')
    add('<div class="rb-mapcard">')
    add(base._route_svg(d["route"], d.get("geo")))
    add('<div class="rb-legend"><span><i class="rb-legend__dot" aria-hidden="true"></i>停留点</span>'
        '<span><i class="rb-legend__dash" aria-hidden="true"></i>建议路线</span>'
        f'<span class="rb-legend__note">{base._esc(d["mapNote"])}</span></div>')
    add("</div>")
    add("</section>")

    # ---- navigation ----
    add('<section class="rb-sec rb-nav-sec" aria-labelledby="rb-ink-nav">')
    add('<div class="rb-sec__head"><span class="rb-sec__no">贰</span>'
        '<h2 id="rb-ink-nav">行路指南</h2><span class="rb-sec__en">Getting Around</span></div>')
    add('<p class="rb-sec__sub">城际交通与市内移动，出发前再核对一次班次。</p>')
    if d.get("geo"):
        add('<p class="rb-geo-note">🧭 里程与时长由 OSRM 驾车路线估算（© OpenStreetMap contributors）；实时路况、班次与导航请以高德 / 百度地图为准。</p>')
    if d["navigation"]:
        add('<ol class="rb-navlist">')
        for nav in d["navigation"]:
            icon = base._mode_icon(nav["mode"])
            add('<li class="rb-nav">')
            add(f'<span class="rb-nav__icon" aria-hidden="true">{icon}</span>')
            add('<div class="rb-nav__body">')
            add(f'<p class="rb-nav__route"><span>{base._esc(nav["from"])}</span>'
                f'<span class="arr" aria-hidden="true">→</span><span>{base._esc(nav["to"])}</span>'
                f'<span class="rb-nav__mode">{icon} {base._esc(nav["mode"])}</span></p>')
            meta = []
            if nav["duration"]:
                meta.append(f'<span>⏱ {base._esc(nav["duration"])}</span>')
            if nav["distance"]:
                meta.append(f'<span>📏 {base._esc(nav["distance"])}</span>')
            if nav.get("geo"):
                meta.append('<span>🧭 OSRM 实测</span>')
            if meta:
                add('<p class="rb-nav__meta">' + "".join(meta) + "</p>")
            if nav["tip"]:
                add(f'<p class="rb-nav__tip">{base._esc(nav["tip"])}</p>')
            keyword = nav["to"] or nav["from"]
            href = base._amap_url(keyword)
            if href:
                add(f'<p class="rb-nav__meta"><a class="rb-maplink" href="{base._esc(href)}" '
                    f'target="_blank" rel="noopener noreferrer">📍 在地图中查看 {base._esc(keyword)}</a></p>')
            add("</div></li>")
        add("</ol>")
    else:
        add('<div class="rb-empty"><p>城际交通与市内导航请在出发前用高德 / 百度地图复核。</p>')
        href = base._amap_url(d["destination"])
        if href:
            add(f'<p><a class="rb-maplink" href="{base._esc(href)}" target="_blank" rel="noopener noreferrer">'
                f'📍 在地图中查看 {base._esc(d["destination"])}</a></p>')
        add("</div>")
    add("</section>")

    # ---- days ----
    add('<section class="rb-sec rb-days-sec" aria-labelledby="rb-ink-days">')
    add('<div class="rb-sec__head"><span class="rb-sec__no">叁</span>'
        '<h2 id="rb-ink-days">逐日行程</h2><span class="rb-sec__en">Day by Day</span></div>')
    add('<p class="rb-sec__sub">一天一页，把风景与留白都写进来。</p>')
    if d["tripDays"]:
        add('<div class="rb-days">')
        for day in d["tripDays"]:
            day_no = day["day"]
            parts = [f"第 {day_no} 天"]
            if day["date"]:
                parts.append(day["date"])
            if day["city"]:
                parts.append(day["city"])
            add(f'<section class="rb-day" id="day-{day_no}">')
            add(f'<div class="rb-day__side" aria-hidden="true"><span class="rb-day__big">{day_no:02d}</span>'
                '<span class="rb-day__label">DAY</span></div>')
            add('<div class="rb-day__main">')
            add(f'<h2>{base._esc(" · ".join(parts))}</h2>')
            if day["theme"]:
                add(f'<h3>{base._esc(day["theme"])}</h3>')
            if day["items"]:
                add('<ol class="rb-items">')
                for item in day["items"]:
                    icon, label = base._KINDS[item["kind"]]
                    add(f'<li class="rb-item k-{item["kind"]}">')
                    add(f'<span class="rb-item__time">{base._esc(item["time"] or "—")}</span>')
                    add('<div class="rb-item__main"><div class="rb-item__head">'
                        f'<h4 class="rb-item__title">{base._esc(item["title"])}</h4>'
                        f'<span class="rb-kind">{icon} {label}</span></div>')
                    if item["detail"]:
                        add(f'<p class="rb-item__detail">{base._esc(item["detail"])}</p>')
                    add(base._media_figure(item))
                    add("</div></li>")
                add("</ol>")
            else:
                add('<p class="rb-empty-line">这一天暂无具体安排。</p>')
            if day["tip"]:
                add('<div class="rb-daytip"><span class="rb-daytip__label">小贴士 · NOTE</span>'
                    f'<p>{base._esc(day["tip"])}</p></div>')
            add("</div></section>")
        add("</div>")
    else:
        add('<div class="rb-empty"><p>行程尚未生成，可以先补充每天的城市与安排。</p></div>')
    add("</section>")

    # ---- practical ----
    prac = d["practical"]
    add('<section class="rb-sec rb-practical-sec" aria-labelledby="rb-ink-prac">')
    add('<div class="rb-sec__head"><span class="rb-sec__no">肆</span>'
        '<h2 id="rb-ink-prac">出行手记</h2><span class="rb-sec__en">Practical Notes</span></div>')
    add('<p class="rb-sec__sub">天气、预订、行李与预算，出发前逐项确认。</p>')
    add('<div class="rb-prac">')
    if prac["weather"]:
        add('<article class="rb-pcard"><h3>天气穿衣</h3>' f'<p>{base._esc(prac["weather"])}</p></article>')
    if prac["packing"]:
        add('<article class="rb-pcard"><h3>行李清单</h3><ul class="rb-checks">'
            + "".join(f"<li>{base._esc(p)}</li>" for p in prac["packing"]) + "</ul></article>")
    if prac["booking"]:
        add('<article class="rb-pcard"><h3>提前预订</h3><ul class="rb-list">'
            + "".join(f"<li>{base._esc(p)}</li>" for p in prac["booking"]) + "</ul></article>")
    if prac["tips"]:
        add('<article class="rb-pcard"><h3>避坑小贴士</h3><ul class="rb-list">'
            + "".join(f"<li>{base._esc(p)}</li>" for p in prac["tips"]) + "</ul></article>")
    add('<article class="rb-pcard rb-pcard--wide"><h3>预算参考</h3>')
    if prac["budgetNote"]:
        add(f'<p class="rb-note__lead">{base._esc(prac["budgetNote"])}</p>')
    if prac["budget"]:
        add('<table class="rb-budget"><thead><tr><th>项目</th><th>说明</th><th>金额</th></tr></thead><tbody>')
        for row in prac["budget"]:
            add(f'<tr><td>{base._esc(row["item"])}</td><td>{base._esc(row["note"])}</td><td>{base._esc(row["amount"])}</td></tr>')
        add("</tbody></table>")
    else:
        add('<div class="rb-budget-empty"><p>尚未填写预算明细。</p></div>')
    add('<p class="rb-caveat">预算为估算，以实际预订为准。</p></article>')
    if d["notes"]:
        add('<article class="rb-pcard rb-pcard--wide"><h3>旅行备注</h3>'
            f'<p>{base._esc(d["notes"])}</p></article>')
    add("</div>")
    add("</section>")

    # ---- sources ----
    add('<section class="rb-sec rb-sources" aria-labelledby="rb-ink-src">')
    add('<div class="rb-sec__head"><span class="rb-sec__no">伍</span>'
        '<h2 id="rb-ink-src">信息来源与声明</h2><span class="rb-sec__en">Sources</span></div>')
    if d["sources"]:
        add('<ul class="rb-source-list">')
        for src in d["sources"]:
            if src["url"]:
                add(f'<li><a href="{base._esc(src["url"])}" target="_blank" rel="noopener noreferrer">{base._esc(src["title"])}</a></li>')
            else:
                add(f'<li>{base._esc(src["title"])}</li>')
        add("</ul>")
    else:
        add('<p class="rb-src-none">本页未附外部来源链接。</p>')
    add(f'<p class="rb-disclaimer">{base._esc(d["disclaimer"])}</p>')
    add(f'<div class="rb-colophon"><span>生成日期：{base._esc(d["generatedAt"] or "—")}</span>'
        f'<span>模板：{base._esc(name)}</span></div>')
    add("</section>")
    add(f'<footer class="rb-footer">MOVO 路书 · 可编辑 HTML · {base._esc(name)}</footer>')
    add("</main>")
    add("</body>")
    add("</html>")
    return "\n".join(out)


# ---------------------------------------------------------------------------
# rb-pop — 晴空假日
# ---------------------------------------------------------------------------

_POP_CSS = """
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;background:#fff4d8;color:#17324d;font-family:"PingFang SC","Microsoft YaHei","Noto Sans SC",sans-serif;line-height:1.7}
.rb-page{max-width:900px;margin:0 auto;padding:26px 20px 34px}
.rb-cover{position:relative;overflow:hidden;border:3px solid #17324d;border-radius:34px;padding:44px 44px 34px;background:linear-gradient(135deg,#bfe9ff 0%,#fff0b8 52%,#ffd2c4 100%);box-shadow:9px 9px 0 #17324d}
.rb-sun{position:absolute;right:-36px;top:-42px;width:210px;height:210px;border-radius:50%;background:#ffd23f;border:3px solid #17324d;opacity:.95}
.rb-sun::after{content:"";position:absolute;left:-58px;bottom:-78px;width:250px;height:170px;border-radius:50%;background:#7fe0d4;border:3px solid #17324d}
.rb-eyebrow{position:relative;display:inline-block;margin:0 0 14px;background:#17324d;color:#fff7e0;font-size:12px;letter-spacing:.24em;padding:5px 14px;border-radius:999px}
.rb-title{position:relative;margin:0;max-width:640px;font-size:clamp(34px,5.6vw,60px);line-height:1.18;font-weight:900;letter-spacing:.01em;color:#17324d}
.rb-date{position:relative;display:inline-block;margin:16px 0 0;font-size:14px;font-weight:700;color:#17324d;background:#fffdf5;border:2px solid #17324d;border-radius:999px;padding:4px 16px}
.rb-chips{position:relative;list-style:none;margin:20px 0 0;padding:0;display:flex;flex-wrap:wrap;gap:10px}
.rb-chip{display:flex;align-items:baseline;gap:8px;background:#fffdf5;border:2px solid #17324d;border-radius:14px;padding:6px 14px;font-size:13px;box-shadow:3px 3px 0 #17324d}
.rb-chip span{color:#6b7f93;font-size:12px}
.rb-chip b{font-weight:800;color:#17324d}
.rb-tags{position:relative;list-style:none;margin:16px 0 0;padding:0;display:flex;flex-wrap:wrap;gap:8px}
.rb-tag{font-size:12px;font-weight:700;color:#fff;background:#ff6b5b;border-radius:999px;padding:3px 12px}
.rb-interests{position:relative;margin:12px 0 0;font-size:13px;color:#17324d;font-weight:600}
.rb-hero{margin:0 0 22px;border:3px solid #17324d;border-radius:26px;overflow:hidden;background:#fffdf5;box-shadow:6px 6px 0 #17324d}
.rb-hero svg{display:block;width:100%;height:auto}
.rb-illus-note{margin:0;padding:8px 16px;font-size:11.5px;color:#6b7f93;border-top:2px dashed #17324d}
.rb-sec{margin-top:30px}
.rb-sec__head{display:flex;align-items:center;gap:12px;margin-bottom:8px}
.rb-sec__badge{display:inline-flex;align-items:center;justify-content:center;width:42px;height:42px;border:3px solid #17324d;border-radius:50%;font-weight:900;font-size:17px;background:#ffd23f;box-shadow:3px 3px 0 #17324d}
.rb-sec__head h2{margin:0;font-size:27px;font-weight:900;letter-spacing:.02em}
.rb-sec__en{margin-left:auto;font-size:11px;letter-spacing:.22em;color:#6b7f93;font-weight:700}
.rb-sec__sub{margin:0 0 16px;font-size:13.5px;color:#4d657b}
.rb-mapcard{background:#fffdf5;border:3px solid #17324d;border-radius:26px;padding:16px 18px 12px;box-shadow:6px 6px 0 #17324d}
.rb-route-map{display:block;width:100%;max-width:720px;height:auto;margin:0 auto}
.rb-route-map .rm-halo{fill:#fff4cc;stroke:none}
.rb-route-map .rm-dot{fill:#ff6b5b;stroke:#17324d;stroke-width:4}
.rb-route-map .rm-node--1 .rm-dot{fill:#ffd23f}
.rb-route-map .rm-node--2 .rm-dot{fill:#7fe0d4}
.rb-route-map .rm-num{fill:#fff;font-family:"PingFang SC","Microsoft YaHei",sans-serif;font-size:24px;font-weight:900}
.rb-route-map .rm-node--1 .rm-num,.rb-route-map .rm-node--2 .rm-num{fill:#17324d}
.rb-route-map .rm-city{fill:#17324d;font-family:"PingFang SC","Microsoft YaHei",sans-serif;font-size:26px;font-weight:900}
.rb-route-map .rm-days-bg{fill:#e6f6ff;stroke:#17324d;stroke-width:2}
.rb-route-map .rm-days-text{fill:#17324d;font-family:"PingFang SC","Microsoft YaHei",sans-serif;font-size:17px;font-weight:800}
.rb-route-map .rm-note{fill:#4d657b;font-family:"PingFang SC","Microsoft YaHei",sans-serif;font-size:19.5px}
.rb-route-map .rm-link{fill:none;stroke:#00a6a6;stroke-width:3.5;stroke-linecap:round;stroke-dasharray:7 8;marker-end:url(#rb-map-arrow)}
.rb-route-map .rm-arrow{fill:#00a6a6}
.rb-legend{display:flex;flex-wrap:wrap;gap:6px 18px;align-items:center;margin-top:8px;font-size:12px;color:#4d657b}
.rb-legend__dot{display:inline-block;width:10px;height:10px;border-radius:50%;background:#ff6b5b;border:2px solid #17324d;margin-right:5px;vertical-align:middle}
.rb-legend__dash{display:inline-block;width:20px;border-top:3px dashed #00a6a6;margin-right:5px;vertical-align:middle}
.rb-legend__note{margin-left:auto;color:#6b7f93}
.rb-geo-note{font-size:12px;line-height:1.65;margin:4px 0 12px;color:#4d657b;background:#e6f6ff;border-radius:12px;padding:8px 12px}
.rb-navlist{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:12px}
.rb-nav{display:flex;gap:14px;background:#fffdf5;border:2px solid #17324d;border-radius:20px;padding:14px 18px;box-shadow:4px 4px 0 #17324d}
.rb-nav__icon{font-size:22px;line-height:1.4}
.rb-nav__body{flex:1;min-width:0}
.rb-nav__route{margin:0;font-size:15.5px;font-weight:800;display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.rb-nav__route .arr{color:#ff6b5b}
.rb-nav__mode{font-size:11.5px;font-weight:700;color:#17324d;background:#7fe0d4;border:2px solid #17324d;border-radius:999px;padding:1px 10px;margin-left:4px}
.rb-nav__meta{margin:5px 0 0;font-size:12px;color:#4d657b;display:flex;flex-wrap:wrap;gap:4px 16px}
.rb-nav__tip{margin:6px 0 0;font-size:13.5px;color:#33495e}
.rb-maplink{font-size:12px;font-weight:700;color:#17324d;text-decoration:none;border-bottom:2px dotted #ff6b5b}
.rb-empty{background:#fffdf5;border:2px dashed #17324d;border-radius:20px;padding:16px 18px;font-size:13px;color:#4d657b}
.rb-days{display:flex;flex-direction:column;gap:18px}
.rb-day{display:flex;gap:18px;background:#fffdf5;border:3px solid #17324d;border-radius:26px;padding:20px 22px;box-shadow:6px 6px 0 #17324d}
.rb-day:nth-child(3n+2){box-shadow:6px 6px 0 #ffd23f}
.rb-day:nth-child(3n+3){box-shadow:6px 6px 0 #7fe0d4}
.rb-day__side{flex:0 0 70px;text-align:center}
.rb-day__big{display:inline-flex;align-items:center;justify-content:center;width:58px;height:58px;border:3px solid #17324d;border-radius:50%;background:#ffd23f;font-size:24px;font-weight:900;color:#17324d}
.rb-day:nth-child(3n+2) .rb-day__big{background:#7fe0d4}
.rb-day:nth-child(3n+3) .rb-day__big{background:#ff9f8f}
.rb-day__label{display:block;margin-top:4px;font-size:10.5px;letter-spacing:.24em;font-weight:800;color:#6b7f93}
.rb-day__main{flex:1;min-width:0}
.rb-day__main h2{margin:0;font-size:19px;font-weight:900}
.rb-day__main h3{margin:2px 0 12px;font-size:14.5px;font-weight:600;color:#4d657b}
.rb-items{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:12px}
.rb-item{display:flex;gap:12px;background:#fff;border:2px solid #17324d;border-radius:16px;padding:10px 14px}
.rb-item__time{flex:0 0 52px;font-size:12px;font-weight:800;color:#17324d;background:#e6f6ff;border-radius:999px;text-align:center;align-self:flex-start;padding:2px 0;margin-top:2px}
.rb-item__main{flex:1;min-width:0}
.rb-item__head{display:flex;flex-wrap:wrap;align-items:baseline;gap:8px}
.rb-item__title{margin:0;font-size:15.5px;font-weight:800}
.rb-kind{font-size:11px;font-weight:700;color:#17324d;background:#ffd23f;border-radius:999px;padding:1px 9px;white-space:nowrap}
.rb-item__detail{margin:4px 0 0;font-size:13.5px;color:#33495e}
.rb-daytip{margin-top:12px;padding:10px 14px;border-radius:14px;background:#e6f6ff;border:2px dashed #17324d;font-size:13px;color:#33495e}
.rb-daytip__label{display:inline-block;font-weight:800;color:#17324d;margin-right:6px}
.rb-daytip p{display:inline;margin:0}
.rb-empty-line{font-size:13px;color:#6b7f93}
.rb-prac{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
.rb-pcard{border:2px solid #17324d;border-radius:20px;padding:16px 18px;background:#fffdf5;box-shadow:4px 4px 0 #17324d}
.rb-pcard:nth-child(4n+1){background:#e6f6ff}
.rb-pcard:nth-child(4n+2){background:#fff4cc}
.rb-pcard:nth-child(4n+3){background:#ffe9e3}
.rb-pcard:nth-child(4n+4){background:#e9fbf0}
.rb-pcard--wide{grid-column:1/-1;background:#f3edff!important}
.rb-pcard h3{margin:0 0 8px;font-size:15.5px;font-weight:900}
.rb-pcard p{margin:0;font-size:13.5px;color:#33495e}
.rb-pcard ul{margin:0;padding-left:18px;font-size:13.5px;color:#33495e}
.rb-pcard li{margin:3px 0}
.rb-checks{list-style:none;padding-left:0!important}
.rb-checks li{position:relative;padding-left:20px}
.rb-checks li::before{content:"✔";position:absolute;left:0;color:#00a6a6;font-weight:900}
.rb-note__lead{margin-bottom:8px!important;color:#4d657b!important}
.rb-budget{width:100%;border-collapse:collapse;font-size:13px}
.rb-budget th{text-align:left;font-weight:800;color:#4d657b;border-bottom:2px solid #17324d;padding:6px 8px}
.rb-budget td{border-bottom:1px dashed #9fb3c4;padding:6px 8px;color:#17324d;vertical-align:top}
.rb-budget td:last-child,.rb-budget th:last-child{text-align:right;white-space:nowrap}
.rb-budget-empty{font-size:13px;color:#6b7f93}
.rb-caveat{font-size:11.5px;color:#6b7f93;margin-top:8px!important}
.rb-source-list{margin:0;padding-left:18px;font-size:12.5px;color:#4d657b}
.rb-source-list a{color:#17324d;text-decoration:underline;text-decoration-color:#ff6b5b;text-underline-offset:2px}
.rb-src-none{font-size:12.5px;color:#6b7f93}
.rb-disclaimer{margin:16px 0 0;font-size:12px;color:#4d657b;border-top:2px dashed #17324d;padding-top:12px}
.rb-colophon{display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-top:8px;font-size:11.5px;color:#6b7f93}
.rb-footer{text-align:center;font-size:11.5px;letter-spacing:.16em;color:#6b7f93;padding:26px 10px 8px;font-weight:700}
@media (max-width:720px){
  .rb-page{padding:16px 12px 26px}
  .rb-cover{padding:30px 22px 24px;border-radius:26px}
  .rb-sun{width:140px;height:140px;right:-30px;top:-34px}
  .rb-prac{grid-template-columns:1fr}
  .rb-day{flex-direction:column;gap:10px;padding:16px}
  .rb-day__side{flex:none;text-align:left;display:flex;align-items:center;gap:10px}
  .rb-day__big{width:46px;height:46px;font-size:20px}
}
@media print{body{background:#fff}.rb-page{padding:0}.rb-day,.rb-pcard{break-inside:avoid}}
"""

_POP_SUN_SVG = (
    "<svg viewBox='0 0 240 160' role='img' aria-label='晴空假日插画'>"
    "<circle cx='70' cy='62' r='38' fill='#ffd23f' stroke='#17324d' stroke-width='5'/>"
    "<path d='M0 128 Q40 100 80 128 T160 128 T240 128 V160 H0 Z' fill='#7fe0d4' stroke='#17324d' stroke-width='5'/>"
    "<path d='M0 142 Q50 120 100 142 T200 142 T260 142 V160 H0 Z' fill='#3fb8c4' stroke='#17324d' stroke-width='4'/>"
    "<path d='M148 96 L176 34 L204 96 Z' fill='#ff9f8f' stroke='#17324d' stroke-width='5' stroke-linejoin='round'/>"
    "<path d='M162 96 L176 62 L190 96 Z' fill='#fffdf5'/>"
    "</svg>"
)


def _render_pop(d: dict) -> str:
    name = d.get("templateName") or base._TEMPLATE_NAMES["rb-pop"]
    title = d["title"]
    out: list[str] = []
    add = out.append
    out.extend(_head(title, name, _POP_CSS))
    add('<body class="rb-theme-pop">')
    add('<main class="rb-page">')

    # ---- cover ----
    add('<header class="rb-cover">')
    add('<span class="rb-sun" aria-hidden="true"></span>')
    add('<p class="rb-eyebrow">HOLIDAY MODE · 晴空假日</p>')
    add(f'<h1 class="rb-title">{base._esc(title)}</h1>')
    if d["dateRange"]:
        add(f'<p class="rb-date">📅 {base._esc(d["dateRange"])}</p>')
    if d["chips"]:
        add('<ul class="rb-chips">' + "".join(
            f'<li class="rb-chip"><span>{base._esc(c["label"])}</span><b>{base._esc(c["value"])}</b></li>'
            for c in d["chips"]
        ) + "</ul>")
    if d["tags"]:
        add('<ul class="rb-tags">' + "".join(f'<li class="rb-tag">#{base._esc(t)}</li>' for t in d["tags"]) + "</ul>")
    if d["interests"]:
        add(f'<p class="rb-interests">想体验：{base._esc(" · ".join(d["interests"]))}</p>')
    add("</header>")
    add(f'<figure class="rb-hero">{_POP_SUN_SVG}<figcaption class="rb-illus-note">主视觉插画 · 非实景照片</figcaption></figure>')

    # ---- route ----
    add('<section class="rb-sec rb-route-sec" aria-labelledby="rb-pop-route">')
    add('<div class="rb-sec__head"><span class="rb-sec__badge" aria-hidden="true">1</span>'
        '<h2 id="rb-pop-route">一路向前</h2><span class="rb-sec__en">THE ROUTE</span></div>')
    add('<p class="rb-sec__sub">把几座城连成一条不用赶路的线。</p>')
    add('<div class="rb-mapcard">')
    add(base._route_svg(d["route"], d.get("geo")))
    add('<div class="rb-legend"><span><i class="rb-legend__dot" aria-hidden="true"></i>停留点</span>'
        '<span><i class="rb-legend__dash" aria-hidden="true"></i>建议路线</span>'
        f'<span class="rb-legend__note">{base._esc(d["mapNote"])}</span></div>')
    add("</div>")
    add("</section>")

    # ---- navigation ----
    add('<section class="rb-sec rb-nav-sec" aria-labelledby="rb-pop-nav">')
    add('<div class="rb-sec__head"><span class="rb-sec__badge" aria-hidden="true">2</span>'
        '<h2 id="rb-pop-nav">怎么去呀</h2><span class="rb-sec__en">GETTING AROUND</span></div>')
    add('<p class="rb-sec__sub">城际交通与市内移动，出发前再确认一次。</p>')
    if d.get("geo"):
        add('<p class="rb-geo-note">🧭 里程与时长由 OSRM 驾车路线估算（© OpenStreetMap contributors）；实时路况、班次与导航请以高德 / 百度地图为准。</p>')
    if d["navigation"]:
        add('<ol class="rb-navlist">')
        for nav in d["navigation"]:
            icon = base._mode_icon(nav["mode"])
            add('<li class="rb-nav">')
            add(f'<span class="rb-nav__icon" aria-hidden="true">{icon}</span>')
            add('<div class="rb-nav__body">')
            add(f'<p class="rb-nav__route"><span>{base._esc(nav["from"])}</span>'
                f'<span class="arr" aria-hidden="true">→</span><span>{base._esc(nav["to"])}</span>'
                f'<span class="rb-nav__mode">{icon} {base._esc(nav["mode"])}</span></p>')
            meta = []
            if nav["duration"]:
                meta.append(f'<span>⏱ {base._esc(nav["duration"])}</span>')
            if nav["distance"]:
                meta.append(f'<span>📏 {base._esc(nav["distance"])}</span>')
            if nav.get("geo"):
                meta.append('<span>🧭 OSRM 实测</span>')
            if meta:
                add('<p class="rb-nav__meta">' + "".join(meta) + "</p>")
            if nav["tip"]:
                add(f'<p class="rb-nav__tip">{base._esc(nav["tip"])}</p>')
            keyword = nav["to"] or nav["from"]
            href = base._amap_url(keyword)
            if href:
                add(f'<p class="rb-nav__meta"><a class="rb-maplink" href="{base._esc(href)}" '
                    f'target="_blank" rel="noopener noreferrer">📍 在地图中查看 {base._esc(keyword)}</a></p>')
            add("</div></li>")
        add("</ol>")
    else:
        add('<div class="rb-empty"><p>城际交通与市内导航请在出发前用高德 / 百度地图复核。</p>')
        href = base._amap_url(d["destination"])
        if href:
            add(f'<p><a class="rb-maplink" href="{base._esc(href)}" target="_blank" rel="noopener noreferrer">'
                f'📍 在地图中查看 {base._esc(d["destination"])}</a></p>')
        add("</div>")
    add("</section>")

    # ---- days ----
    add('<section class="rb-sec rb-days-sec" aria-labelledby="rb-pop-days">')
    add('<div class="rb-sec__head"><span class="rb-sec__badge" aria-hidden="true">3</span>'
        '<h2 id="rb-pop-days">每天玩什么</h2><span class="rb-sec__en">DAY BY DAY</span></div>')
    add('<p class="rb-sec__sub">一天一张小卡片，轻松照着走。</p>')
    if d["tripDays"]:
        add('<div class="rb-days">')
        for day in d["tripDays"]:
            day_no = day["day"]
            parts = [f"第 {day_no} 天"]
            if day["date"]:
                parts.append(day["date"])
            if day["city"]:
                parts.append(day["city"])
            add(f'<section class="rb-day" id="day-{day_no}">')
            add(f'<div class="rb-day__side" aria-hidden="true"><span class="rb-day__big">{day_no:02d}</span>'
                '<span class="rb-day__label">DAY</span></div>')
            add('<div class="rb-day__main">')
            add(f'<h2>{base._esc(" · ".join(parts))}</h2>')
            if day["theme"]:
                add(f'<h3>{base._esc(day["theme"])}</h3>')
            if day["items"]:
                add('<ol class="rb-items">')
                for item in day["items"]:
                    icon, label = base._KINDS[item["kind"]]
                    add(f'<li class="rb-item k-{item["kind"]}">')
                    add(f'<span class="rb-item__time">{base._esc(item["time"] or "—")}</span>')
                    add('<div class="rb-item__main"><div class="rb-item__head">'
                        f'<h4 class="rb-item__title">{base._esc(item["title"])}</h4>'
                        f'<span class="rb-kind">{icon} {label}</span></div>')
                    if item["detail"]:
                        add(f'<p class="rb-item__detail">{base._esc(item["detail"])}</p>')
                    add(base._media_figure(item))
                    add("</div></li>")
                add("</ol>")
            else:
                add('<p class="rb-empty-line">这一天暂无具体安排。</p>')
            if day["tip"]:
                add('<div class="rb-daytip"><span class="rb-daytip__label">小贴士</span>'
                    f'<p>{base._esc(day["tip"])}</p></div>')
            add("</div></section>")
        add("</div>")
    else:
        add('<div class="rb-empty"><p>行程尚未生成，可以先补充每天的城市与安排。</p></div>')
    add("</section>")

    # ---- practical ----
    prac = d["practical"]
    add('<section class="rb-sec rb-practical-sec" aria-labelledby="rb-pop-prac">')
    add('<div class="rb-sec__head"><span class="rb-sec__badge" aria-hidden="true">4</span>'
        '<h2 id="rb-pop-prac">出发前准备</h2><span class="rb-sec__en">PACKING &amp; TIPS</span></div>')
    add('<p class="rb-sec__sub">天气、预订、行李与预算，出发前逐项打勾。</p>')
    add('<div class="rb-prac">')
    if prac["weather"]:
        add('<article class="rb-pcard"><h3>☀️ 天气穿衣</h3>' f'<p>{base._esc(prac["weather"])}</p></article>')
    if prac["packing"]:
        add('<article class="rb-pcard"><h3>🎒 行李清单</h3><ul class="rb-checks">'
            + "".join(f"<li>{base._esc(p)}</li>" for p in prac["packing"]) + "</ul></article>")
    if prac["booking"]:
        add('<article class="rb-pcard"><h3>🎫 提前预订</h3><ul class="rb-list">'
            + "".join(f"<li>{base._esc(p)}</li>" for p in prac["booking"]) + "</ul></article>")
    if prac["tips"]:
        add('<article class="rb-pcard"><h3>💡 避坑小贴士</h3><ul class="rb-list">'
            + "".join(f"<li>{base._esc(p)}</li>" for p in prac["tips"]) + "</ul></article>")
    add('<article class="rb-pcard rb-pcard--wide"><h3>💰 预算参考</h3>')
    if prac["budgetNote"]:
        add(f'<p class="rb-note__lead">{base._esc(prac["budgetNote"])}</p>')
    if prac["budget"]:
        add('<table class="rb-budget"><thead><tr><th>项目</th><th>说明</th><th>金额</th></tr></thead><tbody>')
        for row in prac["budget"]:
            add(f'<tr><td>{base._esc(row["item"])}</td><td>{base._esc(row["note"])}</td><td>{base._esc(row["amount"])}</td></tr>')
        add("</tbody></table>")
    else:
        add('<div class="rb-budget-empty"><p>尚未填写预算明细。</p></div>')
    add('<p class="rb-caveat">预算为估算，以实际预订为准。</p></article>')
    if d["notes"]:
        add('<article class="rb-pcard rb-pcard--wide"><h3>📝 旅行备注</h3>'
            f'<p>{base._esc(d["notes"])}</p></article>')
    add("</div>")
    add("</section>")

    # ---- sources ----
    add('<section class="rb-sec rb-sources" aria-labelledby="rb-pop-src">')
    add('<div class="rb-sec__head"><span class="rb-sec__badge" aria-hidden="true">5</span>'
        '<h2 id="rb-pop-src">信息来源</h2><span class="rb-sec__en">SOURCES</span></div>')
    if d["sources"]:
        add('<ul class="rb-source-list">')
        for src in d["sources"]:
            if src["url"]:
                add(f'<li><a href="{base._esc(src["url"])}" target="_blank" rel="noopener noreferrer">{base._esc(src["title"])}</a></li>')
            else:
                add(f'<li>{base._esc(src["title"])}</li>')
        add("</ul>")
    else:
        add('<p class="rb-src-none">本页未附外部来源链接。</p>')
    add(f'<p class="rb-disclaimer">{base._esc(d["disclaimer"])}</p>')
    add(f'<div class="rb-colophon"><span>生成日期：{base._esc(d["generatedAt"] or "—")}</span>'
        f'<span>模板：{base._esc(name)}</span></div>')
    add("</section>")
    add(f'<footer class="rb-footer">MOVO 路书 · 可编辑 HTML · {base._esc(name)}</footer>')
    add("</main>")
    add("</body>")
    add("</html>")
    return "\n".join(out)


__all__ = ["_render_ink", "_render_pop"]
