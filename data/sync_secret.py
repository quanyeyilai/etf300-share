# -*- coding: utf-8 -*-
# 把 data/users.txt 同步到 GitHub Actions Secret ETF_USERS（用 git 凭据）。
import base64
import json
import subprocess
import sys
import urllib.request

from nacl import encoding, public

REPO = "quanyeyilai/etf300-share"
SECRET_NAME = "ETF_USERS"


def get_token():
    p = subprocess.run(["git", "credential", "fill"],
                       input="protocol=https\nhost=github.com\n\n",
                       capture_output=True, text=True)
    token = None
    for line in p.stdout.splitlines():
        if line.startswith("password="):
            token = line.split("=", 1)[1].strip()
    return token


def api(token, path, data=None, method="GET"):
    url = "https://api.github.com" + path
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, method=method, headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "User-Agent": "etf-share",
        "Content-Type": "application/json",
    })
    try:
        r = urllib.request.urlopen(req, timeout=30)
        return r.status, json.loads(r.read().decode()) if r.status != 204 else {}
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode()[:200]
def main():
    token = get_token()
    if not token:
        print("未取得 git 凭据 token")
        return 1
    content = open("data/users.txt", encoding="utf-8").read()
    n_users = sum(1 for line in content.splitlines()
                  if line.strip() and not line.strip().startswith("#"))
    st, key = api(token, "/repos/%s/actions/secrets/public-key" % REPO)
    if st != 200:
        print("取公钥失败:", st, key)
        return 1
    pk = public.PublicKey(key["key"].encode(), encoding.Base64Encoder())
    sealed = public.SealedBox(pk).encrypt(content.encode())
    st, resp = api(token, "/repos/%s/actions/secrets/%s" % (REPO, SECRET_NAME), {
        "encrypted_value": base64.b64encode(sealed).decode(),
        "key_id": key["key_id"],
    }, method="PUT")
    print("PUT secret:", st, "（201/204 成功）", "共 %d 个账号" % n_users)
    return 0 if st in (201, 204) else 1


if __name__ == "__main__":
    sys.exit(main())
