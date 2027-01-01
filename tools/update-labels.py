#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# =====================================================================
# agh-report - Label data updater
#
# Copyright (c) 2026 Seraph3000
# https://github.com/seraph3000/agh-report
# =====================================================================
"""AdGuard公式の会社名データ(AdguardTeam/companiesdb)から labels/companiesdb.json を作る。

  update-labels.py                  最新のデータを取ってきて作る
  update-labels.py trackers.json    手元のファイルから作る

元のデータは CC BY-SA 4.0。できたファイルも同じ条件になる
"""
import json
import os
import sys
import urllib.request

URL = "https://raw.githubusercontent.com/AdguardTeam/companiesdb/main/dist/trackers.json"
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "labels", "companiesdb.json")
ADULT = "pornvertising"     # 元のデータでの分類名。ここに入る相手は名前を出さない


def main():
    if len(sys.argv) > 1:
        with open(sys.argv[1], encoding="utf-8") as f:
            src = json.load(f)
    else:
        with urllib.request.urlopen(URL, timeout=60) as r:
            src = json.loads(r.read().decode("utf-8"))
    trackers, kinds = src["trackers"], src["categories"]
    names, hidden = {}, []
    for domain, key in src["trackerDomains"].items():
        t = trackers.get(key)
        if not t or not t.get("name"):
            continue
        if kinds.get(str(t.get("categoryId"))) == ADULT:
            hidden.append(domain)
        else:
            names.setdefault(t["name"].strip(), []).append(domain)
    if len(names) < 1000:           # 元の形が変わっていたら、今あるファイルを壊さずに止まる
        sys.exit("unexpected data: only {} names".format(len(names)))
    out = [("_source", "https://github.com/AdguardTeam/companiesdb (dist/trackers.json, {})".format(src.get("timeUpdated"))),
           ("_license", "CC BY-SA 4.0 https://creativecommons.org/licenses/by-sa/4.0/ - AdGuard, based on WhoTracks.me. Reshaped for agh-report"),
           ("_hidden", sorted(hidden))] + sorted((k, sorted(v)) for k, v in names.items() if not k.startswith("_"))
    text = "{\n" + ",\n".join(json.dumps(k, ensure_ascii=False) + ": " + json.dumps(v, ensure_ascii=False) for k, v in out) + "\n}\n"
    with open(OUT + ".tmp", "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(OUT + ".tmp", OUT)
    print("{}: {} names, {} domains, {} hidden".format(OUT, len(names), sum(map(len, names.values())), len(hidden)))


if __name__ == "__main__":
    main()
