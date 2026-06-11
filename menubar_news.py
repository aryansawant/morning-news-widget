#!/usr/bin/env python3
"""Morning News — macOS menu bar popup widget (NSPopover + WKWebView)."""

import json
import os
import queue
import subprocess
import threading
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.error import URLError
from urllib.request import Request, urlopen

import AppKit
import WebKit
import objc
from Foundation import NSObject, NSTimer, NSURL

BASE_DIR   = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")

CATEGORY_COLORS = {
    "Politics": {"accent": "#FFE600", "badge_bg": "#FFE600", "badge_fg": "#111", "strip": "#FFE600"},
    "AI":       {"accent": "#5BB8F5", "badge_bg": "#5BB8F5", "badge_fg": "#fff",    "strip": "#5BB8F5"},
    "Music":    {"accent": "#FF2E63", "badge_bg": "#FF2E63", "badge_fg": "#fff",   "strip": "#FF2E63"},
    "India":    {"accent": "#FF8C00", "badge_bg": "#FF8C00", "badge_fg": "#111",   "strip": "#FF8C00"},
}
CATEGORY_EMOJI = {"Politics": "🇺🇸", "AI": "🤖", "Music": "🎵", "India": "🇮🇳"}

POPUP_W, POPUP_H = 490, 400

# ──────────────────────────────────────────────────────────────────────────────
#  RSS helpers
# ──────────────────────────────────────────────────────────────────────────────

def load_config():
    with open(CONFIG_PATH) as f:
        return json.load(f)


def fetch_feed(feed, limit):
    headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) NewsWidget/1.0"}
    try:
        req = Request(feed["url"], headers=headers)
        with urlopen(req, timeout=10) as resp:
            data = resp.read()
        root = ET.fromstring(data)
        ns   = {"atom": "http://www.w3.org/2005/Atom"}
        items = []
        for item in root.findall(".//item")[:limit]:
            title = (item.findtext("title") or "").strip()
            link  = (item.findtext("link")  or "").strip()
            desc  = (item.findtext("description") or "").strip()
            pub   = item.findtext("pubDate") or ""
            if title and link:
                items.append({"title": title, "link": link, "desc": desc, "pub": pub})
        if not items:
            for e in root.findall("atom:entry", ns)[:limit]:
                title   = (e.findtext("atom:title", namespaces=ns) or "").strip()
                link_el = e.find("atom:link", ns)
                link    = (link_el.get("href") if link_el is not None else "") or ""
                desc    = (e.findtext("atom:summary", namespaces=ns) or "").strip()
                pub     = e.findtext("atom:updated", namespaces=ns) or ""
                if title and link:
                    items.append({"title": title, "link": link, "desc": desc, "pub": pub})
        return items
    except Exception:
        return []


def relative_time(pub_str):
    if not pub_str:
        return ""
    try:
        pub_dt = parsedate_to_datetime(pub_str)
        diff   = datetime.now(timezone.utc) - pub_dt
        mins   = int(diff.total_seconds() / 60)
        if mins < 60:
            return f"{mins}m ago"
        h = mins // 60
        return f"{h}h ago" if h < 24 else f"{h // 24}d ago"
    except Exception:
        return ""


def strip_html(text):
    import re
    text = re.sub(r"<[^>]+>", "", text)
    for esc, ch in [("&amp;","&"),("&lt;","<"),("&gt;",">"),("&quot;",'"'),("&#39;","'"),("&nbsp;"," ")]:
        text = text.replace(esc, ch)
    return text[:180].strip()

# ──────────────────────────────────────────────────────────────────────────────
#  HTML generators
# ──────────────────────────────────────────────────────────────────────────────

