# -*- coding: utf-8 -*-
import json, time, urllib.request
UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"}
def get(page):
    u = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
         "Market_Center.getHQNodeData?page=%d&num=100&sort=amount&asc=0&node=etf_hq_fund") % page
    for i in range(5):
        try:
            t = urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=20).read().decode("gbk", "ignore")
            return json.loads(t)
        except Exception:
            if i == 4: return []
            time.sleep(3 + i * 3)
items = []
for page in range(1, 22):
    rows = get(page)
    if not rows: break
    items.extend(rows)
    time.sleep(0.3)

KEYS = {"上证50": "上证50", "沪深300": "沪深300", "中证500": "中证500",
        "中证1000": "中证1000", "中证2000": "中证2000",
        "创业板": "创业板", "科创50": "科创50"}
all_c = {k: [] for k in KEYS}
for x in items:
    name = x.get("name", "") or ""
    sym = x.get("symbol", "") or ""
    if not sym.startswith(("sh", "sz")): continue
    if "价值" in name or "成长" in name: continue
    for k in KEYS:
        if k not in name: continue
        if k == "创业板" and not (name.startswith("创业板") or name.startswith("创业ETF") or name == "创业"):
            continue
        if k == "科创50" and "科创创业" in name: continue
        if k in ("创业板",) and any(t in name for t in ("AI", "HX", "TH", "TF", "增强", "五零", "100")):
            continue
        all_c[k].append(sym)
        break
out = {}
for k, syms in all_c.items():
    out[k] = {"all": syms, "std": [s for s in syms if "增强" not in s]}
    print(k, "all", len(syms), "std", len(out[k]["std"]))
json.dump(out, open("data/broadbase_etfs.json", "w"), ensure_ascii=False)
js = "window.ETF_BROADBASE = " + json.dumps(out, ensure_ascii=False, separators=(",", ":")) + ";"
open("docs/data/broadbase.js", "w", encoding="utf-8").write(js)
print("broadbase.js", len(js), "bytes")
