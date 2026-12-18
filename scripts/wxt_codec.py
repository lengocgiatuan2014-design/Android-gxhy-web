#!/usr/bin/env python3
"""共享货源 3.4.8 的 App 接口编解码（Content-Type: application/wxt），只用标准库、不依赖第三方包。
AES 整块运算走系统自带的加密库（见 _native()）：Windows 上是 bcrypt.dll，Linux / macOS 上是 libcrypto（OpenSSL）；拿不到库时走文件后面的纯 Python AES。

对应反编译源码（decompiled/unpacked_verify_*/…/com/fengnanwlkj/gongxiangApp/）：
  util/AesEcbUtils.java      AES/ECB/PKCS5Padding + 固定 16 字节密钥，结果 base64 后去掉换行；解密同理
  oksever/base/CommonInterceptor.java
                             请求：contentType 子类型是 wxt 且 URL 以 https://gz.aliyizhan.com 开头 → 整个请求体换成 AesEcbUtils.encrypt(明文)
                             响应：同条件下 base64 → AesEcbUtils.decrypt
                             另外 CommonUtils.getLinkPath 会把 equipUUID 拼到 URL 上，并把明文写进 logcat（tag retrofit_response）
  （其他主机上的 wxt 走 oksever/AES.java：PBKDF2WithHmacSHA1 + AES/CBC/PKCS7，不在本脚本范围。）

用法（仓库根，python -I）：
  python -I scripts/wxt_codec.py decrypt <base64 密文>
  python -I scripts/wxt_codec.py encrypt  <明文>
  python -I scripts/wxt_codec.py verify   <运行目录>          # 用一次首启抓到的数据对拍（看下方 verify() 的注释）
  python -I scripts/wxt_codec.py dump     <运行目录> [--mask] # 从 logcat 里把 App 接口的明文请求 / 响应整理成 app_api_exchanges.json
"""
import base64
import os
import json
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

def _config_bytes(name, size=None):
    raw = os.environ.get(name)
    if not raw:
        raise SystemExit(f"Missing private configuration: {name}. See README.md.")
    try:
        value = bytes.fromhex(raw)
    except ValueError:
        raise SystemExit(f"Invalid hexadecimal value for {name}.") from None
    if not value or (size is not None and len(value) != size):
        raise SystemExit(f"Invalid length for {name}.")
    return value


KEY = _config_bytes("GXHY_ECB_KEY_HEX", 16)


# ------------------------------------------------------------------ 最小 AES（只做 ECB 单块，支持 128/192/256 位密钥）
def _gmul(a, b):
    r = 0
    for _ in range(8):
        if b & 1:
            r ^= a
        b >>= 1
        a <<= 1
        if a & 0x100:
            a ^= 0x11b
    return r


def _build_sbox():
    box = []
    for x in range(256):
        v = 0 if x == 0 else next(y for y in range(1, 256) if _gmul(x, y) == 1)
        s, r = v, v
        for _ in range(4):
            r = ((r << 1) | (r >> 7)) & 0xff
            s ^= r
        box.append(s ^ 0x63)
    inv = [0] * 256
    for i, s in enumerate(box):
        inv[s] = i
    return box, inv


SBOX, INV_SBOX = _build_sbox()


def expand_key(key):
    nk = len(key) // 4
    nr = nk + 6
    w = [list(key[4 * i:4 * i + 4]) for i in range(nk)]
    rcon = 1
    for i in range(nk, 4 * (nr + 1)):
        t = list(w[i - 1])
        if i % nk == 0:
            t = t[1:] + t[:1]
            t = [SBOX[b] for b in t]
            t[0] ^= rcon
            rcon = _gmul(rcon, 2)
        elif nk > 6 and i % nk == 4:
            t = [SBOX[b] for b in t]
        w.append([a ^ b for a, b in zip(w[i - nk], t)])
    return [sum(w[4 * r:4 * r + 4], []) for r in range(nr + 1)], nr


def _shift(s, inv=False):
    out = [0] * 16
    for r in range(4):
        for c in range(4):
            if inv:
                out[r + 4 * ((c + r) % 4)] = s[r + 4 * c]
            else:
                out[r + 4 * c] = s[r + 4 * ((c + r) % 4)]
    return out


