# -*- coding: utf-8 -*-
# 业绩反转股 + 行业景气反转筛选（复用 fin.py 财报缓存与新浪快照）。
# 个股反转：A 扭亏为盈；B 连续2季营收下滑后最新季营收同比>=20%且净利转正；
#           C 营收同比连续2季上行且最新转正、净利同比>0。
# 行业景气反转：行业营收同比中位数转正或连续2季上行，
#           且亏损面较2季前收窄>=3个百分点（产能出清信号）。
# 输出 docs/data/rev.js（加密打包并入 bundle.js）。

import datetime as dt
import json
import os
import statistics

import fin

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
WEB_DATA = os.path.join(BASE_DIR, "docs", "data")
CACHE = os.path.join(DATA_DIR, "fin_reports.json")
OUT = os.path.join(WEB_DATA, "rev.js")

N_LOOK = 6
N_IND = 3
TOP = 300


def log(msg):
    print("[" + dt.datetime.now().strftime("%H:%M:%S") + "] " + msg, flush=True)


def main():
    cache = json.load(open(CACHE, encoding="utf-8"))
    periods = sorted(cache.keys(), reverse=True)
    log("财报缓存 %d 期（%s ~ %s）" % (len(periods), periods[-1], periods[0]))

    # 行业映射：取最新报告期的 ind 字段（fin.py 每日重抓最新期已维护）
    indm = {}
    for c, r in cache[periods[0]].items():
        if r.get("ind"):
            indm[c] = r["ind"]
    log("行业映射 %d 只" % len(indm))

    uni = fin.fetch_universe()

    revs = []
    for code, snap in uni.items():
        seq = [cache[p].get(code) for p in periods[:N_LOOK]]
        if not seq[0]:
            continue
        g = [s.get("ystz") if s else None for s in seq]
        n = [s.get("sjltz") if s else None for s in seq]
        np_ = [s.get("np") if s else None for s in seq]
        typs = []
        if (np_[0] is not None and np_[0] > 0 and
                ((seq[1] and np_[1] is not None and np_[1] < 0) or
                 (seq[4] and np_[4] is not None and np_[4] < 0))):
            typs.append("扭亏")
        if (g[0] is not None and g[1] is not None and g[2] is not None and
                g[2] < 0 and g[1] < 0 and g[0] >= 20 and
                n[0] is not None and n[0] > 0):
            typs.append("增速反转")
        if (g[0] is not None and g[1] is not None and g[2] is not None and
                g[0] > g[1] > g[2] and g[0] > 0 and
                n[0] is not None and n[0] > 0):
            typs.append("逐季改善")
        if not typs:
            continue
        revs.append({"c": code, "n": seq[0].get("n") or "",
                     "ind": indm.get(code, "-"), "typ": "/".join(typs),
                     "g": {"rev": g[0], "np": n[0], "p1": g[1], "p2": g[2]},
                     "p": snap["p"], "pe": snap["pe"], "pb": snap["pb"],
                     "cap": None if snap["cap"] is None else round(snap["cap"] / 1e8, 1)})
    revs.sort(key=lambda r: -(r["g"]["np"] if r["g"]["np"] is not None else -9e9))
    revs = revs[:TOP]
    log("个股反转：%d 只" % len(revs))
    groups = {}
    for code, ind in indm.items():
        groups.setdefault(ind, []).append(code)
    inds = []
    for ind, codes in sorted(groups.items()):
        mrev, mnp, loss = [], [], []
        for p in periods[:N_IND]:
            rows = [cache[p].get(c) for c in codes if cache[p].get(c)]
            ys = [r["ystz"] for r in rows if r.get("ystz") is not None]
            sj = [r["sjltz"] for r in rows if r.get("sjltz") is not None]
            npv = [r["np"] for r in rows if r.get("np") is not None]
            mrev.append(statistics.median(ys) if len(ys) >= 8 else None)
            mnp.append(statistics.median(sj) if len(sj) >= 8 else None)
            loss.append((sum(1 for v in npv if v < 0) / len(npv) * 100)
                        if len(npv) >= 8 else None)
        if mrev[0] is None or mrev[1] is None:
            continue
        up = ((mrev[2] is not None and mrev[0] > mrev[1] > mrev[2]) or
              (mrev[1] is not None and mrev[1] < 0 < mrev[0]))
        loss_ok = (loss[0] is not None and loss[2] is not None and
                   loss[2] - loss[0] >= 3)
        cnt = sum(1 for r in revs if r["ind"] == ind)
        inds.append({"ind": ind, "cnt": len(codes), "nRev": cnt,
                     "mrev": mrev[0], "mrev1": mrev[1],
                     "mnp": mnp[0], "loss": loss[0], "loss2": loss[2],
                     "hit": bool(up and loss_ok)})
    inds.sort(key=lambda x: (not x["hit"],
                             -((x["mrev"] or -9e9) - (x["mrev1"] or -9e9))))
    n_hit = sum(1 for x in inds if x["hit"])
    log("行业 %d 个，反转行业 %d 个" % (len(inds), n_hit))
    payload = {
        "updated": dt.date.today().strftime("%Y-%m-%d"),
        "meta": {"universe": len(uni), "nRev": len(revs),
                 "indCount": len(inds), "indHit": n_hit,
                 "latest": periods[0],
                 "def": "个股反转：扭亏为盈 / 连续2季营收下滑后最新季营收同比>=20%且净利转正 / "
                        "营收同比连续2季上行且最新转正。行业反转：营收增速中位数转正或连续上行，"
                        "且亏损面较2季前收窄>=3个百分点（产能出清信号）。数据：东财业绩报表，每日更新。"},
        "inds": inds,
        "list": revs,
    }
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("window.ETF_REV = ")
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
        f.write(";")
    log("完成 -> %s" % OUT)


if __name__ == "__main__":
    main()
