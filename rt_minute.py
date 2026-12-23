# -*- coding: utf-8 -*-
"""盘中每5分钟重建宽基ETF从09:30起的累计成交额曲线，写入 docs/data/rt.js。
腾讯分时接口返回每只ETF当日09:30以来的逐分钟累计成交额（元），
按7类宽基汇总后写入；前端从加密包读取，任何时点打开都能看到从09:30开始的完整曲线。"""
import concurrent.futures as cf
import datetime as dt
import json
import os
import time
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
CATS = os.path.join(BASE, "data", "broadbase_etfs.json")
OUT = os.path.join(BASE, "docs", "data", "rt.js")
UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"}
WORKERS = 4


def in_session(now):
    if now.weekday() >= 5:
        return False
    hm = now.hour * 100 + now.minute
    return (930 <= hm <= 1130) or (1300 <= hm <= 1505)


def fetch_minute(sym):
    url = "https://web.ifzq.gtimg.cn/appstock/app/minute/query?code=" + sym
    req = urllib.request.Request(url, headers=UA)
    for attempt in range(3):
        try:
            raw = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "ignore")
            break
        except Exception:
            if attempt == 2:
                raise
            time.sleep(1 + attempt * 2)
    node = json.loads(raw)["data"][sym]["data"]
    day = node.get("date", "")
    series = {}
    for row in node.get("data", []):
        parts = row.split()
        if len(parts) < 4:
            continue
        try:
            series[parts[0][:4]] = float(parts[3]) / 1e8  # 元 -> 亿元
        except ValueError:
            continue
    return sym, day, series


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
    res = {}
    with cf.ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = {ex.submit(fetch_minute, s): s for s in syms}
        for f in cf.as_completed(futs):
            s = futs[f]
            try:
                res[s] = f.result()
            except Exception as e:
                print("抓取失败", s, type(e).__name__)
    days = {}
    for _, d, _ in res.values():
        days[d] = days.get(d, 0) + 1
    if not days:
        print("行情抓取失败，稍后重试")
        return
    today = now.strftime("%Y%m%d")
    day = max(days, key=lambda d: (d == today, days[d]))
    if day != today:
        print("行情日期非当日，跳过:", day)
        return
    mins = sorted({m for _, d, ser in res.values() if d == day for m in ser})
    mins = [m for m in mins if m >= "0930"]
    if not mins:
        print("无当日分钟数据，跳过")
        return
    # 逐分钟累计值前向填充（个别停牌/缺分钟）
    last = {}
    points = []
    for m in mins:
        for sym, d, ser in res.values():
            if d == day and m in ser:
                last[sym] = ser[m]
        pt = {"label": m[:2] + ":" + m[2:] + ":00"}
        for k, v in cats.items():
            pt[k] = round(sum(last.get(s, 0) for s in v["std"]), 2)
        points.append(pt)
    payload = {"day": day, "points": points[-400:]}
    js = "window.ETF_RT = " + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + ";\n"
    open(OUT, "w", encoding="utf-8", newline="\n").write(js)
    total = round(sum(points[-1][k] for k in cats), 1)
    print("写入", OUT, "|", day, points[0]["label"], "-", points[-1]["label"],
          "| 点数", len(points), "| 合计", total, "亿")


if __name__ == "__main__":
    main()