def _mix(s, inv=False):
    co = (14, 11, 13, 9) if inv else (2, 3, 1, 1)
    out = [0] * 16
    for c in range(4):
        a = s[4 * c:4 * c + 4]
        for r in range(4):
            out[4 * c + r] = (_gmul(a[0], co[(0 - r) % 4]) ^ _gmul(a[1], co[(1 - r) % 4])
                              ^ _gmul(a[2], co[(2 - r) % 4]) ^ _gmul(a[3], co[(3 - r) % 4]))
    return out


def _add(s, k):
    return [a ^ b for a, b in zip(s, k)]


def _enc_block(block, rk, nr):
    s = _add(block, rk[0])
    for rnd in range(1, nr):
        s = [SBOX[b] for b in s]
        s = _shift(s)
        s = _mix(s)
        s = _add(s, rk[rnd])
    s = [SBOX[b] for b in s]
    s = _shift(s)
    return _add(s, rk[nr])


def _dec_block(block, rk, nr):
    s = _add(block, rk[nr])
    for rnd in range(nr - 1, 0, -1):
        s = _shift(s, True)
        s = [INV_SBOX[b] for b in s]
        s = _add(s, rk[rnd])
        s = _mix(s, True)
    s = _shift(s, True)
    s = [INV_SBOX[b] for b in s]
    return _add(s, rk[0])


def _run_pure(data, key, dec):
    """纯 Python 的整块运算（每 16 字节一组）。慢，留作回退和对照"""
    rk, nr = expand_key(key)
    out = bytearray()
    for i in range(0, len(data), 16):
        out += bytes((_dec_block if dec else _enc_block)(list(data[i:i + 16]), rk, nr))
    return bytes(out)


# ------------------------------------------------------------------ 整块运算走系统加密库
# 2026-12-16：纯 Python 解 100 KB 要 3 秒多，商家列表、评价这类大响应要 7–9 秒。Windows 自带的加密库（bcrypt.dll）
# 解同样的数据不到 1 毫秒，结果逐字节一致（下面的自测两者对拍，不一致就关掉系统库、回到纯 Python）。
# 不装第三方包：只用标准库 ctypes。拿不到系统库或调用失败时自动走纯 Python。
# 2026-12-17：Linux 上没有 bcrypt，改调系统自带的 libcrypto（OpenSSL，Python 的 ssl 模块链接的就是它），见 _libcrypto()。
# 服务器上纯 Python 解 100 KB 要 9–15 秒，libcrypto 是 0.02–0.08 毫秒；三台服务器（OpenSSL 1.1.1k 和 3.0.13）上和纯 Python 逐字节一致。
_NATIVE = None


def _native():
    """返回 (key, data, dec) -> bytes 的整块函数；用不了就返回 None"""
    global _NATIVE
    if _NATIVE is not None:
        return _NATIVE or None
    if sys.platform != "win32":
        try:
            _NATIVE = _libcrypto()
        except Exception:
            _NATIVE = False
        return _NATIVE or None
    try:
        import ctypes
        import ctypes.wintypes as wt
        import struct

        dll = ctypes.WinDLL("bcrypt")
        u8p, U = ctypes.POINTER(ctypes.c_ubyte), wt.ULONG
        dll.BCryptOpenAlgorithmProvider.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_wchar_p, ctypes.c_wchar_p, U]
        dll.BCryptSetProperty.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, u8p, U, U]
        dll.BCryptGetProperty.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, u8p, U, ctypes.POINTER(U), U]
        dll.BCryptImportKey.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_void_p), u8p, U, u8p, U, U]
        for name in ("BCryptOpenAlgorithmProvider", "BCryptSetProperty", "BCryptGetProperty", "BCryptImportKey", "BCryptEncrypt", "BCryptDecrypt"):
            getattr(dll, name).restype = U
        for name in ("BCryptEncrypt", "BCryptDecrypt"):
            getattr(dll, name).argtypes = [ctypes.c_void_p, u8p, U, ctypes.c_void_p, ctypes.c_void_p, U, u8p, U, ctypes.POINTER(U), U]

        alg = ctypes.c_void_p()
        mode = ctypes.create_unicode_buffer("ChainingModeECB")
        objlen, got = U(0), U(0)
        ok = dll.BCryptOpenAlgorithmProvider(ctypes.byref(alg), "AES", None, 0) == 0
        ok = ok and dll.BCryptSetProperty(alg, "ChainingMode", ctypes.cast(mode, u8p), ctypes.sizeof(mode), 0) == 0
        ok = ok and dll.BCryptGetProperty(alg, "ObjectLength", ctypes.cast(ctypes.byref(objlen), u8p), ctypes.sizeof(objlen), ctypes.byref(got), 0) == 0 and objlen.value > 0
        if not ok:
            raise OSError("bcrypt 初始化失败")
        keep = [alg, mode]                        # 句柄和缓冲区要一直活着：密钥销毁之前不能被回收
        handles = {}

        def key_handle(key):
            if key not in handles:
                blob = ctypes.create_string_buffer(struct.pack("<III", 0x4d42444b, 1, len(key)) + key, 12 + len(key))   # BCRYPT_KEY_DATA_BLOB
                obj = ctypes.create_string_buffer(objlen.value)
                hk = ctypes.c_void_p()
                rc = dll.BCryptImportKey(alg, None, "KeyDataBlob", ctypes.byref(hk), ctypes.cast(obj, u8p), objlen.value, ctypes.cast(blob, u8p), 12 + len(key), 0)
                if rc != 0:
                    raise OSError("BCryptImportKey 失败：%#x" % rc)
                keep.extend([blob, obj, hk])
                handles[key] = hk
            return handles[key]

        def transform(key, data, dec):
            src = ctypes.create_string_buffer(data, len(data))
            out = ctypes.create_string_buffer(len(data))
            n = U(0)
            fn = dll.BCryptDecrypt if dec else dll.BCryptEncrypt
            rc = fn(key_handle(key), ctypes.cast(src, u8p), len(data), None, None, 0, ctypes.cast(out, u8p), len(data), ctypes.byref(n), 0)
            if rc != 0 or n.value != len(data):
                raise OSError("%s 失败：%#x" % ("BCryptDecrypt" if dec else "BCryptEncrypt", rc))
            return out.raw[:n.value]

        _NATIVE = transform
    except Exception:
        _NATIVE = False
    return _NATIVE or None


