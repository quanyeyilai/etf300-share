# -*- coding: utf-8 -*-
"""抓取科创50系列ETF年报「前十名份额持有人」中的国家队（汇金/证金等）持仓。

数据来源：基金年度报告 §9.2 期末上市基金前十名持有人（每年 3 月底披露上年末数据）。
补充：天天基金 F10「持有人结构」接口（机构持有比例，年报/中报口径）。

输出：docs/data/national.js（明文，随后由 protect.js 加密进 bundle.js）
缓存：data/national.json（已解析过的报告期，避免重复下载 PDF）
"""

import io
import json
import os
import re
import datetime as dt
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
ARCHIVE = os.path.join(BASE, "data", "national.json")
OUT = os.path.join(BASE, "docs", "data", "national.js")

UA = {"User-Agent": "Mozilla/5.0", "Referer": "http://fundf10.eastmoney.com/jjgg_588000_3.html"}

# 科创50 系列 ETF（华泰柏瑞/国联安/华安等年报前十名单中无国家队，一并抓取用于对比）
ETFS = [
    ("588080", "科创50ETF易方达"),
    ("588000", "科创50ETF华夏"),
    ("588090", "科创50ETF华泰柏瑞"),
    ("588180", "科创50ETF国联安"),
    ("588280", "科创50ETF华安"),
]

# 国家队关键词
KEYS = ["中央汇金", "汇金", "中国证券金融", "证金", "国新投资", "诚通"]

MAX_ANNUALS = 6  # 每只 ETF 最多取最近 6 份年报


def log(msg):
    print("[%s] %s" % (dt.datetime.now().strftime("%H:%M:%S"), msg))


def get(url, timeout=60):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read()


def load_archive():
    if os.path.exists(ARCHIVE):
        try:
            return json.load(open(ARCHIVE, encoding="utf-8"))
        except Exception:
            pass
    return {}


def fetch_annuals(code):
    """该 ETF 的年报列表：[(公告ID, 发布日期, 报告期)]，标题含「年度报告」。"""
    b = get("https://api.fund.eastmoney.com/f10/JJGG?fundcode=%s&pageIndex=1&pageSize=30&type=3" % code)
    d = json.loads(b.decode("utf-8", "ignore"))
    out = []
    for x in d.get("Data") or []:
        t = x["TITLE"]
        if "年度报告" not in t:
            continue
        m = re.search(r"(\d{4})\s*年年度报告", t)
        if not m:
            continue
        out.append((x["ID"], x["PUBLISHDATEDesc"], "%s-12-31" % m.group(1)))
    return out[:MAX_ANNUALS]


def parse_top_holders(pdf_bytes):
    """解析年报 §9.2 前十名持有人表，返回 [(持有人, 份额(份), 占比%)]；无表返回 None。"""
    from pypdf import PdfReader
    r = PdfReader(io.BytesIO(pdf_bytes))
    rows = []
    started = False
    for p in r.pages:
        t = p.extract_text() or ""
        for line in t.splitlines():
            s = line.strip()
            if not s or "..." in s:  # 跳过目录点线行
                continue
            if not started:
                if "前十名持有人" in s and "期末" in s:
                    started = True
                continue
            if s.startswith("§") or re.match(r"^1[01]\.\d", s) or "基金份额持有人大会" in s:
                return rows if rows else None
            m = re.match(r"^(\d{1,2})\s+(.+?)\s+([\d,]+\.\d{2})\s+([\d.]+)%", s)
            if m and "持有人名称" not in m.group(2):
                rows.append((m.group(2), float(m.group(3).replace(",", "")), float(m.group(4))))
    return rows if rows else None


def fetch_cyrjg(code):
    """持有人结构：[(报告期, 机构比例%, 总份额亿份)]，年报/中报口径。"""
    b = get("https://fundf10.eastmoney.com/FundArchivesDatas.aspx?type=cyrjg&code=%s&rt=0.123" % code)
    t = b.decode("utf-8", "ignore")
    rows = []
    for m in re.finditer(
            r"<tr><td>([\d-]+)</td><td class='tor'>([\d.]+)%</td><td class='tor'>[\d.]+%</td>"
            r"<td class='tor'>[\d.]+%</td><td class='tor'>([\d,\.]+)</td>", t):
        date, inst, total = m.group(1), float(m.group(2)), float(m.group(3).replace(",", ""))
        rows.append((date, inst, total))
    return rows


def main():
    archive = load_archive()
    changed = False
    result = []

    for code, name in ETFS:
        anns = fetch_annuals(code)
        log("%s %s 年报 %d 份" % (code, name, len(anns)))
        node = archive.setdefault(code, {"name": name, "done": {}, "cyrjg": [], "anns": {}})
        if node.get("name") != name:
            node["name"] = name

        for aid, pub, period in anns:
            if aid in node["done"]:
                continue
            log("  下载年报 %s (%s)" % (pub, period))
            try:
                raw = get("https://pdf.dfcfw.com/pdf/H2_%s_1.pdf" % aid, timeout=120)
            except Exception as e:
                log("  下载失败 %s" % e)
                continue
            rows = parse_top_holders(raw)
            if rows is None:
                log("  未找到前十名持有人表")
                node["done"][aid] = {"period": period, "pub": pub, "rows": 0}
            else:
                nat = [x for x in rows if any(k in x[0] for k in KEYS)]
                node["anns"][period] = {"pub": pub, "top": rows[:14],
                                        "national": [{"n": n, "s": s / 1e8, "p": p}
                                                     for n, s, p in nat]}
                node["done"][aid] = {"period": period, "pub": pub, "rows": len(rows)}
                log("  前十持有人 %d 条，国家队 %d 条" % (len(rows), len(nat)))
            changed = True

        cy = fetch_cyrjg(code)
        if cy != node.get("cyrjg"):
            node["cyrjg"] = cy
            changed = True
        result.append((code, node))

    if changed:
        os.makedirs(os.path.dirname(ARCHIVE), exist_ok=True)
        json.dump(archive, open(ARCHIVE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        log("缓存已更新")

    # 组装输出
    list_out = []
    for code, node in result:
        series = []
        for period, v in sorted(node.get("anns", {}).items(), reverse=True):
            series.append({"period": period, "pub": v["pub"], "holders": v["national"],
                           "top": v["top"][:10]})
        # 最新年报期的机构比例与总份额（cyrjg 对齐报告期）
        inst = None
        if series:
            for d, p, tot in node.get("cyrjg", []):
                if d == series[0]["period"]:
                    inst = {"date": d, "pct": p, "total": tot}
                    break
        list_out.append({"code": code, "name": node["name"],
                         "inst": inst, "series": series})

    payload = {"meta": {"updatedAt": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        "source": "基金年度报告披露的期末前十名份额持有人；每年 3 月底披露上年末数据，一年更新一次；机构持有比例来自持有人结构（年报/中报口径）"},
               "list": list_out}

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    open(OUT, "w", encoding="utf-8").write("window.ETF_NATIONAL = " +
                                           json.dumps(payload, ensure_ascii=False) + ";\n")
    log("完成 national.js")

    # 摘要
    for item in list_out:
        if item["series"] and item["series"][0]["holders"]:
            cur = item["series"][0]
            s = sum(h["s"] for h in cur["holders"])
            p = sum(h["p"] for h in cur["holders"])
            log("%s %s %s: 国家队 %.2f 亿份（%.2f%%）" %
                (item["code"], item["name"], cur["period"], s, p))
        else:
            log("%s %s: 前十持有人中无国家队" % (item["code"], item["name"]))


if __name__ == "__main__":
    main()
