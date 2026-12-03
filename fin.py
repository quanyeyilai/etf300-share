# -*- coding: utf-8 -*-
"""业绩持续增长股筛选。

口径：最近 8 个已披露报告期中，至少 6 个季度同时满足
  1) 营业总收入同比增长 >= 10%（东财 YSTZ）
  2) 归母净利润同比增长 >= 10%（东财 SJLTZ）
  3) 净利率（归母净利/营收）较去年同期提升 >= 10%
输出 docs/data/fin.js（加密打包并入 bundle.js）。

用法：python fin.py            # 增量（最新报告期每日重抓修正，历史用缓存）
      python fin.py --rebuild  # 清缓存全量抓取（10 个报告期 × 12 页）
"""

import argparse
import datetime as dt
import json
import os
import time
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
WEB_DATA = os.path.join(BASE_DIR, "docs", "data")
CACHE = os.path.join(DATA_DIR, "fin_reports.json")
OUT = os.path.join(WEB_DATA, "fin.js")

UA_DC = {"User-Agent": "Mozilla/5.0", "Referer": "https://data.eastmoney.com/"}
UA_SINA = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn"}

N_QUARTERS = 8    # 评估窗口（最近 8 个报告期）
N_PERIODS = 12    # 拉取期数 = 8 + 4 个对比期
MIN_Q = 6         # 至少满足的季度数
PAGE = 500
TOP = 300

Q_END = {3: "-03-31", 6: "-06-30", 9: "-09-30", 12: "-12-31"}


def log(msg):
    print("[" + dt.datetime.now().strftime("%H:%M:%S") + "] " + msg, flush=True)


def get_json(u, timeout=25, tries=4):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(u, headers=UA_DC)
            return json.loads(urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "ignore"))
        except Exception as exc:
            last = exc
            time.sleep(1.5 * (i + 1))
    raise last


def latest_full_period(today):
    """最新完整披露的报告期（年, 季末月）。一季报4-30、中报8-31、三季报10-31、年报4-30。"""
    m = today.month
    if m in (11, 12) or m <= 4:
        return (today.year if m >= 11 else today.year - 1, 9)
    if m <= 8:
        return (today.year, 3)
    return (today.year, 6)


def period_list(latest, n):
    """从最新完整期往前 n 个季度末日期。"""
    y, q = latest
    out = []
    for _ in range(n):
        out.append("%04d" % y + Q_END[q])
        q -= 3
        if q <= 0:
            q += 12
            y -= 1
    return out


def fetch_period(rd):
    """拉取一个报告期的全部沪深 A 股业绩（业绩报表），返回 {code: {...}}。"""
    out, page = {}, 1
    while page <= 40:
        u = ("https://datacenter-web.eastmoney.com/api/data/v1/get?sortColumns=SECURITY_CODE&sortTypes=1"
             "&pageSize=%d&pageNumber=%d&reportName=RPT_LICO_FN_CPD&columns=ALL"
             "&filter=(REPORTDATE%%3D%%27%s%%27)") % (PAGE, page, rd)
        d = get_json(u)
        res = d.get("result") or {}
        rows = res.get("data") or []
        for x in rows:
            code = x.get("SECURITY_CODE", "")
            if not code[:1] in ("6", "0", "3"):
                continue  # 排除北交所
            out[code] = {"n": x.get("SECURITY_NAME_ABBR", ""),
                         "ind": x.get("PUBLISHNAME") or "",
                         "rev": x.get("TOTAL_OPERATE_INCOME"),
                         "np": x.get("PARENT_NETPROFIT"),
                         "ystz": x.get("YSTZ"), "sjltz": x.get("SJLTZ")}
        total = res.get("count") or 0
        if not rows or len(out) >= total:
            break
        page += 1
        time.sleep(0.25)
    return out


def fetch_universe():
    """全 A 快照（新浪）：代码 -> 现价/PE/PB/总市值元。"""
    out, page, miss = {}, 1, 0
    while page <= 70:
        u = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
             "Market_Center.getHQNodeData?page=%d&num=100&node=hs_a&sort=symbol&asc=1") % page
        try:
            b = urllib.request.urlopen(urllib.request.Request(u, headers=UA_SINA),
                                       timeout=20).read().decode("gbk", "ignore")
            arr = json.loads(b) if b.strip().startswith("[") else []
        except Exception:
            miss += 1
            if miss > 5:
                break
            time.sleep(2)
            continue
        if not arr:
            break
        for x in arr:
            sym = x.get("symbol", "")
            if not sym.startswith(("sh", "sz")):
                continue
            try:
                p = float(x.get("trade"))
            except (TypeError, ValueError):
                continue
            cap, pe, pb = x.get("mktcap"), x.get("per"), x.get("pb")
            out[sym[2:]] = {"p": p,
                            "pe": float(pe) if pe not in (None, "", "-") else None,
                            "pb": float(pb) if pb not in (None, "", "-", 0) else None,
                            "cap": float(cap) * 1e4 if cap not in (None, "", "-") else None}
        page += 1
    log("全 A 快照 %d 只（新浪）" % len(out))
    return out