def _libcrypto():
    """Linux / macOS：系统自带的 libcrypto（OpenSSL / LibreSSL）做整块 AES/ECB。找不到库或缺函数就抛异常，_native() 收到后回到纯 Python。
    用 EVP 接口：一次 EVP_CipherUpdate 算完整块数据，ECB 不用 IV；填充由 encrypt / decrypt 自己做（PKCS5），所以把库里的填充关掉。"""
    import ctypes
    import ctypes.util

    names = ("libcrypto.dylib",) if sys.platform == "darwin" else ("libcrypto.so.3", "libcrypto.so.1.1", "libcrypto.so.1.0.0", "libcrypto.so.10", "libcrypto.so")
    dll = None
    for name in names:
        try:
            dll = ctypes.CDLL(name)
            break
        except OSError:
            continue
    if dll is None:
        dll = ctypes.CDLL(ctypes.util.find_library("crypto") or "libcrypto.so")   # find_library 找不到时返回 None，交给 CDLL 去报错
    v, i = ctypes.c_void_p, ctypes.c_int
    dll.EVP_CIPHER_CTX_new.restype = v
    dll.EVP_CIPHER_CTX_free.argtypes = [v]
    dll.EVP_CipherInit_ex.argtypes = [v, v, v, v, v, i]
    dll.EVP_CIPHER_CTX_set_padding.argtypes = [v, i]
    dll.EVP_CipherUpdate.argtypes = [v, v, ctypes.POINTER(i), v, i]
    ciphers = {}
    for bits in (128, 192, 256):
        getattr(dll, "EVP_aes_%d_ecb" % bits).restype = v
        ciphers[bits] = getattr(dll, "EVP_aes_%d_ecb" % bits)

    def transform(key, data, dec):
        cipher = ciphers.get(len(key) * 8)
        if cipher is None:
            raise ValueError("AES 密钥只能是 16、24、32 字节")
        kb = ctypes.create_string_buffer(bytes(key), len(key))
        out = ctypes.create_string_buffer(len(data))
        n = i(0)
        ctx = dll.EVP_CIPHER_CTX_new()
        try:
            if not dll.EVP_CipherInit_ex(ctx, cipher(), None, kb, None, 0 if dec else 1):
                raise OSError("EVP_CipherInit_ex 失败")
            dll.EVP_CIPHER_CTX_set_padding(ctx, 0)
            if not dll.EVP_CipherUpdate(ctx, out, ctypes.byref(n), bytes(data), len(data)) or n.value != len(data):
                raise OSError("EVP_CipherUpdate 失败")
        finally:
            dll.EVP_CIPHER_CTX_free(ctx)
        return out.raw[:n.value]

    return transform