_BASE_CSS = """
* { box-sizing: border-box; margin: 0; padding: 0; }
:root {
  --yellow: #FFE600;
  --black:  #111111;
  --white:  #FFFFFF;
  --off-white: #F5F4EF;
  --muted:  #666666;
}
html, body { height: 100%; overflow: hidden; }
body {
  background: var(--off-white);
  color: var(--black);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  font-size: 13px;
  display: flex;
  flex-direction: column;
  user-select: none;
}

/* ── top header bar ── */
.header {
  background: var(--yellow);
  padding: 12px 14px 0;
  border-bottom: 3px solid var(--black);
  flex-shrink: 0;
}
.header-row {
  display: flex; justify-content: space-between; align-items: center;
  margin-bottom: 10px;
}
.header h1 { color: var(--black); font-size: 16px; font-weight: 900; letter-spacing: -.3px; }
.header .meta { color: rgba(0,0,0,.5); font-size: 10px; margin-top: 2px; }
.refresh-btn {
  background: var(--black); border: none; border-radius: 0;
  color: var(--yellow); cursor: pointer; font-size: 10px; font-weight: 900;
  letter-spacing: .06em; padding: 5px 11px; text-transform: uppercase;
  transition: all .12s;
}
.refresh-btn:hover { background: #333; }

/* ── section tabs ── */
.tabs { display: flex; gap: 0; }
.tab {
  background: transparent;
  border: none; border-bottom: 3px solid transparent;
  color: rgba(0,0,0,.45);
  cursor: pointer; flex: 1;
  font-size: 10px; font-weight: 800;
  letter-spacing: .06em; padding: 8px 4px;
  text-transform: uppercase; transition: all .15s;
}
.tab:hover { color: rgba(0,0,0,.8); }
.tab.active { color: var(--black); border-bottom-color: var(--black); }

/* ── card stage ── */
.stage {
  flex: 1; display: flex; flex-direction: column;
  padding: 14px 14px 8px; overflow: hidden;
  position: relative;
}

/* ── the card ── */
.card-wrap {
  flex: 1; position: relative;
}
.card {
  position: absolute; inset: 0;
  background: var(--white);
  border: 2.5px solid var(--black);
  box-shadow: 4px 4px 0 var(--black);
  display: flex; flex-direction: column;
  padding: 0; overflow: hidden;
  transition: opacity .18s, transform .18s;
}
.card.fade-out { opacity: 0; transform: scale(.97); }

/* accent strip top of card */
.card-strip { height: 5px; background: var(--c-accent,var(--yellow)); flex-shrink: 0; }

.card-body { flex: 1; padding: 14px 16px; overflow-y: auto; display: flex; flex-direction: column; gap: 10px; }
::-webkit-scrollbar { width: 3px; }
::-webkit-scrollbar-thumb { background: #ccc; }

.card-meta { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
.badge {
  background: var(--c-badge-bg,#111); color: var(--c-badge-fg,#fff);
  border: 1.5px solid var(--black);
  font-size: 9px; font-weight: 800; letter-spacing: .07em;
  padding: 3px 9px; text-transform: uppercase;
}
.time-tag { color: var(--muted); font-size: 10px; margin-left: auto; }
.new-tag {
  background: var(--yellow); color: var(--black);
  border: 1.5px solid var(--black);
  font-size: 9px; font-weight: 900; letter-spacing: .09em;
  padding: 2px 7px; text-transform: uppercase;
  animation: blink 1.3s step-start infinite;
}
@keyframes blink { 0%,100%{opacity:1} 50%{opacity:.3} }

.card-headline {
  font-size: 18px; font-weight: 900; line-height: 1.3;
  color: var(--black); letter-spacing: -.2px;
}
.card-desc {
  font-size: 12.5px; line-height: 1.6; color: #444;
}
.read-btn {
  display: inline-block; margin-top: auto;
  background: var(--black); color: var(--yellow);
  border: 2px solid var(--black);
  font-size: 11px; font-weight: 800;
  letter-spacing: .05em; padding: 9px 16px;
  text-decoration: none; text-transform: uppercase;
  transition: all .12s; align-self: flex-start;
}
.read-btn:hover { background: var(--c-accent,var(--yellow)); color: var(--black); }

/* ── nav bar ── */
.nav {
  display: flex; align-items: center; gap: 0;
  flex-shrink: 0; background: var(--white);
  border: 2px solid var(--black);
  margin-top: 8px;
}
.nav-btn {
  background: var(--black); color: var(--white);
  border: none; cursor: pointer;
  font-size: 18px; font-weight: 700;
  padding: 10px 18px; transition: all .12s;
  flex-shrink: 0;
}
.nav-btn:hover { background: var(--yellow); color: var(--black); }
.nav-btn:disabled { background: #888; cursor: not-allowed; }
.nav-strip {
  width: 6px; background: var(--yellow); flex-shrink: 0;
  border-left: 2px solid var(--black); border-right: 2px solid var(--black);
}
.nav-center {
  flex: 1; text-align: center;
}
.nav-count { font-size: 13px; font-weight: 900; }
.nav-cat { font-size: 9px; font-weight: 700; letter-spacing: .1em;
           text-transform: uppercase; color: var(--muted); margin-top: 1px; }

/* ── loading / empty ── */
.center-fill {
  flex: 1; display: flex; flex-direction: column;
  justify-content: center; align-items: center; gap: 16px; padding: 20px;
}
.dots { display: flex; gap: 8px; }
.dot {
  width: 12px; height: 12px;
  animation: stamp .85s ease-in-out infinite;
}
@keyframes stamp {
  0%,100% { transform: scaleY(1); opacity:.4; }
  50%      { transform: scaleY(1.6) translateY(-3px); opacity:1; }
}
.center-label { font-size: 10px; font-weight: 800; letter-spacing: .12em;
                text-transform: uppercase; color: #aaa; }
"""

