#!/usr/bin/env python3
"""共享货源 App 后端的请求构造器（只构造和验算，**不发请求**）。

规则全部来自反编译源码（2026-12-15 静态），并用同一次运行里 App 自己发出的请求对拍（verify）：

  URL      CommonUtils.getLinkPath：UUID 非空且 URL 里没有 equipUUID 时，在末尾拼 &equipUUID=… 或 ?equipUUID=…
  体       CommonInterceptor.createRequest：
             POST/PUT 且 Content-Type 是 application/wxt → 加密；否则原样（明文 JSON）
             加密算法看主机：https://gz.aliyizhan.com/ 或 http://gz.aliyizhan.com → AES/ECB/PKCS5 + base64（AesEcbUtils）
                           其它（RetrofitClient 的 aliyizhan.com、OkPost 的 base）→ AES/CBC/PKCS7 原始字节（oksever/AES：
                           PBKDF2-HMAC-SHA1 派生 256 位钥匙，固定盐，固定 IV，不做 base64）
           GET 不带体；方法上有 @Headers(WXT_CONTENT_TYPE) 的 GET 也会带 Content-Type: application/wxt
  头       User-Agent = WebView 的 UA + " okhttp gxhy/<版本>"（存 SP user_agent）
           Cookie = SP 里的 JSESSIONID（appInfo.action 响应的 Set-Cookie 截到第一个分号）
           currency: 1 仅当系统语言不是中文
  响应     Content-Type 子类型是 wxt 时：gz 主机用 ECB 解，其它主机用 CBC 解；明文 JSON 的请求回明文
  登录态   服务端认 JSESSIONID + equipUUID；失效时回 {"success":false,"code":"U1008"}，App 会重新 appInfo.action 再重试（最多 3 次）

用法（仓库根，python -I）：
  python -I -X utf8 scripts/wxt_client.py selftest
  python -I -X utf8 scripts/wxt_client.py verify <运行目录>              # 用运行目录里抓到的请求逐条对拍
  python -I -X utf8 scripts/wxt_client.py build --url <完整URL> [--method POST|GET] [--param k=v ...] [--param-json '{...}']
                                              [--wxt] [--uuid …] [--cookie …] [--ua …] [--non-zh] [--unmask]
  例：build --url "https://gz.aliyizhan.com/market/getMarketArchivesMouthsV2.action?marketCode=gz" --method POST \
           --param-json '{"pageIndex":0,"pageSize":80,"typeId":"","source":"0"}' --wxt --uuid <SP_UUID>
"""
import base64
import hashlib
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wxt_codec as _ecb  # noqa: E402  AES 分组运算与 App 的 ECB 实现（AesEcbUtils）

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

WXT = "application/wxt;charset=UTF-8"
JSON = "application/json; charset=UTF-8"
# oksever/AES.java
CBC_PASS = _ecb._config_bytes("GXHY_CBC_PASS_HEX")
CBC_SALT = _ecb._config_bytes("GXHY_CBC_SALT_HEX", 16)
CBC_IV = _ecb._config_bytes("GXHY_CBC_IV_HEX", 16)
CBC_KEY = hashlib.pbkdf2_hmac("sha1", CBC_PASS, CBC_SALT, 10000, dklen=32)


def is_gz(url):
    return url.startswith("https://gz.aliyizhan.com/") or url.startswith("http://gz.aliyizhan.com")


def _pad(b):
    n = 16 - len(b) % 16
    return b + bytes([n]) * n


def _unpad(b):
    n = b[-1] if b else 0
    return b[:-n] if 1 <= n <= 16 and b[-n:] == bytes([n]) * n else None


def cbc_encrypt(data):
    rk, nr = _ecb.expand_key(list(CBC_KEY))
    out, prev = b"", CBC_IV
    data = _pad(data)
    for i in range(0, len(data), 16):
        prev = bytes(_ecb._enc_block([a ^ b for a, b in zip(data[i:i + 16], prev)], rk, nr))
        out += prev
    return out


def cbc_decrypt(data):
    rk, nr = _ecb.expand_key(list(CBC_KEY))
    out, prev = b"", CBC_IV
    for i in range(0, len(data) - len(data) % 16, 16):
        blk = data[i:i + 16]
        out += bytes(a ^ b for a, b in zip(_ecb._dec_block(list(blk), rk, nr), prev))
        prev = blk
    return _unpad(out)


