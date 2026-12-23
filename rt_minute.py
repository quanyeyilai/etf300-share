# -*- coding: utf-8 -*-
"""盘中每5分钟抓一次宽基ETF累计成交额，写入 docs/data/rt.js。
前端从加密包读取本文件，中途打开页面也能看到当天从9:30开始的完整曲线。"""
import datetime as dt
import json
import os
import re
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
CATS = os.path.join(BASE, "data", "broadbase_etfs.json")
OUT = os.path.join(BASE, "docs", "data", "rt.js")
UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"}


def in_session(now):
    if now.weekday() >= 5:
        return False
    hm = now.hour * 100 + now.minute
    return (930 <= hm <= 1130) or (1300 <= hm <= 1500)


def fetch(symbols):
    url = "https://qt.gtimg.cn/q=" + ",".join(symbols)
    req = urllib.request.Request(url, headers=UA)
    text = urllib.request.urlopen(req, timeout=20).read().decode("gbk", "ignore")
    vals, stamp = {}, None
    for line in text.split(";"):
        m = re.match(r'\s*v_([a-z]{2}\d{6})="([^"]*)"', line)
        if not m:
            continue
        sym, body = m.group(1), m.group(2)
        f = body.split("~")
        if len(f) < 38:
            continue
        try:
            amt = float(f[37])
        except ValueError:
            continue
        vals[sym] = amt
        if len(f[30]) >= 14:
            stamp = f[30]
    return vals, stamp


def load_prev():
    if not os.path.exists(OUT):
        return None
    txt = open(OUT, encoding="utf-8").read()
    try:
        return json.loads(txt[txt.find("=") + 1:].strip().rstrip(";"))
    except Exception:
        return None


def main():
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
    if not in_session(now):
        print("非交易时段，跳过:", now.strftime("%Y-%m-%d %H:%M:%S"))
        return
    cats = json.load(open(CATS, encoding="utf-8"))
    syms = []
    for v in cats.values():
        for s in v["std"]:
            if s not in syms:
                syms.append(s)
    for attempt in range(3):
        try:
            vals, stamp = fetch(syms)
            break
        except Exception as e:
            print("抓取重试", attempt + 1, type(e).__name__)
            vals, stamp = {}, None
            dt.time.sleep(3 + attempt * 3)
    if not vals or not stamp:
        print("行情抓取失败，稍后重试")
        return
    day = now.strftime("%Y%m%d")
    if stamp[:8] != day:
        print("行情时间戳非当日，跳过:", stamp)
        return
    label = stamp[8:10] + ":" + stamp[10:12] + ":00"
    if label < "09:30:00":
        label = "09:30:00"
    pt = {"label": label}
    for k, v in cats.items():
        pt[k] = round(sum(vals.get(s, 0) for s in v["std"]) / 10000, 2)
    prev = load_prev()
    points = []
    if prev and prev.get("day") == day:
        points = [p for p in prev.get("points", []) if p.get("label") != label]
    points.append(pt)
    points.sort(key=lambda p: p["label"])
    payload = {"day": day, "points": points[-400:]}
    js = "window.ETF_RT = " + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + ";\n"
    open(OUT, "w", encoding="utf-8").write(js)
    total = round(sum(pt[k] for k in cats), 1)
    print("写入", OUT, "|", day, label, "| 点数", len(points), "| 合计", total, "亿")


if __name__ == "__main__":
    main()