def _shell_html(body_content, title="📰 Morning News", show_refresh=False):
    refresh = '<button class="refresh-btn" onclick="window.location=\'news-widget://refresh\'">↺ Refresh</button>' if show_refresh else ""
    return f"""<!DOCTYPE html><html><head><meta charset="UTF-8">
<style>{_BASE_CSS}</style></head><body>
<div class="header">
  <div class="header-row">
    <div><h1>{title}</h1></div>
    {refresh}
  </div>
</div>
{body_content}
</body></html>"""


def loading_html():
    dots = "".join(
        f'<div class="dot" style="background:{c};border:2px solid #111;animation-delay:{i*.15:.2f}s"></div>'
        for i, c in enumerate(["#FFE600","#111111","#FF2E63","#FF8C00"])
    )
    body = f"""
<div class="center-fill">
  <div class="dots">{dots}</div>
  <div class="center-label">Loading stories</div>
</div>"""
    return _shell_html(body)


def error_html():
    body = """<div class="center-fill" style="text-align:center;color:#666;font-size:14px;line-height:1.8">
  😵 Couldn't fetch news.<br>Check your internet connection.
</div>"""
    return _shell_html(body, show_refresh=True)


def build_html(categories_data):
    import json as _json
    now_str   = datetime.now().strftime("%-I:%M %p")
    today_str = datetime.now().strftime("%a, %b %-d")
    total     = sum(len(h) for src in categories_data.values() for h in src.values())

    # Build flat article list + tab metadata for JS
    articles = []
    tabs_meta = []  # [{cat, emoji, color, badge_bg, badge_fg, count}]

    for cat, sources in categories_data.items():
        colors  = CATEGORY_COLORS.get(cat, {"accent":"#999","badge_bg":"#999","badge_fg":"#fff","strip":"#999"})
        emoji   = CATEGORY_EMOJI.get(cat, "•")
        cat_count = 0
        for src_name, items in sources.items():
            for item in items:
                rel  = relative_time(item.get("pub", ""))
                desc = strip_html(item.get("desc", ""))
                is_new = False
                try:
                    mins = int((datetime.now(timezone.utc) - parsedate_to_datetime(item["pub"])).total_seconds() / 60)
                    is_new = mins < 90
                except Exception:
                    pass
                articles.append({
                    "title":    item["title"],
                    "link":     item["link"],
                    "desc":     desc,
                    "source":   src_name,
                    "time":     rel,
                    "cat":      cat,
                    "emoji":    emoji,
                    "isNew":    is_new,
                    "accent":   colors["accent"],
                    "badgeBg":  colors["badge_bg"],
                    "badgeFg":  colors["badge_fg"],
                })
                cat_count += 1
        tabs_meta.append({"cat": cat, "emoji": emoji, "color": colors["accent"],
                          "badgeBg": colors["badge_bg"], "badgeFg": colors["badge_fg"],
                          "count": cat_count})

    articles_json = _json.dumps(articles, ensure_ascii=False)
    tabs_json     = _json.dumps(tabs_meta, ensure_ascii=False)

    # Build tab HTML (static, JS will mark active)
    first = tabs_meta[0] if tabs_meta else None
    tab_html = ""
    for i, tm in enumerate(tabs_meta):
        active = "active" if i == 0 else ""
        tab_html += (f'<button class="tab {active}" style="--tab-color:{tm["color"]}" '
                     f'onclick="setFilter(\'{tm["cat"]}\',this)">'
                     f'{tm["emoji"]} {tm["cat"]}</button>')

    body = f"""
<div class="tabs">{tab_html}</div>
</div><!-- close .header -->
<div class="stage">
  <div class="card-wrap">
    <div class="card" id="card">
      <div class="card-strip" id="card-strip"></div>
      <div class="card-body" id="card-body"></div>
    </div>
  </div>
  <div class="nav">
    <button class="nav-btn" id="btn-prev" onclick="navigate(-1)">&#8592;</button>
    <div class="nav-strip"></div>
    <div class="nav-center">
      <div class="nav-count" id="nav-count">— / —</div>
      <div class="nav-cat"  id="nav-cat"></div>
    </div>
    <div class="nav-strip"></div>
    <button class="nav-btn" id="btn-next" onclick="navigate(1)">&#8594;</button>
  </div>
</div>
<script>
const ARTICLES = {articles_json};
let idx    = 0;
let filter = ARTICLES.length ? ARTICLES[0].cat : null;

function filtered() {{
  return filter ? ARTICLES.filter(a => a.cat === filter) : ARTICLES;
}}

function showCard(i, dir) {{
  const list = filtered();
  if (!list.length) return;
  idx = Math.max(0, Math.min(i, list.length - 1));
  const a = list[idx];
  const card = document.getElementById('card');

  // fade out
  card.classList.add('fade-out');
  setTimeout(() => {{
    // update content
    document.getElementById('card-strip').style.background = a.accent;
    const newTag  = a.isNew ? '<span class="new-tag">⚡ NEW</span>' : '';
    const timeTag = a.time  ? `<span class="time-tag">${{a.time}}</span>` : '';
    document.getElementById('card-body').innerHTML = `
      <div class="card-meta">
        <span class="badge" style="background:${{a.badgeBg}};color:${{a.badgeFg}}">${{a.source}}</span>
        ${{newTag}}${{timeTag}}
      </div>
      <div class="card-headline">${{esc(a.title)}}</div>
      ${{a.desc ? `<div class="card-desc">${{esc(a.desc)}}</div>` : ''}}
      <a class="read-btn" href="${{a.link}}" style="--c-accent:${{a.accent}}">Read full story &#8594;</a>
    `;
    document.getElementById('card').style.setProperty('--c-accent', a.accent);

    // update nav
    document.getElementById('nav-count').textContent = `${{idx+1}} / ${{list.length}}`;
    document.getElementById('nav-cat').textContent   = a.cat;
    document.getElementById('btn-prev').disabled = idx === 0;
    document.getElementById('btn-next').disabled = idx === list.length - 1;

    // fade in
    card.classList.remove('fade-out');
  }}, 180);
}}

function navigate(dir) {{
  showCard(idx + dir, dir);
}}

function setFilter(cat, btn) {{
  filter = cat;
  idx = 0;
  document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
  btn.classList.add('active');
  showCard(0, 1);
}}

function esc(s) {{
  return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}}

document.addEventListener('keydown', e => {{
  if (e.key === 'ArrowRight') navigate(1);
  if (e.key === 'ArrowLeft')  navigate(-1);
}});

// init
showCard(0, 1);
</script>"""

    # Header is opened but NOT closed — body closes it after tabs
    header = f"""
<div class="header">
  <div class="header-row">
    <div>
      <h1>📰 Morning News</h1>
      <div class="meta">{today_str} &nbsp;·&nbsp; {total} stories &nbsp;·&nbsp; {now_str}</div>
    </div>
    <button class="refresh-btn" onclick="window.location='news-widget://refresh'">↺ Refresh</button>
  </div>"""

    return f"""<!DOCTYPE html><html><head><meta charset="UTF-8">
<style>{_BASE_CSS}</style></head><body>
{header}
{body}
</body></html>"""