def encrypt_body(url, text):
    """返回 (bytes, 编码说明)。gz → ECB+base64；其它 → CBC 原始字节。"""
    if is_gz(url):
        return _ecb.encrypt(text).encode("ascii"), "AES/ECB/PKCS5 + base64"
    return cbc_encrypt(text.encode("utf-8")), "AES/CBC/PKCS7 原始字节"


def decrypt_body(url, data):
    """data 是响应体字节；按主机选算法。解不出来返回 None。"""
    if is_gz(url):
        try:
            return _ecb.decrypt(data.decode("ascii").strip())
        except Exception:
            return None
    pt = cbc_decrypt(data)
    return pt.decode("utf-8") if pt is not None else None


def link_path(url, uuid):
    if not uuid or "equipUUID" in url:
        return url
    return url + ("&" if "?" in url else "?") + "equipUUID=" + uuid


def build(method, url, params=None, wxt=False, uuid="", cookie="", ua="", non_zh=False):
    """按 App 的规则拼出一个请求。params 给了且方法允许带体时才有序列化和加密。"""
    method = method.upper()
    url = link_path(url, uuid)
    headers, body = {}, None
    if method in ("POST", "PUT", "PATCH") and params is not None:
        text = params if isinstance(params, str) else json.dumps(params, ensure_ascii=False, separators=(",", ":"))
        if wxt:
            headers["Content-Type"], body = WXT, encrypt_body(url, text)[0]
        else:
            headers["Content-Type"], body = JSON, text
    elif wxt:
        headers["Content-Type"] = WXT                     # GET + @Headers(WXT_CONTENT_TYPE)
    if ua:
        headers["User-Agent"] = ua
    if cookie:
        headers["Cookie"] = cookie
    if non_zh:
        headers["currency"] = "1"
    return {"method": method, "url": url, "headers": headers, "body": body}


def _parse_params(items):
    out = {}
    for it in items:
        if it.startswith("{"):
            out.update(json.loads(it))
            continue
        k, _, v = it.partition("=")
        try:
            out[k] = json.loads(v) if v.lstrip("-").isdigit() else v
        except ValueError:
            out[k] = v
    return out


# ------------------------------------------------------------------ 自测与对拍
def selftest():
    # FIPS-197 C.3：AES-256 单块
    rk, nr = _ecb.expand_key(list(range(32)))
    pt = bytes.fromhex("00112233445566778899aabbccddeeff")
    assert bytes(_ecb._enc_block(list(pt), rk, nr)).hex() == "8ea2b7ca516745bfeafc49904b496089", "AES-256 分组加密不对"
    assert bytes(_ecb._dec_block(list(bytes.fromhex("8ea2b7ca516745bfeafc49904b496089")), rk, nr)) == pt, "AES-256 分组解密不对"
    for n in (1, 15, 16, 17, 100):
        data = bytes(range(256))[:n] * 3
        assert cbc_decrypt(cbc_encrypt(data)) == data, "CBC 往返失败 len=%d" % len(data)
    assert len(CBC_KEY) == 32
    assert link_path("https://gz.aliyizhan.com/a.action?marketCode=gz", "U") == "https://gz.aliyizhan.com/a.action?marketCode=gz&equipUUID=U"
    assert link_path("https://gz.aliyizhan.com/a.action", "U") == "https://gz.aliyizhan.com/a.action?equipUUID=U"
    assert link_path("https://gz.aliyizhan.com/a.action?equipUUID=X", "U") == "https://gz.aliyizhan.com/a.action?equipUUID=X"
    r = build("POST", "https://gz.aliyizhan.com/market/appInfo.action", {"a": "x"}, wxt=True, uuid="U", cookie="JSESSIONID=abc;", ua="UA/1", non_zh=True)
    assert r["headers"] == {"Content-Type": WXT, "User-Agent": "UA/1", "Cookie": "JSESSIONID=abc;", "currency": "1"}
    assert _ecb.decrypt(r["body"].decode()) == '{"a":"x"}'
    assert r["url"].endswith("?equipUUID=U")
    g = build("GET", "https://gz.aliyizhan.com/market/getNowCity.action?marketCode=gz", wxt=True, uuid="U")
    assert g["body"] is None and g["headers"] == {"Content-Type": WXT}
    print("selftest OK：AES-256 已知向量 1/1，CBC 往返 5/5，URL 拼接 3/3，请求形态 3/3")
    return 0


