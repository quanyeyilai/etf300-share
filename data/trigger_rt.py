# -*- coding: utf-8 -*-
import base64, json, subprocess, time, urllib.request
p = subprocess.run(["git", "credential", "fill"], input="protocol=https\nhost=github.com\n\n", capture_output=True, text=True)
token = next((l.split("=",1)[1] for l in p.stdout.splitlines() if l.startswith("password=")), None)
if not token:
    print("no token"); raise SystemExit
H = {"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json", "User-Agent": "etf-share", "Content-Type": "application/json"}
def api(path, data=None):
    req = urllib.request.Request("https://api.github.com" + path, data=json.dumps(data).encode() if data else None, headers=H, method="POST" if data else "GET")
    try:
        r = urllib.request.urlopen(req, timeout=30)
        return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:200]
st, resp = api("/repos/quanyeyilai/etf300-share/actions/workflows/rt.yml/dispatches", {"ref": "main"})
print("dispatch:", st, resp if st >= 300 else "已触发")
time.sleep(8)
st, runs = api("/repos/quanyeyilai/etf300-share/actions/workflows/rt.yml/runs?per_page=1")
if st == 200 and runs.get("workflow_runs"):
    r = runs["workflow_runs"][0]
    print("run:", r["id"], "status:", r["status"], "conclusion:", r["conclusion"])