# ──────────────────────────────────────────────────────────────────────────────
#  Navigation delegate — intercepts link clicks to open in system browser
# ──────────────────────────────────────────────────────────────────────────────

class NavDelegate(NSObject):
    _app_ref = None   # set after init so we can call refresh

    def webView_decidePolicyForNavigationAction_decisionHandler_(
        self, web_view, action, handler
    ):
        url = action.request().URL()
        scheme = url.scheme() if url else ""

        if action.navigationType() == WebKit.WKNavigationTypeLinkActivated:
            if scheme in ("http", "https"):
                AppKit.NSWorkspace.sharedWorkspace().openURL_(url)
            elif scheme == "news-widget" and url.host() == "refresh":
                if self._app_ref:
                    self._app_ref.start_fetch()
            handler(WebKit.WKNavigationActionPolicyCancel)
        else:
            handler(WebKit.WKNavigationActionPolicyAllow)

# ──────────────────────────────────────────────────────────────────────────────
#  App delegate
# ──────────────────────────────────────────────────────────────────────────────

class AppDelegate(NSObject):
    def init(self):
        self = objc.super(AppDelegate, self).init()
        if self is None:
            return None
        self._queue       = queue.Queue()
        self._fetching    = False
        self._status_item = None
        self._popover     = None
        self._web_view    = None
        self._nav_del     = None
        self._poll_timer  = None
        return self

    def applicationDidFinishLaunching_(self, notification):
        AppKit.NSApp.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)

        # ── Status bar item ──────────────────────────────────────────────────
        self._status_item = AppKit.NSStatusBar.systemStatusBar().statusItemWithLength_(
            AppKit.NSVariableStatusItemLength
        )
        btn = self._status_item.button()
        btn.setTitle_("📰")
        btn.setAction_("togglePopover:")
        btn.setTarget_(self)

        # ── WKWebView ────────────────────────────────────────────────────────
        wk_cfg = WebKit.WKWebViewConfiguration.alloc().init()
        frame  = AppKit.NSMakeRect(0, 0, POPUP_W, POPUP_H)
        self._web_view = WebKit.WKWebView.alloc().initWithFrame_configuration_(frame, wk_cfg)
        self._web_view.setAutoresizingMask_(
            AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable
        )

        self._nav_del = NavDelegate.alloc().init()
        self._nav_del._app_ref = self
        self._web_view.setNavigationDelegate_(self._nav_del)

        # ── NSViewController + NSPopover ─────────────────────────────────────
        vc = AppKit.NSViewController.alloc().init()
        vc.setView_(self._web_view)

        self._popover = AppKit.NSPopover.alloc().init()
        self._popover.setContentSize_(AppKit.NSMakeSize(POPUP_W, POPUP_H))
        self._popover.setBehavior_(AppKit.NSPopoverBehaviorTransient)
        self._popover.setAppearance_(AppKit.NSAppearance.appearanceNamed_(AppKit.NSAppearanceNameVibrantDark))
        self._popover.setContentViewController_(vc)

        # ── Poll timer (main-thread safe queue drain) ────────────────────────
        self._poll_timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            0.3, self, "pollQueue:", None, True
        )

        # ── Initial load ─────────────────────────────────────────────────────
        self._web_view.loadHTMLString_baseURL_(loading_html(), None)
        self.start_fetch()

    # ── Popover toggle ───────────────────────────────────────────────────────

    def togglePopover_(self, sender):
        if self._popover.isShown():
            self._popover.performClose_(sender)
        else:
            AppKit.NSApp.activateIgnoringOtherApps_(True)
            btn = self._status_item.button()
            self._popover.showRelativeToRect_ofView_preferredEdge_(
                btn.bounds(), btn, AppKit.NSRectEdgeMinY
            )

    # ── Fetch pipeline ───────────────────────────────────────────────────────

    @objc.python_method
    def start_fetch(self):
        if self._fetching:
            return
        self._fetching = True
        self._web_view.loadHTMLString_baseURL_(loading_html(), None)
        threading.Thread(target=self._fetch_worker, daemon=True).start()

    @objc.python_method
    def _fetch_worker(self):
        config = load_config()
        cats   = {}
        for feed in config["feeds"]:
            cat   = feed.get("category", "General")
            items = fetch_feed(feed, config.get("headlines_per_feed", 5))
            if items:
                cats.setdefault(cat, {})[feed["name"]] = items
        self._queue.put(cats if cats else None)

    def pollQueue_(self, _timer):
        try:
            result = self._queue.get_nowait()
        except queue.Empty:
            return
        self._fetching = False
        html = build_html(result) if result else error_html()
        self._web_view.loadHTMLString_baseURL_(html, None)
        if result:
            total = sum(len(h) for src in result.values() for h in src.values())
            self._notify(f"{total} headlines ready", "Click 📰 in your menu bar")

    # ── Notification ─────────────────────────────────────────────────────────

    @objc.python_method
    def _notify(self, title, message):
        try:
            subprocess.run(
                ["/opt/homebrew/bin/terminal-notifier",
                 "-title", title, "-message", message, "-sound", "default"],
                check=False, timeout=5,
            )
        except Exception:
            pass


# ──────────────────────────────────────────────────────────────────────────────

def main():
    app      = AppKit.NSApplication.sharedApplication()
    delegate = AppDelegate.alloc().init()
    app.setDelegate_(delegate)
    app.run()


if __name__ == "__main__":
    main()