def _mask(s):
    """标识符打码：equipUUID / JSESSIONID 的值，以及 16 位以上、同时含字母和数字的串（密文、UUID）。"""
    s = re.sub(r"((?:equipUUID|JSESSIONID)=)([^\s&\"';]+;?)", lambda m: m.group(1) + m.group(2)[:4] + "…" + m.group(2)[-4:], s)
    return re.sub(r"([A-Za-z0-9+/=_-]{16,})", lambda m: (m.group(1)[:4] + "…" + m.group(1)[-4:]) if re.search(r"\d", m.group(1)) and re.search(r"[A-Za-z]", m.group(1)) else m.group(1), s)


def _sp(run_dir, name):
    """从运行目录的数据备份里读一个 SP 值（没有就返回 None）。"""
    for p in Path(run_dir).rglob("*.xml"):
        try:
            t = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        m = re.search(r'<string name="%s"[^>]*>(.*?)</string>' % re.escape(name), t, re.S)
        if m:
            return m.group(1).replace("&quot;", '"').replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    return None


def verify(run_dir):
    """逐条拿运行目录里 App 自己发的请求来对：URL 规则、体加密、头。"""
    sp_uuid, sp_cookie, sp_ua = _sp(run_dir, "SP_UUID"), _sp(run_dir, "JSESSIONID"), _sp(run_dir, "user_agent")
    checks = {"url": 0, "url_bad": 0, "body_exact": 0, "body_bad": 0, "plain_exact": 0, "plain_bad": 0, "header": 0, "header_bad": 0, "no_ua": 0}
    h2 = {"conns": 0, "frames": 0}            # HTTP/2：请求行被压缩成二进制帧，这里不解析，但要报出来
    uuids, rows = set(), []
    for line in (Path(run_dir) / "events.jsonl").read_text(encoding="utf-8", errors="replace").splitlines():
        if '"ev": "SSLW"' not in line and '"ev":"SSLW"' not in line:
            continue
        ev = json.loads(line)
        if "aliyizhan" not in (ev.get("sni") or ""):
            continue
        head, _, body = (ev.get("body") or "").partition("\r\n\r\n")
        m = re.match(r"^(\w+) (\S+) HTTP/", head)
        if not m:
            h2["frames"] += bool(ev.get("len"))  # 非空又不是 HTTP/1.1 请求行：HTTP/2 的帧
            continue
        method, target = m.groups()
        if method == "PRI":
            h2["conns"] += 1                   # HTTP/2 连接前言；这条连接上的请求都看不懂
            continue
        url = "https://" + ev["sni"] + target
        hm = {k.lower(): v.strip() for k, v in re.findall(r"(?im)^([!#$%&'*+\-.^_`|~0-9A-Za-z]+):[ \t]*(.*?)[ \t]*\r?$", head)}
        q = re.search(r"[?&]equipUUID=([^&\s]+)", target)
        if q:
            uuids.add(q.group(1))
        # 1) URL：去掉 equipUUID 后按规则拼回去应当一字不差
        bare, _, uuid = target.partition("equipUUID=")
        uuid = uuid.split("&", 1)[0] if uuid else ""
        rebuilt = link_path(bare.rstrip("?&") if uuid else bare, uuid)
        checks["url" if rebuilt == target else "url_bad"] += 1
        # 2) 体：按 Content-Type 判断是否加密，再用我方实现对拍
        note = "无体"
        if body.strip():
            if "wxt" in hm.get("content-type", ""):
                pt = decrypt_body(url, body.encode("ascii") if is_gz(url) else body.encode("latin-1"))
                again, how = encrypt_body(url, pt) if pt is not None else (b"", "")
                same = pt is not None and again == body.encode("ascii")
                checks["body_exact" if same else "body_bad"] += 1
                note = "%s：重新加密 %s 线上密文" % (how, "==" if same else "!=")
            else:
                try:
                    same = json.dumps(json.loads(body), ensure_ascii=False, separators=(",", ":")) == body
                except ValueError:
                    same = None
                if same is None:
                    note = "非 JSON 的体（不比对）"
                else:
                    checks["plain_exact" if same else "plain_bad"] += 1
                    note = "明文 JSON：重新序列化 %s" % ("==" if same else "!=")
        # 3) 头：带了 UA 的必须等于 SP 里存的；Cookie 同。UA 为空的是另一条通道（服务发现那两个 GET），单独计数
        want = {}
        has_ua = bool(hm.get("user-agent"))
        if sp_ua and has_ua:
            want["user-agent"] = sp_ua
        if sp_cookie and "cookie" in hm:
            want["cookie"] = sp_cookie
        ok = all(hm.get(k) == v for k, v in want.items())
        checks["header" if ok else "header_bad"] += 1
        if not has_ua:
            checks["no_ua"] += 1
        rows.append((ev.get("t"), method, target.split("?")[0], hm.get("content-type", "-"), "有" if "cookie" in hm else "-", note,
                     "无 UA" if not has_ua else ("一致" if ok else "不一致")))
    ck_name, _, ck_val = (sp_cookie or "-").partition("=")
    print("SP：SP_UUID=%s  %s=%s  user_agent=%s…" % (_mask(sp_uuid or "-"), ck_name, _mask(ck_val), (sp_ua or "-")[:20]))
    print("t      方法 路径                                     Content-Type                    Cookie 体                                头")
    for r in sorted(rows, key=lambda x: x[0] or 0):
        print("%-6s %-4s %-40s %-30s %-6s %-34s %s" % (r[0], r[1], r[2][:40], r[3][:30], r[4], r[5][:34], r[6]))
    print("\nURL 规则 %d/%d，加密体逐字节一致 %d/%d，明文体逐字节一致 %d/%d，请求头一致 %d/%d（其中 %d 条是服务发现、不带 UA）；equipUUID 取值 %d 种%s" % (
        checks["url"], checks["url"] + checks["url_bad"], checks["body_exact"], checks["body_exact"] + checks["body_bad"],
        checks["plain_exact"], checks["plain_exact"] + checks["plain_bad"], checks["header"], checks["header"] + checks["header_bad"],
        checks["no_ua"],
        len(uuids), "" if not uuids or not sp_uuid or uuids == {sp_uuid} else "（与 SP_UUID 不一致）"))
    if h2["conns"] or h2["frames"]:
        print("没对拍到的：HTTP/2 连接 %d 个、二进制帧 %d 条（请求行被压缩，这个脚本不解析；这些请求的路径见 app_api_exchanges.json）" % (h2["conns"], h2["frames"]))
    bad = checks["url_bad"] + checks["body_bad"] + checks["plain_bad"] + checks["header_bad"]
    print("结论：%s" % ("全部一致" if bad == 0 and rows else "有 %d 项不一致" % bad))
    return 0 if bad == 0 and rows else 1


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    if argv[0] == "selftest":
        return selftest()
    if argv[0] == "verify" and len(argv) > 1:
        return verify(argv[1])
    if argv[0] == "build" and "--url" in argv:
        unmask = "--unmask" in argv
        def opt(flag, default=None):
            return argv[argv.index(flag) + 1] if flag in argv and argv.index(flag) + 1 < len(argv) else default
        params = [argv[i + 1] for i, x in enumerate(argv) if x in ("--param", "--param-json") and i + 1 < len(argv)]
        method = opt("--method", "POST" if params else "GET")
        req = build(method, opt("--url"), _parse_params(params) if params else None, "--wxt" in argv,
                    opt("--uuid", ""), opt("--cookie", ""), opt("--ua", ""), "--non-zh" in argv)
        shown = dict(req, url=_mask(req["url"]), body=None if req["body"] is None else _mask(req["body"].decode("latin-1")))
        if unmask:
            shown = dict(req, body=None if req["body"] is None else req["body"].decode("latin-1"))
        print(json.dumps(shown, ensure_ascii=False, indent=1))
        print("（只是构造，没有发送）")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
