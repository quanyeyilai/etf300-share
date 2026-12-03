# -*- coding: utf-8 -*-
"""月线低位股筛选。

口径
----
- 月线低位：某月收盘价处于近 36 个月价格区间的下 1/3（相对位置 <= 0.33），
  且距 36 个月最高收盘回撤 >= 40%。
- 持续：从当前往回连续 >= 6 个月满足低位条件（当月用最新价判定）。
- 数据：东方财富月 K（前复权），全 A 股。

运行策略
--------
- 每月第一次运行：全量抓取全部 A 股月线（约几分钟），缓存到 data/stocks_monthly.json。
- 其余日子：只拉全 A 快照（约 25 页请求，秒级），当月价格用最新价拼接。
"""

import concurrent.futures
import datetime as dt
import json
import os
import time
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(BASE, "data", "stocks_monthly.json")
OUT = os.path.join(BASE, "docs", "data", "stocks.js")

UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}
UA_SINA = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn"}
WORKERS = 8
WIN = 72          # 窗口：72 个月
POS_MAX = 0.25    # 相对位置上限（区间下 1/4）
DRAWDOWN = 0.80   # 距窗口最高点最小回撤
MIN_MONTHS = 6    # 至少连续低位月数
TOP = 300         # 输出条数上限


def log(m):
    print("[%s] %s" % (dt.datetime.now().strftime("%H:%M:%S"), m))


def get_json(url, timeout=20):
    """重试 + 镜像域名轮换（push2 系列有 1./33. 等数字前缀镜像）。"""
    last = None
    for i in range(6):
        u = url
        if i > 0 and "push2.eastmoney" in url:
            u = url.replace("push2.eastmoney", "%d.push2.eastmoney" % (i % 3 + 1), 1)
        try:
            return json.loads(urllib.request.urlopen(
                urllib.request.Request(u, headers=UA), timeout=timeout).read().decode("utf-8", "ignore"))
        except Exception as e:
            last = e
            time.sleep(1.5 + i)
    raise last


def fetch_universe():
    """全 A 股快照（新浪）：代码 -> (名称, 现价, PE, PB, 总市值元)。"""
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
                continue  # 排除北交所，与月线抓取口径一致
            try:
                p = float(x.get("trade"))
            except (TypeError, ValueError):
                continue  # 停牌无现价
            cap, pe, pb = x.get("mktcap"), x.get("per"), x.get("pb")
            out[sym[2:]] = {"n": x.get("name", ""), "p": p,
                            "pe": float(pe) if pe not in (None, "", "-") else None,
                            "pb": float(pb) if pb not in (None, "", "-", 0) else None,
                            "cap": float(cap) * 1e4 if cap not in (None, "", "-") else None}
        page += 1
    log("全 A 快照 %d 只（新浪，%d 页）" % (len(out), page - 1))
    return out


def fetch_monthly(code):
    """单只股票月线（前复权，腾讯）：[(YYYY-MM, 收盘)]。"""
    sym = ("sh" if code.startswith("6") else "sz") + code
    u = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=%s,month,,,%d,qfq" % (sym, WIN + 6)
    try:
        d = get_json(u, timeout=15)
        node = (d.get("data") or {}).get(sym) or {}
        rows = node.get("qfqmonth") or node.get("month") or []
        return code, [(r[0][:7], float(r[2])) for r in rows if len(r) >= 3]
    except Exception:
        return code, []


def is_low(prices):
    """窗口内最后一个价是否处于低位。"""
    if len(prices) < 12:
        return False
    w = prices[-WIN:]
    hi, lo = max(w), min(w)
    if hi <= 0 or hi <= lo:
        return False
    p = w[-1]
    return p <= hi * (1 - DRAWDOWN) and (p - lo) / (hi - lo) <= POS_MAX


def main():
    today = dt.date.today()
    cur_month = today.strftime("%Y-%m")

    cache = {}
    if os.path.exists(CACHE):
        try:
            cache = json.load(open(CACHE, encoding="utf-8"))
        except Exception:
            cache = {}
    last_full = (cache.get("meta") or {}).get("last_full", "")
    prev_month = (today.replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m")
    need_rebuild = last_full < prev_month or not cache.get("s")

    # 每周刷新：非周一且月线缓存有效时跳过（stocks.js 保持本周一的版本）
    if not need_rebuild and today.weekday() != 0:
        log("每周刷新模式：非周一且月线缓存有效（完整月至 %s），跳过" % last_full)
        return

    uni = fetch_universe()
    log("全 A 快照 %d 只" % len(uni))

    if need_rebuild:
        log("抓取全部 A 股月线（约 2-5 分钟，每月一次）")
        mc = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as ex:
            futs = [ex.submit(fetch_monthly, c) for c in uni]
            for i, f in enumerate(concurrent.futures.as_completed(futs)):
                code, rows = f.result()
                if rows:
                    mc[code] = rows
                if (i + 1) % 500 == 0:
                    log("  %d / %d" % (i + 1, len(uni)))
        # 最后一个月为当月（进行中），剔除后缓存完整月
        s = {}
        for code, rows in mc.items():
            full = [(m, v) for m, v in rows if m < cur_month]
            if len(full) >= 12:
                s[code] = full[-WIN:]
        cache = {"meta": {"last_full": prev_month, "updatedAt": today.strftime("%Y-%m-%d")},
                 "s": {c: [v for _, v in rows] for c, rows in s.items()}}
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        json.dump(cache, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False)
        log("月线缓存完成 %d 只（完整月至 %s）" % (len(cache["s"]), prev_month))
    else:
        log("月线缓存有效（完整月至 %s），仅更新快照" % last_full)

    # 组装判定序列：完整月收盘 + 当月最新价
    result = []
    for code, info in uni.items():
        closes = cache["s"].get(code)
        if not closes or len(closes) < 12:
            continue
        series = closes + [info["p"]]
        # 从当前往回数连续低位月
        m = 0
        for i in range(len(series), 0, -1):
            if is_low(series[:i]):
                m += 1
            else:
                break
        if m < MIN_MONTHS:
            continue
        w = series[-WIN:]
        hi = max(w)
        dd = (1 - info["p"] / hi) * 100
        lo = min(w)
        pos = (info["p"] - lo) / (hi - lo) * 100 if hi > lo else 0
        cap = info.get("cap")
        result.append({"c": code, "n": info["n"], "p": info["p"],
                       "m": m, "dd": round(dd, 1), "pos": round(pos, 1),
                       "cap": round(cap / 1e8, 1) if isinstance(cap, (int, float)) else None,
                       "pe": info.get("pe") if isinstance(info.get("pe"), (int, float)) else None,
                       "pb": info.get("pb") if isinstance(info.get("pb"), (int, float)) else None})

    result.sort(key=lambda x: (-x["m"], -x["dd"]))
    payload = {"meta": {"updatedAt": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        "universe": len(uni), "count": len(result),
                        "latest": cur_month,
                        "def": "月线低位 = 收盘价处于近72个月价格区间下1/4且距区间高点回撤≥80%；持续 = 连续≥6个月（当月按最新价判定）。数据：腾讯月K前复权，每周一刷新（月初重建月线时同步更新）。"},
               "list": result[:TOP]}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    open(OUT, "w", encoding="utf-8").write(
        "window.ETF_STOCKS = " + json.dumps(payload, ensure_ascii=False) + ";\n")
    log("完成：共 %d 只满足条件，输出前 %d 条" % (len(result), min(len(result), TOP)))


if __name__ == "__main__":
    main()