def _run(data, key, dec):
    data, key = bytes(data), bytes(key)
    fast = _native() if len(data) % 16 == 0 else None      # 不是整块的数据（密文坏了）交给纯 Python，报错方式和以前一样
    return fast(key, data, dec) if fast is not None else _run_pure(data, key, dec)


def _selftest():
    rk, nr = expand_key(bytes(range(16)))
    ok = bytes(_enc_block(list(bytes.fromhex("00112233445566778899aabbccddeeff")), rk, nr)).hex() == "69c4e0d86a7b0430d8cdb78070b4c55a"
    ok = ok and bytes(_dec_block(list(bytes.fromhex("69c4e0d86a7b0430d8cdb78070b4c55a")), rk, nr)).hex() == "00112233445566778899aabbccddeeff"
    rk, nr = expand_key(bytes(range(32)))
    ok = ok and bytes(_enc_block(list(bytes.fromhex("00112233445566778899aabbccddeeff")), rk, nr)).hex() == "8ea2b7ca516745bfeafc49904b496089"
    if not ok:
        raise SystemExit("AES 自测失败（FIPS-197 向量）")
    # 系统加密库和纯 Python 对拍：三种密钥长度、加密和解密都要一致；不一致就不用系统库
    global _NATIVE
    fast = _native()
    if fast:
        sample = bytes((i * 73 + 19) & 255 for i in range(80))
        same = all(fast(k, sample, dec) == _run_pure(sample, k, dec) for k in (bytes(range(16)), bytes(range(24)), bytes(range(32))) for dec in (False, True))
        if not same:
            print("警告：系统加密库的结果和纯 Python 不一致，改用纯 Python", file=sys.stderr)
            _NATIVE = False


_selftest()


def encrypt(plain, key=KEY):
    """AesEcbUtils.encrypt：PKCS5 填充 → AES/ECB → base64（无换行）"""
    if isinstance(plain, str):
        plain = plain.encode("utf-8")
    n = 16 - len(plain) % 16
    return base64.b64encode(_run(plain + bytes([n]) * n, key, False)).decode("ascii")


def decrypt(b64, key=KEY):
    """AesEcbUtils.decrypt：base64 → AES/ECB → 去 PKCS5 填充；输入里的换行先去掉"""
    data = _run(base64.b64decode(re.sub(r"\s+", "", b64)), key, True)
    n = data[-1]
    if not 1 <= n <= 16 or data[-n:] != bytes([n]) * n:
        raise ValueError("填充不合法（密钥不对或不是这段密文）")
    return data[:-n].decode("utf-8", "replace")


# ------------------------------------------------------------------ 从一次运行目录里取数据
def _mask(v):
    s = str(v)
    return (s[:4] + "…" + s[-4:] + "(%d)" % len(s)) if len(s) > 12 else s


def _mask_json(s):
    return re.sub(r'("(?:[^"]{1,40})":")([^"]{16,})(")', lambda x: x.group(1) + _mask(x.group(2)) + x.group(3), s)


def app_api_exchanges(logcat_path, pid=None):
    """logcat 里 tag 为 retrofit_response* 的行：请求url / 参数 / 响应 三行一组 → [{t, method, url, params, response}]
    pid 不给就取第一条 retrofit_response 行的 pid（只有目标 App 用这个 tag）"""
    text = Path(logcat_path).read_text(encoding="utf-8", errors="replace")
    if pid is None:
        m = re.search(r" +(\d+) +\d+ +\w +retrofit_response\d* *: ", text)
        pid = m.group(1) if m else "20563"
    rows, cur = [], None
    pat = re.compile(r"\d{2}-\d{2} (\d\d:\d\d:\d\d\.\d{3}) +" + re.escape(str(pid)) + r" +\d+ +\w +retrofit_response\d* *: ?(.*)")
    for line in text.splitlines():
        m = pat.search(line)
        if not m:
            continue
        ts, msg = m.groups()
        mm = re.match(r"(POST|GET)请求url:(\S+)", msg)
        if mm:
            cur = {"t": ts, "method": mm.group(1), "url": mm.group(2), "params": None, "response": None}
            rows.append(cur)
        elif cur is not None and msg.startswith("参数:"):
            cur["params"] = msg[3:]
        elif cur is not None and msg.startswith("响应："):
            cur["response"] = msg[3:]
    return rows


