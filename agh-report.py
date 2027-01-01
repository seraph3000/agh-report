#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# =====================================================================
# agh-report - Hourly static reports for AdGuard Home
#
# Copyright (c) 2026 Seraph3000
# https://github.com/seraph3000/agh-report
# =====================================================================
"""agh-report: AdGuard Home のクエリログを毎時集計して、静的なHTMLを作る(AWStatsと同じ考え方)。

  agh-report.py             前回の続きだけ読んで集計に足し、変わったページを作る(毎時、timerから)
  agh-report.py --rebuild   ページを全部作り直す(ログは続きだけ読む)
  agh-report.py --serve     できたページを配る([web] の listen と port)
  agh-report.py --config F  設定ファイルを指定する

  index.html       今月(入口)
  2026.html        年 → 月
  2026-12.html     月 → 日(カレンダー)
  2026-12-29.html  日 → 時間

- 設定は agh-report.conf、画面の言葉は lang/、相手の呼び名は labels/。このファイルには書かない
- 集計するのは、このスクリプトが動いた時だけ。ページを開いても何も走らない
- どこまで読んだかは state.json に残す。読み終えた行は二度と読まない
- 元のログは読むだけ。AdGuard Homeの設定にも触らない
- ページに載せるのは全体の合計と、止めた相手だけ。誰がどこを見たか、通した先の名前は載せない
- 記録は元のドメイン名のまま。呼び名に変えるのは表示の時だけ

Python 3.6 以降。追加のライブラリは使わない
"""
import calendar
import configparser
import hashlib
import html
import json
import os
import re
import sys
import time
from collections import Counter
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
VERSION = 10                # 見た目や集計のしかたを変えたら上げる(全ページが作り直される)
STORE_VERSION = 4           # 記録の形。変えると、残っているログを頭から数え直す
OTHER = ""                  # 名前を出さない相手(「そのほか全部」にまとめる)


# ---------------------------------------------------------------- 設定
DEFAULTS = {
    "adguard": {"log_dir": "/opt/AdGuardHome/data"},
    "report": {"lang": "en", "title": "", "timezone": "", "week_start": "sunday", "top": "8", "goal": "0", "goal_reset": "no"},
    "labels": {"files": "extra.json, companiesdb.json", "unknown": "domain"},
    "paths": {"store": "/var/lib/agh-report", "web": "/srv/agh-report"},
    "web": {"listen": "127.0.0.1", "port": "8081"},
}


def stop(msg):
    sys.exit("agh-report: " + msg)


def find_config():
    if "--config" in sys.argv[1:]:
        i = sys.argv.index("--config") + 1
        if i >= len(sys.argv):
            stop("--config needs a file name")
        return sys.argv[i]
    if os.environ.get("AGH_REPORT_CONF"):
        return os.environ["AGH_REPORT_CONF"]
    for p in ("/etc/agh-report/agh-report.conf", os.path.join(HERE, "agh-report.conf")):
        if os.path.exists(p):
            return p
    return None


class Config(object):
    def __init__(self, path):
        cp = configparser.ConfigParser(interpolation=None)
        cp.read_dict(DEFAULTS)
        if path:
            try:
                with open(path, encoding="utf-8-sig") as f:
                    cp.read_file(f)
            except (OSError, UnicodeDecodeError, configparser.Error) as e:
                stop("cannot read the config: {}".format(e))
        for sec in cp.sections():           # 書き間違いは黙って無視しない
            for key in cp[sec]:
                if key not in DEFAULTS.get(sec, {}):
                    stop("unknown setting in {}: [{}] {}".format(path, sec, key))
        self.dirs = ([os.path.dirname(os.path.abspath(path))] if path else []) + [HERE]
        self.log_dir, self.store, self.web = cp["adguard"]["log_dir"], cp["paths"]["store"], cp["paths"]["web"]
        r = cp["report"]
        self.lang, self.title, self.timezone = r["lang"], r["title"], r["timezone"]
        self.monday = self.choice(r, "week_start", ("sunday", "monday")) == "monday"
        self.top, self.goal = self.number(r, "top", 1), self.number(r, "goal", 0)
        self.reset = self.choice(r, "goal_reset", ("yes", "no")) == "yes"
        self.label_files = [x.strip() for x in cp["labels"]["files"].split(",") if x.strip()]
        self.unknown = self.choice(cp["labels"], "unknown", ("domain", "hide"))
        self.listen, self.port = cp["web"]["listen"], self.number(cp["web"], "port", 1)

    @staticmethod
    def choice(sec, key, ok):
        v = sec[key].strip().lower()
        if v not in ok:
            stop("{} must be one of: {}".format(key, ", ".join(ok)))
        return v

    @staticmethod
    def number(sec, key, low):
        try:
            v = int(sec[key])
        except ValueError:
            v = low - 1
        if v < low:
            stop("{} must be a number, {} or more".format(key, low))
        return v

    def find(self, folder, name):
        """設定ファイルの隣を先に探し、なければプログラムの隣を使う"""
        for d in self.dirs:
            p = os.path.join(d, folder, name)
            if os.path.exists(p):
                return p
        stop("{}/{} not found in: {}".format(folder, name, ", ".join(self.dirs)))