def q_ok(cur, prev):
    """单个报告期是否三项同比全部增长 ≥10%（营收/归母净利/净利率）。返回 (bool, 项数)。"""
    if not cur or not prev:
        return False, 0
    ok = 0
    # 营业总收入同比（东财增速字段）
    if cur["ystz"] is not None and cur["ystz"] >= 10:
        ok += 1
    # 归母净利润同比
    if cur["sjltz"] is not None and cur["sjltz"] >= 10:
        ok += 1
    # 净利率（归母净利/营收）较去年同期提升至少 10%（相对）
    if (cur["np"] is not None and cur["rev"] and cur["rev"] > 0 and
            prev["np"] is not None and prev["rev"] and prev["rev"] > 0):
        nm_c = cur["np"] / cur["rev"]
        nm_p = prev["np"] / prev["rev"]
        if nm_c >= nm_p * 1.10:
            ok += 1
    return ok == 3, ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild", action="store_true", help="清空财报缓存重新抓取")
    args = ap.parse_args()

    today = dt.date.today()
    latest = latest_full_period(today)
    periods = period_list(latest, N_PERIODS)
    log("最新完整报告期 %s，拉取 %d 期（前 %d 期评估，需去年同期对比）"
        % (periods[0], N_PERIODS, N_QUARTERS))

    cache = {}
    if not args.rebuild and os.path.exists(CACHE):
        try:
            cache = json.load(open(CACHE, encoding="utf-8"))
        except Exception:
            cache = {}

    todo = [p for p in periods if p not in cache] + ([periods[0]] if periods[0] in cache else [])
    if todo:
        log("需抓取 %d 期财报（约 %d 个请求）" % (len(todo), len(todo) * 13))
    for i, rd in enumerate(todo):
        t0 = time.time()
        rows = fetch_period(rd)
        cache[rd] = rows
        log("  %s：%d 只（%.0fs）" % (rd, len(rows), time.time() - t0))
        json.dump({k: cache[k] for k in periods if k in cache},
                  open(CACHE, "w", encoding="utf-8"), ensure_ascii=False)
        if i < len(todo) - 1:
            time.sleep(1)

    uni = fetch_universe()

    # 逐股评估
    results = []
    for code, snap in uni.items():
        marks, gs = [], None
        for j in range(N_QUARTERS):
            cur = cache.get(periods[j], {}).get(code)
            prev = cache.get(periods[j + 4], {}).get(code)
            hit, ok = q_ok(cur, prev)
            marks.append(hit)
            if j == 0 and cur:
                nm_chg = None
                if (cur["np"] is not None and cur["rev"] and cur["rev"] > 0 and
                        prev and prev["np"] is not None and prev["rev"] and prev["rev"] > 0):
                    nm_chg = round(cur["np"] / cur["rev"] * 100 - prev["np"] / prev["rev"] * 100, 2)
                gs = {"rev": cur["ystz"], "np": cur["sjltz"], "nmChg": nm_chg}
        q = sum(marks)
        if q >= MIN_Q:
            results.append({"c": code, "n": cache[periods[0]].get(code, {}).get("n") or "",
                            "p": snap["p"], "pe": snap["pe"], "pb": snap["pb"],
                            "cap": None if snap["cap"] is None else round(snap["cap"] / 1e8, 1),
                            "q": q, "m": marks, "g": gs})
    results.sort(key=lambda r: (-r["q"], -(r["g"] or {}).get("np", -9e9) if r["g"] else -9e9))
    results = results[:TOP]

    payload = {
        "updated": today.strftime("%Y-%m-%d"),
        "meta": {"universe": len(uni), "count": len(results),
                 "periods": periods[:N_QUARTERS], "latest": periods[0],
                 "def": "最近 %d 个报告期中至少 %d 个季度同时满足：营业总收入同比增长>=10%%、"
                        "归母净利润同比增长>=10%%、净利率较去年同期提升>=10%%。"
                        "数据：东财上市公司业绩报表，财报披露后自动更新。"
                        % (N_QUARTERS, MIN_Q)},
        "list": results,
    }
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("window.ETF_FIN = ")
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
        f.write(";")
    log("完成：%d / %d 只满足（输出 %d）-> %s" % (len(results), len(uni), len(results), OUT))


if __name__ == "__main__":
    main()