def verify(run):
    """对拍三件事（都用同一次运行里 App 自己产生的数据）：
    1) SSL_write 上抓到的 POST /market/appInfo.action 请求体（密文）解出来 == logcat 里拦截器打印的「参数:」明文
    2) 用那串明文重新加密 == 线上密文（逐字节）
    3) logcat 里 OkHttp 记下的响应体（密文）解出来以拦截器打印的「响应：」明文开头"""
    run = Path(run)
    ev = None
    for line in (run / "events.jsonl").read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            e = json.loads(line)
        except Exception:
            continue
        if e.get("ev") == "SSLW" and e.get("sni") == "gz.aliyizhan.com" and "/market/appInfo.action" in e.get("body", ""):
            ev = e
            break
    if ev is None:
        print("events.jsonl 里没有 appInfo.action 的 SSLW 记录")
        return 1
    head, _, cipher = ev["body"].partition("\r\n\r\n")
    ex = [r for r in app_api_exchanges(run / "logcat.txt") if "/market/appInfo.action" in r["url"]]
    if not ex or not ex[0]["params"] or not ex[0]["response"]:
        print("logcat 里没有 appInfo.action 的「参数 / 响应」明文")
        return 1
    plain_logged = ex[0]["params"]
    plain = decrypt(cipher)
    ok1 = json.loads(plain) == json.loads(plain_logged)
    ok2 = encrypt(plain_logged) == re.sub(r"\s+", "", cipher)
    # 响应密文：OkHttp 日志里 appInfo.action 那条响应的 body 行。别的进程的日志会插在中间，且长消息会被 logcat 拆成多行，
    # 所以只认「本进程、tag 是 OkHttp、整行都是 base64」的行，按出现顺序拼起来，直到 <-- END HTTP
    lines = (run / "logcat.txt").read_text(encoding="utf-8", errors="replace").splitlines()
    pid = None
    for line in lines:
        m = re.search(r" +(\d+) +\d+ +\w +retrofit_response\d* *: ?POST请求url:https://gz\.aliyizhan\.com/market/appInfo\.action", line)
        if m:
            pid = m.group(1)
            break
    resp_cipher, on = [], False
    pat = re.compile(r" +" + re.escape(pid or "20563") + r" +\d+ +\w +OkHttp *: (.*)$")
    for line in lines:
        m = pat.search(line)
        if not m:
            continue
        msg = m.group(1).rstrip("\r")
        if not on:
            if "<-- 200 " in msg and "/market/appInfo.action" in msg:
                on = True
            continue
        if msg.startswith("<-- END HTTP"):
            break
        if re.fullmatch(r"[A-Za-z0-9+/=]{64,}", msg):
            resp_cipher.append(msg)
    resp_cipher = "".join(resp_cipher)
    ok3 = None
    if resp_cipher:
        try:
            ok3 = decrypt(resp_cipher).startswith(ex[0]["response"][:400])
        except Exception as e:
            ok3 = "解密失败：%s" % e
    print("1) 线上请求体解密 == logcat 明文参数 ：", ok1)
    print("   解出的参数（打码）：", _mask_json(plain))
    print("2) 明文重新加密 == 线上请求体密文   ：", ok2)
    print("3) 线上响应体解密 == logcat 明文响应 ：", ok3, "（响应密文 %d 字符）" % len(resp_cipher))
    return 0 if (ok1 and ok2 and ok3 is True) else 1


def dump(run, mask=False):
    run = Path(run)
    rows = app_api_exchanges(run / "logcat.txt")
    (run / "app_api_exchanges.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print("App 接口调用 %d 条 → %s" % (len(rows), run / "app_api_exchanges.json"))
    for r in rows:
        print("%s %s %s" % (r["t"], r["method"], re.sub(r"equipUUID=[0-9a-f-]{36}", "equipUUID=…", r["url"])[:150]))
        if r["params"]:
            print("      参数: " + (_mask_json(r["params"]) if mask else r["params"])[:600])
        if r["response"]:
            print("      响应: " + (_mask_json(r["response"]) if mask else r["response"])[:300] + (" …(共 %d 字符)" % len(r["response"]) if len(r["response"]) > 300 else ""))
    return 0


def main(argv):
    if len(argv) >= 2 and argv[0] == "decrypt":
        print(decrypt(argv[1]))
    elif len(argv) >= 2 and argv[0] == "encrypt":
        print(encrypt(argv[1]))
    elif len(argv) >= 2 and argv[0] == "verify":
        return verify(argv[1])
    elif len(argv) >= 2 and argv[0] == "dump":
        return dump(argv[1], "--mask" in argv[2:])
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