def read_json(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        stop("cannot read {}: {}".format(path, e))


# ---------------------------------------------------------------- 言葉
class Lang(object):
    """lang/xx.json。"extends" があれば、足りない言葉はそちらから取る(最後は en)"""

    def __init__(self, conf):
        self.text, name, seen = {}, conf.lang, []
        while name and name not in seen:
            seen.append(name)
            j = read_json(conf.find("lang", name + ".json"))
            for k, v in j.items():
                self.text.setdefault(k, v)
            name = j.get("extends") or ("en" if "en" not in seen else None)
        self.code = self.text["lang"]
        if conf.title:
            self.text["title"] = conf.title

    def raw(self, key, **kw):
        return self.text[key].format(**kw)

    def __call__(self, key, **kw):
        return html.escape(self.raw(key, **kw))

    def say(self, kind, iso):
        """ひとこと。lang に say がなければ出さない"""
        words = (self.text.get("say") or {}).get(kind)
        return words[date(*map(int, iso.split("-"))).toordinal() % len(words)] if words else ""


# ---------------------------------------------------------------- 呼び名
class Labels(object):
    """labels/*.json。先に書いたファイルが勝つ。同じファイルの中では、長く一致した方が勝つ

      {"呼び名": ["ドメインの末尾", ...]}
      {"呼び名": {"ja": "日本語の時の呼び名", "domains": ["ドメインの末尾", ...]}}
      {"_hidden": ["名前を出さない相手", ...]}     "_" で始まるほかの項目は、メモとして読み飛ばす
    """

    def __init__(self, conf, lang):
        self.maps, self.memo = [], {}
        for name in conf.label_files:
            m = {}
            for label, v in read_json(conf.find("labels", name)).items():
                if label == "_hidden":
                    label = OTHER
                elif label.startswith("_"):
                    continue
                elif isinstance(v, dict):
                    label, v = v.get(lang.code, label), v["domains"]
                for d in v:
                    m[d.lower()] = label
            self.maps.append(m)
        self.show = conf.unknown == "domain"

    def look(self, domain):
        """(載せる名前, 呼び名があったか)。載せない相手の名前は OTHER"""
        if domain not in self.memo:
            p = domain.split(".")
            tails = [".".join(p[i:]) for i in range(len(p))]
            hit = next((m[t] for m in self.maps for t in tails if t in m), None)
            self.memo[domain] = (domain if self.show else OTHER, False) if hit is None else (hit, True)
        return self.memo[domain]


# ---------------------------------------------------------------- 時刻
T = re.compile(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(?:\.\d+)?(Z|[+-]\d\d:\d\d)$")


def to_epoch(s):
    m = T.match(s)
    if not m:
        raise ValueError(s)
    z = m.group(7)
    off = 0 if z == "Z" else (int(z[1:3]) * 3600 + int(z[4:6]) * 60) * (1 if z[0] == "+" else -1)
    return calendar.timegm(tuple(int(x) for x in m.groups()[:6]) + (0, 0, 0)) - off


def local(epoch):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(epoch))


def from_local(stamp):
    return time.mktime(time.strptime(stamp, "%Y-%m-%d %H:%M:%S"))


# ---------------------------------------------------------------- 集計
def new_day(iso):
    return {"date": iso, "q": [0] * 24, "ng": [0] * 24, "who": {}}


class Book(object):
    """日ごとの集計と、「どこまで読んだか」"""

    def __init__(self, conf, labels):
        self.log, self.dir, self.labels = conf.log_dir, conf.store, labels
        self.state = os.path.join(self.dir, "state.json")
        self.unknown, self.count = Counter(), 0

    def load_day(self, iso):
        p = os.path.join(self.dir, iso + ".json")
        return read_json(p) if os.path.exists(p) else None

    def load_days(self):
        return [read_json(os.path.join(self.dir, n)) for n in sorted(os.listdir(self.dir))
                if re.match(r"\d{4}-\d\d-\d\d\.json$", n)]

    def read_from(self, path, offset, st, after=None, fresh=False):
        """offset から後ろの、書き終わっている行だけを集計に足す。次に読む位置を返す"""
        with open(path, "rb") as f:
            f.seek(offset)
            for raw in iter(f.readline, b""):
                if not raw.endswith(b"\n"):
                    break                       # 書きかけの行は次の回に回す
                offset += len(raw)
                try:
                    j = json.loads(raw.decode("utf-8", "replace"))
                    epoch = to_epoch(j["T"])
                    dom = j["QH"].lower()
                    hit = bool((j.get("Result") or {}).get("IsFiltered"))
                except (ValueError, KeyError, AttributeError, TypeError):
                    continue
                if after is not None and epoch <= after:
                    continue
                stamp = local(epoch)
                iso, hour = stamp[:10], int(stamp[11:13])
                d = st["days"].get(iso)
                if d is None:
                    d = st["days"][iso] = (None if fresh else self.load_day(iso)) or new_day(iso)
                if st["first"] is None:
                    st["first"] = stamp
                    if stamp[11:16] != "00:00":
                        d["since"] = stamp[11:16]
                d["from"] = min(d.get("from", stamp), stamp)
                d["to"] = max(d.get("to", stamp), stamp)
                st["last"] = max(st["last"] or stamp, stamp)
                st["last_epoch"] = max(st.get("last_epoch") or epoch, epoch)
                st["touched"].add(iso)
                self.count += 1
                d["q"][hour] += 1
                if hit:
                    d["ng"][hour] += 1
                    d["who"][dom] = d["who"].get(dom, 0) + 1
                    if not self.labels.look(dom)[1]:
                        self.unknown[dom] += 1
        return offset

    def update(self):
        """前回の続きを読み、集計と「読んだ位置」を1つのファイルにまとめて保存する"""
        cur, old = os.path.join(self.log, "querylog.json"), os.path.join(self.log, "querylog.json.1")
        if not os.path.exists(cur):
            stop("query log not found: " + cur)
        ino = os.stat(cur).st_ino
        st = read_json(self.state) if os.path.exists(self.state) else None
        if st and st.get("version") == STORE_VERSION:
            st["touched"] = set()
            if st["inode"] == ino and os.path.getsize(cur) >= st["offset"]:
                st["offset"] = self.read_from(cur, st["offset"], st)
            else:
                # ログが新しいファイルに替わった。古い方の残りを読んでから、新しい方を頭から
                after = st.get("last_epoch") or (from_local(st["last"]) if st["last"] else None)
                if os.path.exists(old) and os.stat(old).st_ino == st["inode"]:
                    self.read_from(old, st["offset"], st)
                    after = None
                st["offset"] = self.read_from(cur, 0, st, after)
        else:
            # はじめて(または古い版からの入れ替え)。残っているログを頭から数える
            st = {"version": STORE_VERSION, "offset": 0, "first": None, "last": None, "days": {}, "touched": set()}
            if os.path.exists(old):
                self.read_from(old, 0, st, None, True)
            st["offset"] = self.read_from(cur, 0, st, None, True)
            for iso in list(st["days"]):        # ログが途中から始まる日は、前に数えた方が多ければそちらを残す
                was = self.load_day(iso)
                if was and sum(was["q"]) > sum(st["days"][iso]["q"]):
                    was.setdefault("from", st["days"][iso]["from"])
                    was.setdefault("to", st["days"][iso]["to"])
                    st["days"][iso] = was
        st["inode"] = ino

        touched = st.pop("touched")
        st["ran"] = local(time.time())
        for iso in touched:
            st["days"][iso]["ran"] = st["ran"]
        # 先に state を確定させる。途中で落ちても、日ごとのファイルは次の回に state から書き直せる
        self.save(st)
        for iso, d in st["days"].items():
            write(os.path.join(self.dir, iso + ".json"), json.dumps(d, ensure_ascii=False), 0o600)
        if len(st["days"]) > 2:                 # 手元に残すのは今日と前の日だけ
            st["days"] = {k: st["days"][k] for k in sorted(st["days"])[-2:]}
            self.save(st)
        return st, touched

    def save(self, st):
        write(self.state, json.dumps(st, ensure_ascii=False), 0o600)


def write(path, text, mode):
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


# ---------------------------------------------------------------- ページ
CSS = """
:root{color-scheme:light;--page:#f6f6f4;--card:#fff;--ink:#191919;--sub:#5f5f5f;--line:#e4e4e1;--bar:#257de0;--track:#e4e4e1}
@media (prefers-color-scheme:dark){:root{color-scheme:dark;--page:#101010;--card:#191919;--ink:#efefef;--sub:#a5a5a5;--line:#333;--bar:#338ced;--track:#3a3a3a}}
*{box-sizing:border-box}
body{margin:0;background:var(--page);color:var(--ink);font:16px/1.7 "Hiragino Sans","Noto Sans JP","Noto Sans CJK JP","Yu Gothic UI",Meiryo,sans-serif}
main{max-width:820px;margin:0 auto;padding:28px 16px 48px}
h1{font-size:20px;margin:0}h2{font-size:16px;margin:0 0 2px}p{margin:0}
.sub{color:var(--sub);font-size:14px}
.top{display:flex;flex-wrap:wrap;gap:4px 16px;justify-content:space-between;align-items:baseline;margin-bottom:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:20px;margin-bottom:14px}
.hero{display:flex;flex-wrap:wrap;gap:20px 40px;justify-content:space-between;align-items:flex-end}
.big{font-size:clamp(48px,13vw,84px);font-weight:700;line-height:1.05;letter-spacing:-.02em}
.big small{font-size:.32em;font-weight:600;letter-spacing:0;margin-left:.2em}
.say{border-left:3px solid var(--line);padding-left:14px;font-size:18px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:14px;margin-bottom:14px}
.tiles .card{margin:0;padding:14px 16px}.tiles b{display:block;font-size:24px;line-height:1.35}
.meter{height:10px;border-radius:5px;background:var(--track);margin:12px 0 8px;overflow:hidden}.meter i{display:block;height:100%;background:var(--bar)}
.plot{position:relative;height:190px;margin:30px 0 24px 44px}
.grid{position:absolute;left:0;right:0;border-top:1px solid var(--line)}
.grid span{position:absolute;right:100%;margin-right:8px;top:-.8em;font-size:12px;color:var(--sub);white-space:nowrap}
.cols{position:absolute;inset:0;display:flex}
.col{flex:1;position:relative;display:flex;align-items:flex-end;justify-content:center;outline:none}
.col i{display:block;width:calc(100% - 2px);max-width:24px;background:var(--bar);border-radius:4px 4px 0 0}
.col:hover i,.col:focus i{filter:brightness(1.15)}
.col em{position:absolute;left:50%;transform:translateX(-50%);font:600 13px/1 inherit;font-style:normal;white-space:nowrap;padding-bottom:6px}
.col u{position:absolute;top:100%;margin-top:6px;font-size:12px;line-height:1;color:var(--sub);text-decoration:none;white-space:nowrap}
.rows{margin-top:14px;display:grid;grid-template-columns:fit-content(52%) minmax(0,1fr);overflow-wrap:anywhere;line-height:1.4;gap:9px 14px;align-items:center}
.row{white-space:nowrap;display:flex;align-items:center;gap:8px}.row i{height:16px;min-width:2px;background:var(--bar);border-radius:0 4px 4px 0}
#tip{position:fixed;z-index:9;pointer-events:none;background:var(--ink);color:var(--page);font-size:13px;line-height:1.5;padding:6px 10px;border-radius:6px;white-space:pre;opacity:0}
details{margin-top:12px}summary{cursor:pointer;color:var(--sub);font-size:14px}
table{border-collapse:collapse;margin-top:8px;font-variant-numeric:tabular-nums}td,th{padding:3px 18px 3px 0;text-align:right;font-weight:400;border-bottom:1px solid var(--line)}td:first-child,th:first-child{text-align:left}th{color:var(--sub);font-size:13px}
nav{display:flex;justify-content:space-between;gap:12px}a{color:inherit;text-underline-offset:3px}h1 a{text-decoration:none}
.meta{margin:2px 0 14px}.stop{color:var(--ink);font-weight:600}
.head{display:flex;justify-content:space-between;align-items:baseline;gap:12px;margin-bottom:12px}
.cal{display:grid;grid-template-columns:repeat(7,1fr);gap:4px}.cal .w{text-align:center;font-size:13px;color:var(--sub)}
.d{display:block;min-width:0;min-height:64px;padding:5px 6px 0;border:1px solid var(--line);border-radius:6px;text-decoration:none;position:relative;overflow:hidden}
.d.none{color:var(--sub);border-color:transparent}.d.now{border:2px solid var(--bar);padding:4px 5px 0}a.d:hover{background:var(--page)}
.d b{display:block;font-size:13px;font-weight:600;line-height:1.4}.d span{display:block;font-size:clamp(10.5px,2.9vw,15px);line-height:1.5;white-space:nowrap;letter-spacing:-.02em}
.d i{position:absolute;left:0;bottom:0;height:5px;background:var(--bar)}
.months{display:grid;grid-template-columns:repeat(auto-fit,minmax(52px,1fr));gap:4px;margin-bottom:14px}.months>*{padding:6px 0}
.months>*{text-align:center;border-radius:6px;font-size:14px;text-decoration:none;border:1px solid var(--line);background:var(--card)}
.years{display:flex;flex-wrap:wrap;gap:4px 14px;align-items:center;margin-bottom:8px;font-size:14px}
.years>a,.years>b{font-size:16px;font-weight:600;padding:5px 0}.years select+a{font-size:14px;font-weight:400}
.years select{font:inherit;font-size:16px;padding:5px 10px;border:1px solid var(--line);border-radius:6px;background:var(--card);color:var(--ink);cursor:pointer}
.day{align-items:baseline;margin:0 0 14px}.day>*{flex:1}.day b{flex:none;font-size:18px;white-space:nowrap}.day>:last-child{text-align:right}
.months a:hover{border-color:var(--sub)}.months span{color:var(--sub);background:none;border-color:transparent}.months .on{background:var(--ink);color:var(--page);border-color:var(--ink)}
.wide{overflow-x:auto}
@media (max-width:480px){.card{padding:16px 12px}.cal{gap:3px}.d,.d.now{padding-left:3px;padding-right:0}}
"""
JS = """
var t=document.getElementById('tip');
function s(e){var c=e.currentTarget,r=c.getBoundingClientRect();t.textContent=c.dataset.t;t.style.opacity=1;
var x=Math.min(Math.max(8,r.left+r.width/2-t.offsetWidth/2),innerWidth-t.offsetWidth-8);t.style.left=x+'px';
t.style.top=Math.max(8,r.top-t.offsetHeight-8)+'px'}
function h(){t.style.opacity=0}
document.querySelectorAll('[data-t]').forEach(function(c){c.addEventListener('mouseenter',s);c.addEventListener('focus',s);c.addEventListener('click',s);c.addEventListener('mouseleave',h);c.addEventListener('blur',h)});
addEventListener('scroll',h,{passive:true});
var y=document.getElementById('year');
if(y){y.addEventListener('change',function(){location.href=y.value+'.html'});
addEventListener('pageshow',function(){for(var i=0;i<y.options.length;i++)if(y.options[i].defaultSelected)y.selectedIndex=i})}
var u=document.querySelector('[data-ran]');
if(u&&Date.now()-1e3*u.dataset.ran>78e5){var w=document.createElement('span');w.className='stop';w.textContent=' '+u.dataset.stop;u.appendChild(w)}
"""


def nice_max(v):
    """目盛りの上限。4等分して切りのいい数になる値"""
    step = 1
    while True:
        for m in (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8):
            if m * step * 4 >= v and (m * step) == int(m * step):
                return int(m * step * 4)
        step *= 10


def columns(items):
    """items: (値, 下の目盛り, 吹き出し)。最大の1本だけ数字を直接書く"""
    values = [v for v, _, _ in items]
    top, cap = max(values), nice_max(max(values + [1]))
    out = ['<div class="plot">']
    for k in range(5):
        out.append('<div class="grid" style="bottom:{}%"><span>{:,}</span></div>'.format(k * 25, cap * k // 4))
    out.append('<div class="cols">')
    for i, (v, tick, tip) in enumerate(items):
        hgt = 100.0 * v / cap
        out.append('<div class="col" tabindex="0" data-t="{}">'.format(html.escape(tip)))
        if v:
            out.append('<i style="height:{:.2f}%"></i>'.format(hgt))
        if v and i == values.index(top):
            out.append('<em style="bottom:{:.2f}%">{:,}</em>'.format(hgt, v))
        if tick:
            out.append('<u>{}</u>'.format(html.escape(tick)))
        out.append('</div>')
    out.append('</div></div>')
    return "".join(out)


def add(days):
    """日ごとの集計を足し合わせる"""
    q, ng, who = [0] * 24, [0] * 24, Counter()
    for d in days:
        for k in range(24):
            q[k] += d["q"][k]
            ng[k] += d["ng"][k]
        who.update(d["who"])
    return q, ng, who


def score(d):
    return sum(d["ng"])


def group(days, n):
    out = {}
    for d in days:
        out.setdefault(d["date"][:n], []).append(d)
    return out


def table(head, rows):
    return '<div class="wide"><table><tr>' + "".join("<th>{}</th>".format(x) for x in head) + "</tr>" + "".join(
        "<tr>" + "".join("<td>{}</td>".format(x) for x in r) + "</tr>" for r in rows) + "</table></div>"


def rate(ng, q):
    return "{:.1f}%".format(100.0 * ng / q) if q else "-"


def link(name, text):
    return '<a href="{}.html">{}</a>'.format(name, text)


class Pages(object):
    def __init__(self, conf, lang, labels, days, st):
        self.conf, self.L, self.labels, self.days, self.st = conf, lang, labels, days, st
        self.today = local(time.time())[:10]
        self.goals = self.reached()

    def reached(self):
        """目標に届いた記録 [(何周目, 日付, 時, 始めてから何日目), ...]。日ごとの集計から毎回数えるので、別に保存はしない"""
        goal, out, n = self.conf.goal, [], 0
        if not goal:
            return out
        start = self.days[0]["date"]
        for d in self.days:
            for h, v in enumerate(d["ng"]):
                lap, n = n // goal, n + v
                if n // goal > lap and (self.conf.reset or not out):
                    took = date(*map(int, d["date"].split("-"))) - date(*map(int, start.split("-")))
                    out.append((n // goal, d["date"], h, took.days + 1))
                    start = d["date"]
        return out

    def is_goal(self, iso):
        return any(g[1] == iso for g in self.goals)

    # ---- 日付の書き方
    def parts(self, stamp):
        y, m, d = int(stamp[:4]), int(stamp[5:7]), int(stamp[8:10])
        w = date(y, m, d).weekday()
        return {"y": y, "m": m, "d": d, "mon": self.L.text["months"][m - 1], "month": self.L.text["months_long"][m - 1],
                "w": self.L.text["weekdays"][w]}

    def day(self, stamp, year=False):
        return self.L("date_full" if year else "date", **self.parts(stamp))

    def clock(self, stamp):
        return self.L("clock", h=int(stamp[11:13]), mm=stamp[14:16])

    def month(self, ym, form="month_name"):
        return self.L(form, **self.parts(ym + "-01"))

    # ---- 部品
    def shell(self, title, here, ran, span, body, live):
        """live のページだけ、置いてあるファイルを10分ごとに読み直す"""
        L = self.L
        return ('<!DOCTYPE html><html lang="{}"><head><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">'
                '{}<title>{} - {}</title><style>{}</style></head><body><main>'
                '<h1><a href="index.html">{}</a></h1>'
                '<p class="sub meta"{}>{}<br>{}</p>{}{}'
                '<p class="sub" style="margin-top:18px">{}</p>'
                '</main><div id="tip" role="status"></div><script>{}</script></body></html>').format(
                    html.escape(L.code), '<meta http-equiv="refresh" content="600">' if live else "", title, L("title"), CSS, L("title"),
                    ' data-ran="{:.0f}" data-stop="{}"'.format(from_local(ran), L("stopped")) if live else "",
                    L("ran", t=html.unescape(self.day(ran, True) + " " + self.clock(ran))), span, self.places(here), body, L("footer"), JS)

    def places(self, here):
        """年と月の選び先。here は "2026" "2026-12" "2026-12-29" のどれか。今いる所に印を付ける"""
        def chip(name, text, have, on):
            if not have:
                return "<span>{}</span>".format(text)
            mark = ' class="on" aria-current="{}"'.format("page" if name == here else "true") if on else ""
            return '<a{} href="{}.html">{}</a>'.format(mark, name, text)

        have = {d["date"][:7] for d in self.days}
        years = [(y, self.L("year_name", y=y)) for y in sorted({k[:4] for k in have}, reverse=True)]
        if len(years) == 1:                     # 選ぶ相手がいないうちは、リストボックスにしない
            pick = "<b>{}</b>".format(years[0][1]) if here == here[:4] else link(*years[0])
        else:
            pick = '<select id="year" aria-label="{}" autocomplete="off">{}</select>'.format(self.L("choose_year"), "".join(
                '<option value="{}"{}>{}</option>'.format(y, " selected" if y == here[:4] else "", name) for y, name in years))
            if here != here[:4]:                # 選ばれている年は選び直せないので、その年のまとめへのリンクを隣に置く
                pick += link(here[:4], self.L("year_summary"))
            pick += "<noscript>{}</noscript>".format(" ".join(link(y, name) for y, name in years))
        keys = ["{}-{:02d}".format(here[:4], i) for i in range(1, 13)]
        months = "".join(chip(k, self.month(k, "month_short"), k in have, k == here[:7]) for k in keys)
        return '<div class="years">{}</div><div class="months">{}</div>'.format(pick, months)

    def hero(self, cap, n, word):
        L = self.L
        say = '<p class="say"><span class="sub">{}</span><br>{}</p>'.format(L("say_title"), L("say_quote", word=word)) if word else ""
        return '<section class="card hero"><div><p class="sub">{}</p><p class="big">{:,}<small>{}</small></p></div>{}</section>'.format(
            cap, n, L("unit"), say)

    @staticmethod
    def tiles(items):
        return '<section class="tiles">' + "".join(
            '<div class="card"><p class="sub">{}</p><b>{}</b><p class="sub">{}</p></div>'.format(*t) for t in items) + '</section>'

    def best(self, head, d, sub=None):
        return (self.L(head), self.L("blocked_n", n=score(d)), sub or link(d["date"], self.day(d["date"])))

    def total(self, n, until):
        """通算。until は "2026-12-31" "2026-12" "2026" のどれかで、そこまでの分を出す"""
        goal, L = self.conf.goal, self.L
        done = [g for g in self.goals if g[1][:len(until)] <= until]
        notes = [L("goal_at", lap=lap, t=html.unescape(self.day(iso, True)), h=h, days=took) for lap, iso, h, took in reversed(done)]
        if self.conf.reset and done:            # 届いたら0に戻して、次の周を数える
            every, lap, n = n, n // goal + 1, n % goal
            body = "<h2>{}</h2>".format(L("lap", lap=lap, n=n, unit=L.raw("unit")))
            notes = [L("lap_at", lap=g[0], at=html.unescape(x)) for g, x in zip(reversed(done), notes)] + [L("lap_all", n=every, unit=L.raw("unit"))]
        else:
            body = "<h2>{}</h2>".format(L("total", n=n))
        if goal:
            body += '<div class="meter"><i style="width:{:.1f}%"></i></div><p class="sub">{}</p>'.format(
                min(100.0, 100.0 * n / goal), L("goal_left", goal=goal, left=goal - n) if n < goal else L("goal_done", goal=goal))
        if len(notes) > 5:                      # 周回が増えたら、古い記録はたたんでおく
            notes[3:-1] = ["<details><summary>{}</summary>{}</details>".format(L("lap_older"), "<br>".join(notes[3:-1]))]
        body += "".join('<div class="sub">{}</div>'.format(x) for x in notes)
        return '<section class="card">{}</section>'.format(body)

    def hours(self, q, ng, live_hour=None):
        L = self.L
        return ('<section class="card"><h2>{}</h2><p class="sub">{}</p>'.format(L("by_hour"), L("by_hour_note"))
                + columns([(v, L.raw("hour_tick", h=k) if k % 6 == 0 else "", L.raw(
                    "hour_tip_live" if k == live_hour else "hour_tip", h=k, n=v, q=q[k])) for k, v in enumerate(ng)])
                + "<details><summary>{}</summary>".format(L("as_table"))
                + table((L("hour"), L("blocked"), L("col_queries"), L("col_share")), [
                    (L("hour_name", h=k), "{:,}".format(v), "{:,}".format(q[k]), rate(v, q[k])) for k, v in enumerate(ng)])
                + "</details></section>")

    def visitors(self, raw):
        who = Counter()
        for k, v in raw.items():
            who[self.labels.look(k)[0]] += v
        known = sorted(((v, k) for k, v in who.items() if k != OTHER), reverse=True)
        n = self.conf.top
        shown, rest = known[:n], sum(v for v, _ in known[n:]) + who.get(OTHER, 0)
        if not shown and not rest:
            return ""
        rows = [(k, v) for v, k in shown] + ([(self.L.raw("others"), rest)] if rest else [])
        top = float(max(v for _, v in rows))
        return ('<section class="card"><h2>{}</h2><p class="sub">{}</p><div class="rows">'.format(self.L("who"), self.L("who_note")) + "".join(
            '<span>{}</span><span class="row"><i style="width:{:.1f}%"></i>{:,}</span>'.format(
                html.escape(k), 72.0 * v / top, v) for k, v in rows) + '</div></section>')

    # ---- 日
    def day_page(self, i):
        L, days = self.L, self.days
        d, past = days[i], days[:i]
        iso, n, q = d["date"], score(d), sum(d["q"])
        live = iso == self.today
        # 途中から始まった日と、まだ終わっていない今日は、前日比に使わない
        prev = past[-1] if past and not past[-1].get("since") and not live and not d.get("since") else None
        best = max(days[:i + 1], key=score)
        is_best = best is d and past and not live
        diff = n - score(prev) if prev else None
        kind = "plain"
        if self.is_goal(iso) and "goal" in (L.text.get("say") or {}):
            kind = "goal"
        elif is_best:
            kind = "record"
        elif diff is not None and diff > 0.2 * score(prev):
            kind = "up"
        elif diff is not None and diff < -0.4 * score(prev):
            kind = "quiet"
        t = [(L("queries"), L("queries_n", n=q), L("queries_note")), (L("share"), rate(n, q), L("share_note")),
             self.best("best_ever" if live else "best_so_far", best, L("is_record") if is_best else None)]
        if diff is not None:
            t.insert(0, (L("vs_prev"), L("diff_n", n=diff), L("prev_n", n=score(prev))))
        older = link(past[-1]["date"], L("prev_day")) if past else "<span></span>"
        newer = link(days[i + 1]["date"], L("next_day")) if i + 1 < len(days) else "<span></span>"
        body = ['<nav class="sub day">{}<b style="color:var(--ink)">{}</b>{}</nav>'.format(
                    older.replace("<a ", '<a rel="prev" '), self.day(iso, True), newer.replace("<a ", '<a rel="next" ')),
                self.hero(L("hero_today" if live else "hero_day"), n, L.say(kind, iso)), self.tiles(t),
                self.hours(d["q"], d["ng"], int(d["to"][11:13]) if live else None), self.visitors(d["who"]),
                self.total(sum(map(score, days[:i + 1])), iso),
                '<nav class="sub">{}{}</nav>'.format(older, newer)]
        return self.shell(self.day(iso, True), iso, self.st["ran"] if live else d["ran"],
                          L("span_live" if live else "span", a=self.clock(d["from"]), b=self.clock(d["to"])), "".join(body), live)

    # ---- 月
    def calendar(self, ym, by, count, top):
        L, y, m = self.L, int(ym[:4]), int(ym[5:])
        first = calendar.weekday(y, m, 1)                       # 0 = 月曜
        names = L.text["weekdays"]
        lead, names = (first, names) if self.conf.monday else ((first + 1) % 7, names[-1:] + names[:-1])
        cells = ['<div class="w">{}</div>'.format(html.escape(w)) for w in names] + ["<span></span>"] * lead
        for k in range(1, count + 1):
            iso = "{}-{:02d}".format(ym, k)
            if iso in by:
                v = score(by[iso])
                cells.append('<a class="d{}" href="{}.html" title="{} {}"><b>{}{}</b><span>{:,}</span><i style="width:{:.0f}%"></i></a>'.format(
                    " now" if iso == self.today else "", iso, self.day(iso), L("blocked_n", n=v), k, " \u2605" if self.is_goal(iso) else "", v, 100.0 * v / top))
            else:
                cells.append('<span class="d none"><b>{}</b></span>'.format(k))
        return ('<section class="card"><div class="head"><h2>{}</h2><p class="sub">{}</p></div>'
                '<div class="cal">{}</div></section>').format(self.month(ym, "month_full"), L("cal_note"), "".join(cells))

    def month_page(self, ym, entry=False):
        """entry は index.html 用。月が変わった直後でも、開いたままの画面が新しい月へ移れるようにする"""
        L, days, today = self.L, self.days, self.today
        mine = [d for d in days if d["date"][:7] == ym]
        by = {d["date"]: d for d in mine}
        live = today[:7] == ym
        q, ng, who = add(mine)
        total = sum(ng)
        full = [d for d in mine if d["date"] != today and not d.get("since")]
        t = []
        if today in by:
            t.append((L("today"), L("blocked_n", n=score(by[today])), link(today, L("until", t=html.unescape(self.clock(by[today]["to"]))))))
        t.append((L("average"), L("blocked_n", n=int(round(sum(map(score, full)) / float(len(full))))) if full else "-",
                  L("average_note", n=len(full)) if full else L("average_none")))
        t.append((L("share"), rate(total, sum(q)), L("queries_of", n=sum(q))))
        t.append(self.best("best_ever", max(days, key=score)) if live else self.best("best_month", max(mine, key=score)))

        count = calendar.monthrange(int(ym[:4]), int(ym[5:]))[1]
        items = []
        for i in range(1, count + 1):
            k = "{}-{:02d}".format(ym, i)
            tip = L.raw("tip_blocked", n=score(by[k])) if k in by else L.raw("no_record")
            items.append((score(by[k]) if k in by else 0, str(i) if i == 1 or i % 5 == 0 else "", html.unescape(self.day(k)) + "\n" + tip))
        rows = [(link(d["date"], self.day(d["date"])), "{:,}".format(score(d)), "{:,}".format(sum(d["q"])), rate(score(d), sum(d["q"]))) for d in mine]
        daily = ('<section class="card"><h2>{}</h2><p class="sub">{}</p>'.format(L("by_day"), L("by_day_note")) + columns(items)
                 + "<details><summary>{}</summary>".format(L("as_table"))
                 + table((L("day"), L("blocked"), L("col_queries"), L("col_share")), rows) + "</details></section>")
        body = [self.hero(L("hero_month", **self.parts(ym + "-01")), total, L.say("plain", mine[-1]["date"])), self.tiles(t),
                self.calendar(ym, by, count, float(max(map(score, mine)) or 1)), daily,
                self.hours(q, ng), self.visitors(who), self.total(sum(score(d) for d in days if d["date"][:7] <= ym), ym)]
        a, b = (html.unescape(self.day(x) + " " + self.clock(x)) for x in (mine[0]["from"], mine[-1]["to"]))
        return self.shell(self.month(ym, "month_full"), ym,
                          self.st["ran"] if live or entry else max(d["ran"] for d in mine), L("span", a=a, b=b), "".join(body), live or entry)

    # ---- 年
    def year_page(self, y):
        L, days = self.L, self.days
        mine = [d for d in days if d["date"][:4] == y]
        ms = group(mine, 7)
        live = self.today[:4] == y
        q, ng, who = add(mine)
        items, rows = [], []
        for i in range(1, 13):
            k = "{}-{:02d}".format(y, i)
            v = sum(map(score, ms.get(k, [])))
            tip = L.raw("tip_blocked", n=v) if k in ms else L.raw("no_record")
            items.append((v, html.unescape(self.month(k, "month_short")) if i % 3 == 1 else "", html.unescape(self.month(k)) + "\n" + tip))
            if k in ms:
                mq = sum(sum(d["q"]) for d in ms[k])
                rows.append((link(k, self.month(k)), "{:,}".format(v), "{:,}".format(mq), rate(v, mq), L("days_n", n=len(ms[k]))))
        body = [self.hero(L("hero_year", y=y), sum(ng), L.say("plain", mine[-1]["date"])),
                self.tiles([(L("queries"), L("queries_n", n=sum(q)), L("queries_note")), (L("share"), rate(sum(ng), sum(q)), L("share_note")),
                            self.best("best_year", max(mine, key=score))]),
                '<section class="card"><div class="head"><h2>{}</h2><p class="sub">{}</p></div>'.format(L("by_month"), L("by_month_note")),
                table((L("month"), L("blocked"), L("col_queries"), L("col_share"), L("recorded")), rows), columns(items), "</section>",
                self.visitors(who), self.total(sum(score(d) for d in days if d["date"][:4] <= y), y)]
        a, b = (html.unescape(self.day(x)) for x in (mine[0]["from"], mine[-1]["to"]))
        return self.shell(L("year_name", y=y), y, self.st["ran"] if live else max(d["ran"] for d in mine),
                          L("span", a=a, b=b), "".join(body), live)


# ---------------------------------------------------------------- 動かす
def signature(conf, lang, labels):
    """設定・言葉・呼び名のどれかが変わったら、全ページを作り直すための目印"""
    src = [VERSION, conf.title, conf.monday, conf.top, conf.goal, conf.reset, conf.unknown, conf.timezone, lang.text, labels.maps]
    return hashlib.sha256(json.dumps(src, sort_keys=True).encode("utf-8")).hexdigest()


def build(conf, lang, labels, rebuild):
    for p, m in ((conf.store, 0o700), (conf.web, 0o755)):
        os.makedirs(p, exist_ok=True)
        os.chmod(p, m)
    book = Book(conf, labels)
    st, touched = book.update()
    days = book.load_days()
    if not days:
        stop("nothing to report yet")
    sig = signature(conf, lang, labels)
    rebuild = rebuild or st.get("sig") != sig
    pages, made, last = Pages(conf, lang, labels, days, st), [], len(days) - 1

    def put(name, text):
        write(os.path.join(conf.web, name + ".html"), text, 0o644)
        made.append(name)

    def missing(name):
        return not os.path.exists(os.path.join(conf.web, name + ".html"))

    # 月が増えた時は、全ページの年と月の一覧が変わるので作り直す(月に1回)
    rebuild = rebuild or missing(days[-1]["date"][:7])
    # 新しい日が増えた時は、月と年のページの行き先が変わるので全部作る(数は少ない)
    grown = any(missing(d["date"]) for d in days)
    for i, d in enumerate(days):
        near = {days[k]["date"] for k in (i - 1, i, i + 1) if 0 <= k <= last}
        if rebuild or near & touched or i >= last - 1 or missing(d["date"]):
            put(d["date"], pages.day_page(i))
    months, years = sorted(group(days, 7)), sorted(group(days, 4))
    for ym in months:
        if rebuild or grown or ym == months[-1] or missing(ym) or any(t[:7] == ym for t in touched):
            put(ym, pages.month_page(ym))
            if ym == months[-1]:
                put("index", pages.month_page(ym, True))
    for y in years:
        if rebuild or grown or y == years[-1] or missing(y) or any(t[:4] == y for t in touched):
            put(y, pages.year_page(y))
    if st.get("sig") != sig:                    # 全部作り終えてから印を付ける。途中で落ちたら次の回にやり直す
        st["sig"] = sig
        book.save(st)

    print(lang.raw("cli_ran", t=st["ran"]))
    print(lang.raw("cli_read", n=book.count, t=st["last"]))
    print(lang.raw("cli_made", n=len(made), days=len(days)))
    if book.unknown:
        print(lang.raw("cli_unknown"))
        for k, v in book.unknown.most_common(15):
            print("{:>8,}  {}".format(v, k))


def serve(conf):
    """できたページを配るだけ。書き込みも集計もしない"""
    from http.server import HTTPServer, SimpleHTTPRequestHandler
    from socketserver import ThreadingMixIn

    class Handler(SimpleHTTPRequestHandler):
        timeout = 30

        def list_directory(self, path):
            self.send_error(404)

        def log_message(self, *a):
            pass

    class Server(ThreadingMixIn, HTTPServer):
        daemon_threads = True

    try:
        os.chdir(conf.web)
        srv = Server((conf.listen, conf.port), Handler)
    except OSError as e:
        stop("cannot serve {} on {}:{}: {}".format(conf.web, conf.listen, conf.port, e))
    print("http://{}:{}/".format(conf.listen, conf.port), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


def main():
    if "-h" in sys.argv[1:] or "--help" in sys.argv[1:]:
        print(__doc__)
        return
    conf = Config(find_config())
    if "--serve" in sys.argv[1:]:
        return serve(conf)
    if conf.timezone:
        if not os.path.exists(os.path.join("/usr/share/zoneinfo", conf.timezone)):
            stop("unknown timezone: " + conf.timezone)
        os.environ["TZ"] = conf.timezone
        time.tzset()
    lang = Lang(conf)
    build(conf, lang, Labels(conf, lang), "--rebuild" in sys.argv[1:])


if __name__ == "__main__":
    main()
