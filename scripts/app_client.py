#!/usr/bin/env python3
"""共享货源 App 后端的只读客户端（带护栏）。

只有白名单里的读接口，没有任意 URL 的入口；设备登录（appInfo.action）只在本次调用里做一次，会话只留在内存。

护栏（都是写死的，改之前先想清楚）：
  · 必须**同时**给 --send 和 --approval "<批准说明>" 才会联网；缺任何一个都只预演（构造并打印打码后的请求，不联网）。
  · 每次调用的请求数（含登录）不超过 --max（默认 2，硬上限 12）；当天累计不超过 DAY_CAP（读台账）。
  · 每条请求发送前先往台账 artifacts/live_calls/ledger.jsonl 写一行，收到结果后补一行——中断了也不会漏记。
  · 间隔 2 秒；不重试、不走代理、不跟重定向；遇到非 200、解不开、success 不为 true、像验证页就立刻停，后面的不发。
  · 落盘一律打码：设备标识、会话号、账号凭据不留明文；响应明文里只替换这些秘密值。登录响应的明文不落盘。
  · 对外请求是「对外动作」：每次 --send 之前要有用户这一次的明确批准，--approval 里写的就是它（真发送时必须带时间，且不许含「测试」字样）。
  · **不要用真实的 --send 命令测闸门。** 测闸门只用 selftest 或 --offline（离线回放：假传输 + 临时台账）。
    2026-12-15 13:26 就是拿一条带 --send --approval 的真命令去测「会不会拦」，结果闸门没拦（用例的上限算错了），
    而我以为是假发送函数、其实参数在定义时就绑定了真发送——未经批准发出了 2 条。见 README 当天 13:26 一行。

用法（仓库根，python -I；选项写在接口名前面）：
  python -I -X utf8 scripts/app_client.py list
  python -I -X utf8 scripts/app_client.py plan --pid <货号> product_detail merchants                # 只预演，不联网
  python -I -X utf8 scripts/app_client.py selftest                                                 # 离线自测，不联网、不写真实台账
  python -I -X utf8 scripts/app_client.py get --offline --send --approval 离线回放 --max 3 login timeline   # 离线回放，不联网
  python -I -X utf8 scripts/app_client.py get timeline --max 2 --send --approval "用户 13:40 说：可以读 1 条时间线"   # 真发送，要先有批准
  python -I -X utf8 scripts/app_client.py get --keyword 羽绒服 --max 4 timeline@0 timeline@1 timeline_search --send --approval "用户 13:40 说：……"   # 多页 + 搜索；选项写在接口名前面
  python -I -X utf8 scripts/app_client.py get --uid <商家uid> --max 3 merchant_search base_user_info --send --approval "用户 14:20 说：……"   # 14:15 加的四个接口里的两个
  python -I -X utf8 scripts/app_client.py get --goods <货号> --max 4 recent_sales goods_spec carousel --send --approval "用户 15:05 说：……"   # --goods 是 10 位货号；每批不超过 4 条（含登录）
输出：控制台是打码后的摘要；完整（去秘密值）的响应明文写到 artifacts/live_calls/runs/<时间>_*/。
"""
import argparse
import hashlib
import json
import re
import shutil
import ssl
import sys
import tempfile
import time
from http.client import HTTPSConnection
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import wxt_client as w  # 构造器：只构造，不发

RUN = ROOT / "capture" / "first_launch_20261215_102050"          # 设备身份与 appInfo 线上原文的来源
LIVE = ROOT / "artifacts" / "live_calls"
LEDGER = LIVE / "ledger.jsonl"
G = "https://gz.aliyizhan.com/"
APPINFO_URL = G + "market/appInfo.action"
GAP = 2.0
DAY_CAP = 100000  # 当天累计上限（含登录），重启仍按当天台账计算。
HARD_MAX = 12
SECRET_KEYS = ("id", "userName", "nickName", "password", "iconUrl")
B64 = re.compile(rb"^[A-Za-z0-9+/=\s]+$")
UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
HEX16 = re.compile(r"(?<![0-9a-zA-Z])[0-9a-fA-F]{16,}(?![0-9a-zA-Z])")

# 白名单：name → {title, need(要不要会话), method, url, wxt(带不带 wxt 头), params(函数或 None), pid(要不要 --pid), verified(电脑直发成功的时间)}
ENDPOINTS = {
    "now_city": {"title": "当前城市", "need": False, "method": "GET", "url": G + "market/getNowCity.action?marketCode=gz", "wxt": True,
                 "params": None, "pid": False, "verified": "12:38"},
    "hot_keywords": {"title": "热搜词", "need": False, "method": "GET", "url": G + "keyword/weekHotKeyWord.action?marketCode=gz", "wxt": True,
                     "params": None, "pid": False, "verified": "12:57"},
    "all_types": {"title": "全部分类与人群属性", "need": True, "method": "GET",
                  "url": G + "marketTypeStore/getAllTypeAndCrowdAttr.action?marketCode=gz", "wxt": True, "params": None, "pid": False, "verified": "13:05"},
    "sticky": {"title": "置顶货源", "need": True, "method": "GET", "url": G + "market/getSuperStickSourceFreeV2.action?marketCode=gz&typeId=", "wxt": True,
               "params": None, "pid": False, "verified": "13:13"},
    "timeline": {"title": "货源时间线", "need": True, "method": "POST", "url": G + "market/getMarketFriendsTimeLineV6.action?marketCode=gz", "wxt": True,
                 "params": lambda a: {"pageIndex": a.page, "searchType": 2, "assure": 0, "pageSize": a.size, "sort": []}, "pid": False, "verified": "13:13"},
    "unread_count": {"title": "未读订单消息数", "need": True, "method": "GET", "url": "https://aliyizhan.com/chatmessages/getMarketUnReadOrderMsgCount.action",
                     "wxt": False, "params": None, "pid": False, "verified": "13:13"},
    "product_detail": {"title": "商品详情", "need": True, "method": "GET", "url": G + "personProduct/productPrivateDetailsV2.action?marketCode=gz&pid={pid}",
                       "wxt": False, "params": None, "pid": True, "verified": "13:36"},
    "merchants": {"title": "商家列表", "need": True, "method": "POST", "url": G + "market/getMarketArchivesMouthsV2.action?marketCode=gz", "wxt": True,
                  "params": lambda a: {"pageIndex": a.page, "pageSize": 80, "typeId": "", "source": "0"}, "pid": False, "verified": "13:36"},
    # 搜索结果页（FollowDynamicFragment）复用时间线接口，只是参数不同；店铺类接口的参数来自 MerchantSearchViewModel / MerchantHomeModel
    "timeline_search": {"title": "搜索货源", "need": True, "method": "POST", "url": G + "market/getMarketFriendsTimeLineV6.action?marketCode=gz", "wxt": True,
                        "params": lambda a: {"pageIndex": a.page, "pageSize": a.size, "attention": 1, "online": 0, "assure": 0, "keyWord": a.keyword},
                        "pid": False, "verified": "13:43", "keyword": True},
    "keyword_suggest": {"title": "搜索联想词", "need": True, "method": "POST", "url": G + "keyword/searchHotKeyWord.action?marketCode=gz", "wxt": True,
                        "params": lambda a: {"keyWord": a.keyword}, "pid": False, "verified": "13:43", "keyword": True},
    "store_info": {"title": "店铺信息", "need": True, "method": "POST", "url": G + "myStore/myStoreInfoV2.action?marketCode=gz", "wxt": True,
                   "params": lambda a: {"userName": a.uid}, "pid": False, "verified": "13:43", "uid": True},      # 源码里键名就是 userName，值是 uid
    "store_products": {"title": "店铺货源", "need": True, "method": "POST", "url": G + "personProduct/getPersonProductByTypeV2.action?marketCode=gz", "wxt": True,
                       "params": lambda a: {"uid": a.uid, "pageSize": a.size, "pageIndex": a.page, "mediaType": 2}, "pid": False, "verified": "13:43", "uid": True},
    # 2026-12-15 14:15 加的四个：形态来自 GXHYService 的注解和调用点（StoreListActivity / StoreEvaluateListViewModel / ShoppingDetailsActivity.getRecommend / DialogUtils.showBaseUserInfo）
    "merchant_search": {"title": "商家搜索", "need": True, "method": "POST", "url": G + "market/findArchivesMouths.action?marketCode=gz", "wxt": True,
                        "params": lambda a: {"pageIndex": a.page, "marketId": "", "pageSize": 30, "typeId": "", "source": 0, "ktype": 1, "keyword": a.keyword},
                        "pid": False, "verified": "14:18", "keyword": "optional"},         # 关键词不填就是空串（App 打开商家列表页时的默认请求）
    "base_user_info": {"title": "用户基本信息", "need": True, "method": "GET", "url": G + "market/getBaseUserInfo?marketCode=gz&uid={uid}",
                       "wxt": True, "params": None, "pid": False, "verified": "14:18", "uid": True},
    "store_reviews": {"title": "商家评价", "need": True, "method": "GET", "url": G + "appraise/appraiseList?marketCode=gz&sellerUid={uid}&pageIndex={page}&type=0",
                      "wxt": False, "params": None, "pid": False, "verified": "14:44", "uid": True},
    "product_recommend": {"title": "商品推荐", "need": True, "method": "GET", "url": G + "personProduct/productRecommend?appType=0&pid={pid}",
                          "wxt": False, "params": None, "pid": True, "verified": "14:44"},   # 这里的 pid 是货源的 32 位 id，不是 10 位货号
    # 2026-12-15 14:55 加的十五个：形态来自 GXHYService / APIService 的注解和调用点（VoiceResultActivity / DialogUtils / FocusFragmentV2 /
    # EvaluateRankViewModel / RecentDealViewModel / StoreEvaluateListViewModel / TouSuFragment / ImageSearchResultActivity / BuyDialogUtils）
    "voice_timeline": {"title": "语音货源时间线", "need": True, "method": "POST", "url": G + "market/getVoiceFriendsTimeLineV2.action?marketCode=gz", "wxt": True,
                       "params": lambda a: {"pageIndex": a.page, "pageSize": 30, "searchType": 2, "voice": a.keyword, "keyWord": "", "mediaType": 2, "assure": 0, "online": 0},
                       "pid": False, "verified": "15:00", "keyword": True},            # 关键词放在 voice 里（App 放的是语音识别出的文字）
    "merchants_by_type": {"title": "按类型取商家", "need": True, "method": "GET", "url": G + "market/findMarketByTypeV2.action?marketCode=gz", "wxt": True,
                          "params": None, "pid": False, "verified": "15:00"},          # App 里没有调用点
    "goods_spec": {"title": "商品规格", "need": True, "method": "POST", "url": "https://aliyizhan.com/shopping/findGoodsSpec.action", "wxt": False,
                   "params": lambda a: {"goodsCode": a.goods}, "pid": False, "verified": "15:00", "goods": True},   # 这条和 recent_sales 在另一个主机上，明文
    "viewed_products": {"title": "指定用户货源", "need": True, "method": "POST", "url": G + "personProduct/getMyViewPersonProduct.action?appType=1", "wxt": False,
                        "params": lambda a: {"pageIndex": str(a.page), "pageSize": "30", "uid": a.uid}, "pid": False, "verified": "15:00", "uid": True},   # 值是字符串（源码如此）
    "hot_brands": {"title": "热门类型品牌", "need": True, "method": "GET", "url": G + "marketTypeStore/hotTypeBrands.action", "wxt": False,
                   "params": None, "pid": False, "verified": None},                 # URL 不带 marketCode（源码如此）
    "hot_brands": {"title": "热门类型品牌", "need": True, "method": "GET", "url": G + "marketTypeStore/hotTypeBrands.action", "wxt": False,
                   "params": None, "pid": False, "verified": "15:00"},                 # URL 不带 marketCode（源码如此）
    "recent_sales": {"title": "最近售出", "need": True, "method": "GET", "url": "https://aliyizhan.com/product/getRecentlySaleList.action?index={page}&size=4&goodsCode={goods}",
                     "wxt": False, "params": None, "pid": False, "verified": "15:02", "goods": True},
    "followed_merchants": {"title": "关注的商家", "need": True, "method": "POST", "url": G + "market/findMarketArchivesMouthsByAttention.action?marketCode=gz", "wxt": False,
                           "params": lambda a: {"pageIndex": a.page, "pageSize": 10, "normal": 2}, "pid": False, "verified": "15:02"},
    "appraise_list": {"title": "评价排行", "need": True, "method": "GET", "url": G + "appraise/getAppraiseList?marketCode=gz&pageIndex={page}&type=0&typeId=",
                      "wxt": False, "params": None, "pid": False, "verified": "15:04"},
    "appraise_preview": {"title": "评价预览", "need": True, "method": "GET", "url": G + "appraise/previewAppraise?marketCode=gz&sellerUid={uid}",
                         "wxt": False, "params": None, "pid": False, "verified": "15:04", "uid": True},
    "complaints": {"title": "投诉明细", "need": True, "method": "POST", "url": G + "complaint/complaintDetailsListV2?marketCode=gz", "wxt": False,
                   "params": lambda a: {"pageIndex": str(a.page), "pageSize": "30", "sellerUid": a.me}, "pid": False, "verified": "15:04", "me": True},   # sellerUid 是登录账号自己的 id（源码 TouSuFragment 如此）
    "kefu_reviews": {"title": "客服评价", "need": True, "method": "GET", "url": G + "complaint/kefuCommentList?marketCode=gz&pageIndex={page}&pageSize=10",
                     "wxt": False, "params": None, "pid": False, "verified": None},  # App 里没有调用点，取值是我定的；没发过
    "carousel": {"title": "轮播", "need": True, "method": "GET", "url": G + "market/getCarouselList?marketCode=gz&type=2&pageSize=10",
                 "wxt": False, "params": None, "pid": False, "verified": "15:04"},
    # 2026-12-16 加的两个：「消息」页顶上的两行（MessageFragment.requestMsg → SystemNotificationActivity；OrderNotificationActivity.requestData）。
    # system_notices：GXHYService.findMarketMsg。方法上没有 wxt 头，体是明文 JSON（抓包证实）；MessageFragment 取「第 0 页、每页 1 条」的最新一条，
    #   SystemNotificationActivity 每页取 30 条。前一种形态的请求和响应在 2026-12-16 12:45 的真机抓包里原样都有（HTTP/2，
    #   capture/second_launch_20261216_124500/tls_http2.json），web_server 的自测拿它逐字节对拍（captured 记的就是这个）；电脑没发过。
    # order_notices：APIService.getMarketMessageClassify，只有源码依据，抓包和电脑发送里都没有。
    "system_notices": {"title": "系统消息", "need": True, "method": "POST", "url": G + "market/findMarketMsg.action?marketCode=gz", "wxt": False,
                       "params": lambda a: {"pageIndex": str(a.page), "pageSize": str(a.size), "type": "0"}, "pid": False, "verified": None, "captured": "12-16 12:45"},
    "order_notices": {"title": "订单通知", "need": True, "method": "POST", "url": "https://aliyizhan.com/chatmessages/getMarketMessageClassify.action",
                      "wxt": False, "params": lambda a: {"pageIndex": a.page, "supClass": 0}, "pid": False, "verified": None},
}

FAILED = {   # 2026-12-15 15:00–15:04 电脑直发试过、不通的读接口（经用户批准）。不放回白名单：免得以后再发
    "source_notice": "货源通知配置 market/getSourceNoticeInfo.action：HTTP 200 但 success:false（没有 code、msg）。当前版本的 App 里没有调用点。",
    "week_info": "周信息 market/getWeekInfo：按源码注解用 POST → HTTP 405，响应头 Allow: GET。当前版本的 App 里没有调用点；没有用 GET 重试过。",
    "recent_deals": "最近成交 appraise/getRecentList：HTTP 404，服务端已经没有这个路径（App 里还有调用点）。",
}


class Stop(Exception):
    """按停止条件停下。message 是原因。"""


# ---------------------------------------------------------------- 打码与设备身份
def mask(s):
    """打印用：Cookie 里的会话号、UUID、16 位以上的十六进制串只留首尾 4 位。"""
    s = re.sub(r"(JSESSIONID=)[^;\s]+", r"\1<会话>", str(s))
    s = UUID.sub(lambda m: m.group(0)[:4] + "…" + m.group(0)[-4:], s)
    return HEX16.sub(lambda m: m.group(0)[:4] + "…" + m.group(0)[-4:], s)


def m4(s):
    s = str(s)
    if not s:
        return "<空>"
    return s[:4] + "…" + s[-4:] + "（长 %d）" % len(s) if len(s) > 8 else "（短值，长 %d）" % len(s)


PHONE = re.compile(r"(?<![0-9A-Za-z])(1[3-9]\d)(\d{4})(\d{4})(?![0-9A-Za-z])")   # 独立成段的手机号；两侧不能挨着字母数字，免得改坏 32 位的 id
PHONE_EMBEDDED = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")                        # 嵌在别的串里的手机号（微信号常常就是「字母 + 手机号」）
CONTACT_KEY = re.compile(r'("[\w]*(?:phone|wx|mobile|contact)[\w]*"\s*:\s*")((?:[^"\\]|\\.)*)(")', re.I)   # 只在联系方式类的键里查嵌入的


def mask_phones(text):
    """手机号只留前 3 后 4。商家列表、商品详情这些接口会把商家的手机号返回给任何登录的游客账号，明文不留。
    独立的手机号 anywhere 都打码；嵌在别的串里的，只在联系方式类的键（phone / wx / mobile / contact）的值里打码。"""
    text = PHONE.sub(r"\1****\3", text)
    return CONTACT_KEY.sub(lambda m: m.group(1) + PHONE_EMBEDDED.sub(lambda n: n.group(0)[:3] + "****" + n.group(0)[-4:], m.group(2)) + m.group(3), text)


def scrub(text, secrets):
    """存盘用：只替换已知的秘密值和手机号，其余原样保留。"""
    for s in secrets:
        if s and len(s) >= 8:
            text = text.replace(s, s[:4] + "…" + s[-4:])
    return mask_phones(text)


def exchanges():
    return json.loads((RUN / "app_api_exchanges.json").read_text(encoding="utf-8"))


def appinfo_wire_body():
    """App 首启时线上的 appInfo.action 请求体原文（SSLW 事件）。应当恰好一条。"""
    found = []
    for line in (RUN / "events.jsonl").read_text(encoding="utf-8", errors="replace").splitlines():
        if '"ev": "SSLW"' not in line:
            continue
        ev = json.loads(line)
        if ev.get("sni") != "gz.aliyizhan.com":
            continue
        head, _, body = (ev.get("body") or "").partition("\r\n\r\n")
        if re.match(r"^POST /market/appInfo\.action\?", head):
            found.append(body.strip())
    assert len(found) == 1, "线上的 appInfo.action 请求应当恰好 1 条，实际 %d 条" % len(found)
    return found[0]


class Identity:
    """这台设备在 App 后端眼里的身份：equipUUID、UA、appInfo 的原文请求体、要打码的秘密值。"""

    def __init__(self):
        self.uuid, self.ua = w._sp(str(RUN), "SP_UUID"), w._sp(str(RUN), "user_agent")
        row = next(x for x in exchanges() if "appInfo.action" in x["url"])
        p = row["params"]
        p = json.loads(p) if isinstance(p, str) else p
        self.body = appinfo_wire_body()
        pt = w.decrypt_body(APPINFO_URL, self.body.encode("ascii"))
        assert pt is not None and json.loads(pt) == p and p["uuid"] == self.uuid, "appInfo 线上原文与这台设备对不上"
        self.secrets = [self.uuid, w._sp(str(RUN), "JSESSIONID").partition("=")[2]]
        self.secrets += [str(v) for k, v in p.items() if k in ("android_id", "uuid", "imei", "oaid") and v]
        self.secrets = [x.strip(";, ") for x in self.secrets if x]

    def login_request(self):
        r = w.build("POST", APPINFO_URL, wxt=True, uuid=self.uuid, ua=self.ua, non_zh=True)
        r["body"] = self.body.encode("ascii")                       # 用 App 线上的原文
        assert "Cookie" not in r["headers"]
        return r

    def read_request(self, name, args, session):
        """session 为 None 时不带 Cookie；预演时传占位符。"""
        e = ENDPOINTS[name]
        params = e["params"](args) if e["params"] else None
        cookie = "JSESSIONID=%s;" % session if e["need"] else ""
        r = w.build(e["method"], e["url"].format(pid=args.pid, uid=args.uid or "", page=args.page, goods=args.goods or ""), params=params, wxt=e["wxt"], uuid=self.uuid, ua=self.ua, non_zh=True, cookie=cookie)
        assert ("Cookie" in r["headers"]) == e["need"], "会话头的有无不对"
        return r


# ---------------------------------------------------------------- 网络
def send(req):
    """发一条，不重试、不走代理、不跟重定向。返回 (状态码, 响应头列表, 响应体字节, 毫秒)。"""
    u = urlsplit(req["url"])
    headers = dict(req["headers"])
    headers.update({"Host": u.hostname, "Connection": "close", "Accept-Encoding": "identity"})
    conn = HTTPSConnection(u.hostname, 443, timeout=20, context=ssl.create_default_context())
    try:
        t0 = time.perf_counter()
        conn.request(req["method"], u.path + ("?" + u.query if u.query else ""), body=req["body"] or None, headers=headers)
        resp = conn.getresponse()
        data = resp.read()
        return resp.status, resp.getheaders(), data, int((time.perf_counter() - t0) * 1000)
    finally:
        conn.close()


def judge(req, status, hl, data):
    """看一条响应能不能继续。返回 (明文, 解密方式)；不能继续就抛 Stop。"""
    if status != 200:
        raise Stop("HTTP %d" % status)
    ct = next((v for k, v in hl if k.lower() == "content-type"), "").lower()
    if "wxt" in ct:
        try:
            pt = w.decrypt_body(req["url"], data)                  # 按主机选：gz → ECB+base64，其它 → CBC 原始字节
        except Exception:                                          # 解出乱码时 decode 会抛，按「解不开」处理
            pt = None
        how = "ECB+base64" if w.is_gz(req["url"]) else "CBC 原始字节"
        if pt is None and not w.is_gz(req["url"]):
            try:                                                   # 诊断：这个主机上万一服务端用的是 ECB+base64
                pt, how = w._ecb.decrypt(data.decode("ascii").strip()), "CBC 解不开、ECB 解开了"
            except Exception:
                pt = None
        if pt is None:
            raise Stop("响应标着 wxt 但解不开")
        text = pt.decode("utf-8", "replace") if isinstance(pt, bytes) else pt
    elif "json" in ct or "text" in ct or not ct:
        text, how = data.decode("utf-8", "replace"), "明文"
    else:
        raise Stop("没见过的 Content-Type：%s" % ct)
    head = text.lstrip()[:300].lower()
    if head.startswith(("<!doctype", "<html", "<?xml")) or "captcha" in head:
        raise Stop("像验证页 / HTML，不是接口数据")
    try:
        j = json.loads(text)
    except ValueError:
        raise Stop("不是完整的 JSON（长 %d）" % len(text))
    if not isinstance(j, dict):
        raise Stop("JSON 的顶层不是对象（%s）" % type(j).__name__)
    if j.get("success") is not True:
        raise Stop("success=%r code=%r msg=%s" % (j.get("success"), j.get("code"), mask(str(j.get("msg")))[:60]))
    return text, how


# ---------------------------------------------------------------- 台账
def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def ledger_add(row, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def ledger_sent_today(path):
    """今天真正发出去的请求数（含登录）。只数 real 的行；台账不存在就是 0。"""
    today = time.strftime("%Y-%m-%d")
    n = 0
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            n += r.get("ev") == "sent" and r.get("mode", "real") != "offline" and str(r.get("t", "")).startswith(today)
    return n


_OFFLINE = {}


def offline_transport(req):
    """--offline 用的假传输：拿已经抓到的真实响应回放，不联网。它只走内存，不碰真发送函数。"""
    if not _OFFLINE:
        rows = exchanges()
        _OFFLINE["appInfo.action"] = next(x for x in rows if "appInfo.action" in x["url"])["response"]
        for f in LIVE.glob("*_bodies.json"):
            for k, v in json.loads(f.read_text(encoding="utf-8")).items():
                if isinstance(v, str) and v.lstrip().startswith("{"):
                    _OFFLINE.setdefault(k, v)
    key = urlsplit(req["url"]).path.rsplit("/", 1)[-1]
    good = '{"encrypt":false,"code":null,"msg":null,"data":null,"success":true}'
    body = lambda: _OFFLINE.get(key, _OFFLINE.get(key.replace(".action", ""), good))   # 早先的记录文件有的键不带 .action
    if key == "appInfo.action":
        hl = [("Content-Type", w.WXT), ("Set-Cookie", "JSESSIONID=%s;domain=aliyizhan.com;path=/;Secure;HttpOnly" % ("0" * 32))]
        return 200, hl, w.encrypt_body(req["url"], _OFFLINE[key])[0], 1
    if w.is_gz(req["url"]):
        return 200, [("Content-Type", w.WXT)], w.encrypt_body(req["url"], body())[0], 1
    return 200, [("Content-Type", "application/json;charset=UTF-8")], body().encode("utf-8"), 1


# ---------------------------------------------------------------- 构造与输出
def headers_out(hl):
    return {k: (mask(v) if k.lower() in ("set-cookie", "cookie") else v) for k, v in hl}


def request_out(req):
    return {"method": req["method"], "url": mask(req["url"]),
            "request_headers": {k: (mask(v) if k.lower() in ("user-agent", "cookie") else v) for k, v in req["headers"].items()}}


def shape(x, depth, maxdepth=2):
    """响应结构概要（不记值）。"""
    if isinstance(x, dict):
        if depth >= maxdepth:
            return "{%d 键}" % len(x)
        more = {"…": "共 %d 键" % len(x)} if len(x) > 14 else {}
        return {k: shape(v, depth + 1, maxdepth) for k, v in list(x.items())[:14]} | more
    if isinstance(x, list):
        return "[%d 项：%s]" % (len(x), shape(x[0], depth + 1, maxdepth) if x else "空")
    if isinstance(x, str):
        return "str"
    return x


def parse_ids(ids):
    """'login' 表示要登录；其余是接口名，可以写成 name@页码（同一批里取多页）。返回 [(接口名, 页码或 None)]。"""
    items = []
    for tok in ids:
        if tok == "login":
            continue
        name, _, page = tok.partition("@")
        if name in FAILED:
            raise SystemExit("%s 试过、不通，不再发（原因用 list 看）" % tok)
        if name not in ENDPOINTS:
            raise SystemExit("不认识的接口：%s（可用 list）" % tok)
        if page:
            if not page.isdigit() or not 0 <= int(page) <= 1000:
                raise SystemExit("页码要在 0 到 1000 之间：%s" % tok)
            page = int(page)
        else:
            page = None
        items.append((name, page))
    if len(set(items)) != len(items):
        raise SystemExit("接口重复：%s" % [n + ("@%d" % p if p is not None else "") for n, p in items])
    return items


def names_of(ids):
    """接口名列表（同一个接口带不同页码时会出现多次）。"""
    return [n for n, _ in parse_ids(ids)]


def check_args(args, names):
    if not 0 <= args.page <= 1000:
        raise SystemExit("--page 只能在 0 到 1000 之间")
    if not 1 <= args.size <= 80:
        raise SystemExit("--size 只能在 1 到 80 之间")
    for n in names:
        e = ENDPOINTS[n]
        if e["pid"] and not re.fullmatch(r"[0-9A-Za-z]{1,32}", args.pid or ""):
            raise SystemExit("%s 要 --pid <货号>（1 到 32 位字母数字）" % n)
        if e.get("keyword") == "optional":                           # 可填可不填（商家搜索：不填就是空串）；填了就要像样
            if args.keyword and not re.fullmatch(r"[^\x00-\x1f\x7f]{1,40}", args.keyword):
                raise SystemExit("%s 的 --keyword 要 1 到 40 个字，不含控制字符（不填就是空关键词）" % n)
        elif e.get("keyword") and not re.fullmatch(r"[^\x00-\x1f\x7f]{1,40}", args.keyword or ""):
            raise SystemExit("%s 要 --keyword <关键词>（1 到 40 个字，不含控制字符）" % n)
        if e.get("uid") and not re.fullmatch(r"[0-9A-Za-z]{1,32}", args.uid or ""):
            raise SystemExit("%s 要 --uid <商家 uid>（商家列表里每条的 uid）" % n)
        if e.get("goods") and not re.fullmatch(r"[0-9A-Za-z]{1,32}", args.goods or ""):
            raise SystemExit("%s 要 --goods <货号>（时间线、店铺货源里每条的 code）" % n)


def steps_for(idn, items, args, session, me=""):
    """读接口的请求：session 用真会话或预演用的占位符；me 是登录账号自己的 id（只有标了 me 的接口用得到）。items 是 [(接口名, 页码或 None)]（也接受单纯的接口名列表）。
    返回 [(标题, 请求, 接口名)]；页码写在请求的 _page 里，落盘时用来区分同一路径的几页。"""
    items = parse_ids(items) if items and isinstance(items[0], str) else items
    steps = []
    for n, page in items:
        a = args if page is None else argparse.Namespace(**{**vars(args), "page": page})
        if ENDPOINTS[n].get("me"):
            if not (me or getattr(a, "me", "")):
                raise SystemExit("%s 要用登录账号自己的 id，得和登录放在同一批里" % n)
            a = argparse.Namespace(**{**vars(a), "me": me or a.me})
        title = ENDPOINTS[n]["title"] + ("" if page is None else "（第 %d 页）" % page)
        req = idn.read_request(n, a, session)
        req["_page"] = page
        steps.append((title, req, n))
    return steps


def describe(steps):
    for title, r, n in steps:
        body = "无体"
        if r["body"]:
            body = "体 %d 字节" % len(r["body"]) if n is None else "加密体 %d 字节" % len(r["body"])
        print("  %s %s %s | 头 %s | %s" % (title, r["method"], mask(r["url"]), sorted(r["headers"]), body))


def need_session(ids, names):
    return "login" in ids or any(ENDPOINTS[n]["need"] for n in names)


# ---------------------------------------------------------------- 执行
def execute(ids, args, approval, transport=None, gap=GAP, log=print, ledger=None, out_root=None, mode="real"):
    """真正发送。要会话时先登录，拿到会话后才构造读请求（否则读请求带的就是占位符）。返回 (记录列表, 响应明文字典)。
    transport / ledger / out_root 都在调用时才取默认值：写死在参数表里的话，测试里替换模块变量不会生效，
    2026-12-15 13:26 就是这样「以为换了假发送、其实走了真发送」误发了 2 条。"""
    transport = transport or send                                  # 真发送；--offline 时传进来的是 offline_transport
    ledger = ledger or LEDGER
    names = names_of(ids)
    idn = Identity()
    secrets = list(idn.secrets)
    state = {"session": None, "stopped": None}
    results, bodies = [], {}

    def one(title, r, n):
        """发一条、判断、记录。返回「可以继续」。"""
        ledger_add({"t": now(), "ev": "sent", "mode": mode, "step": title, "endpoint": n, "url": mask(r["url"]), "approval": approval}, ledger)   # 先记账，再发送
        try:
            status, hl, data, ms = transport(r)
        except Exception as e:                                     # 网络层出错：记录后停，不重试
            state["stopped"] = "%s 网络层出错，没有重试：%s" % (title, mask(e))
            results.append(request_out(r) | {"step": title, "endpoint": n, "error": mask(e)})
            ledger_add({"t": now(), "ev": "result", "mode": mode, "step": title, "endpoint": n, "ok": False, "stop_reason": state["stopped"]}, ledger)
            log("%s" % state["stopped"])
            return False
        rec = request_out(r) | {"step": title, "endpoint": n, "status": status, "ms": ms, "raw_len": len(data),
                               "content_type": next((v for k, v in hl if k.lower() == "content-type"), "") or None,
                               "raw_sha256": hashlib.sha256(data).hexdigest(), "raw_is_base64_text": bool(B64.match(data)),
                               "response_headers": headers_out(hl)}
        text, stopped = None, None
        try:
            text, how = judge(r, status, hl, data)
        except Stop as e:
            stopped = str(e)
            rec["stop_reason"] = stopped                      # 记进结果：main 靠它判退出码
        else:
            rec.update(plaintext_len=len(text.encode("utf-8")), decrypt=how)
        new_session = next((m.group(1) for k, v in hl if k.lower() == "set-cookie" for m in [re.search(r"JSESSIONID=([^;,\s]+)", v)] if m), None)
        if new_session:
            secrets.append(new_session)
        if n is None:                                              # 登录那一步：明文不落盘，只留结构摘要
            state["session"] = new_session
            if stopped is None and not new_session:
                stopped = rec["stop_reason"] = "没发 JSESSIONID"
            try:                                                   # 登录响应的结构不对（没有 user 对象）也按停止条件处理，不许崩
                data_obj = json.loads(text).get("data") if text else None
                user = data_obj.get("user") if isinstance(data_obj, dict) else None
            except (ValueError, AttributeError):
                user = None
            if stopped is None and not isinstance(user, dict):
                stopped = rec["stop_reason"] = "登录响应的结构不对（没有 user 对象）"
            user = user if isinstance(user, dict) else {}
            secrets.extend(str(user[k]) for k in SECRET_KEYS if user.get(k))   # 用 extend：+= 会把这个名字变成局部变量
            rec.update(user_keys=len(user), user_id=m4(user["id"]) if user.get("id") else None)
            state["me"] = str(user["id"]) if user.get("id") else ""      # 标了 me 的接口要用它（投诉明细）
        elif stopped is None:                                      # 读接口：明文落盘（已去秘密值）
            key = urlsplit(r["url"]).path.rsplit("/", 1)[-1].replace(".action", "")
            if key in bodies:                                       # 同一路径的几个接口 / 几页：别让后一个覆盖前一个
                tag = "%s%s" % (n, ".p%d" % r["_page"]) if r.get("_page") is not None else n
                key = "%s@%s" % (tag, key)
            if key in bodies:
                key = "%s#%d" % (key, len(bodies))
            bodies[key] = scrub(text, secrets)
            try:
                rec["shape"] = shape(json.loads(text).get("data"), 0, 2)
            except Exception:
                pass
        state["stopped"] = stopped
        results.append(rec)
        ledger_add({"t": now(), "ev": "result", "mode": mode, "step": title, "endpoint": n, "status": status, "ok": stopped is None, "stop_reason": stopped}, ledger)
        log("%s %s → HTTP %s，%d 毫秒，网络体 %d 字节%s%s%s" % (
            title, mask(r["url"]).split("?")[0].rsplit("/", 1)[-1], status, ms, len(data),
            ("，" + rec["decrypt"]) if "decrypt" in rec else "", "，明文 %d 字节" % rec["plaintext_len"] if "plaintext_len" in rec else "",
            "" if stopped is None else "；停：" + stopped))
        return stopped is None

    login = [("登录", idn.login_request(), None)] if need_session(ids, names) else []
    for i, (title, r, n) in enumerate(login):
        if i:
            time.sleep(gap)
        if not one(title, r, n):
            break
    if state["stopped"] is None:
        for i, (title, r, n) in enumerate(steps_for(idn, parse_ids(ids), args, state["session"], state.get("me", "")), start=len(login)):
            if i:
                time.sleep(gap)
            if not one(title, r, n):
                break
    stopped = state["stopped"]
    out = Path(out_root) / time.strftime("%Y%m%d_%H%M%S") if out_root else LIVE / "runs" / time.strftime("%Y%m%d_%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps({"when": now(), "approval": approval, "sent": len(results), "stopped": stopped,
                                                 "results": results}, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "bodies.json").write_text(json.dumps(bodies, ensure_ascii=False, indent=1), encoding="utf-8")
    log("发了 %d 条。%s记录：%s" % (len(results), ("停：%s。" % stopped) if stopped else "全部发完。", out))
    return results, bodies


def gate(ids, args, quiet=False, used=None):
    """发送前的闸门：不满足就 SystemExit，一个字节都不发。返回本次要发的请求数，0 表示只预演。
    used 是「今天已经发了几条」：不传就调用时读真实台账；自测里传假数，免得自测的结果随真实台账变。"""
    names = names_of(ids)
    check_args(args, names)
    if not args.send or not args.approval:
        if not quiet:
            print("没有同时给 --send 和 --approval：只预演，不联网。")
        return 0
    approval = args.approval.strip()
    if len(approval) < 6:
        raise SystemExit("--approval 要写清是谁、什么时候批准的（至少 6 个字）")
    if not getattr(args, "offline", False):
        # 真发送的批准说明必须写得出「什么时候」。2026-12-15 13:26 误发时敲的是「用户批准这一次」这种没有时间的测试字符串。
        if not re.search(r"(?<!\d)\d{1,2}:\d{2}(?!\d)", approval):
            raise SystemExit("--approval 要写上用户批准的时间（例如「用户 13:40 说：继续」）")
        if re.search(r"测试|自测|假传输|模拟|离线|test", approval, re.I):
            raise SystemExit("--approval 里有「测试」字样：测闸门只用 selftest 或 --offline，不要用真发送")
    if not 1 <= args.max <= HARD_MAX:
        raise SystemExit("--max 只能在 1 到 %d 之间" % HARD_MAX)
    total = len(names) + (1 if need_session(ids, names) else 0)
    if total > args.max:
        raise SystemExit("这次要发 %d 条（含登录），超过 --max %d" % (total, args.max))
    if used is None:
        used = ledger_sent_today(LEDGER)                          # 调用时才读真实台账
    if used + total > DAY_CAP:
        raise SystemExit("今天台账里已有 %d 条，再加 %d 条会超过上限 %d" % (used, total, DAY_CAP))
    return total


# ---------------------------------------------------------------- 自测
def dies(fn):
    """跑 fn；它以 SystemExit 结束就返回退出说明，否则返回 None。"""
    try:
        fn()
    except SystemExit as e:
        return str(e) if str(e) else "exit"
    return None


def selftest():
    """离线自测：假传输、临时台账、临时输出目录。返回失败的项数。"""
    ok = [0]

    def check(name, cond):
        ok[0] += not cond
        print("%s %s" % ("对" if cond else "错", name))

    ns = argparse.Namespace(page=0, size=30, pid="1117962134", keyword="羽绒服", uid="ab" * 16, goods="")
    idn = Identity()
    login = idn.login_request()
    reads = steps_for(idn, ["timeline", "product_detail", "merchants", "now_city"], ns, "<占位>")
    check("登录请求不带 Cookie、体是线上原文", "Cookie" not in login["headers"] and login["body"] == idn.body.encode("ascii"))
    r_tl = reads[0][1]
    check("时间线：POST、带会话、体的明文与 App 首启的参数逐字相同", r_tl["method"] == "POST" and "Cookie" in r_tl["headers"] and
          w.decrypt_body(r_tl["url"], r_tl["body"]) == next(x for x in exchanges() if "getMarketFriendsTimeLineV6" in x["url"])["params"])
    r_pd = reads[1][1]
    check("商品详情：GET、URL 带货号、不带 wxt 头（源码里这个方法没标）", r_pd["method"] == "GET" and "pid=1117962134" in r_pd["url"] and "Content-Type" not in r_pd["headers"])
    check("商家列表：体明文符合调用点", json.loads(w.decrypt_body(reads[2][1]["url"], reads[2][1]["body"])) == {"pageIndex": 0, "pageSize": 80, "typeId": "", "source": "0"})
    check("免登录接口不带 Cookie", "Cookie" not in reads[3][1]["headers"])
    check("每个请求的 URL 都带 equipUUID", all("equipUUID=" in r["url"] for r in [login] + [r for _, r, _ in reads]))
    # 新加的四个接口：参数都要和源码里的调用点一致
    body = lambda r: json.loads(w.decrypt_body(r["url"], r["body"]))
    new = steps_for(idn, ["timeline_search", "keyword_suggest", "store_info", "store_products"], ns, "<占位>")
    check("搜索货源：参数与搜索结果页（FollowDynamicFragment）一致",
          body(new[0][1]) == {"pageIndex": 0, "pageSize": 30, "attention": 1, "online": 0, "assure": 0, "keyWord": "羽绒服"})
    check("搜索联想词：只有 keyWord", body(new[1][1]) == {"keyWord": "羽绒服"})
    check("店铺信息：键名是 userName、值是 uid（源码如此）", body(new[2][1]) == {"userName": "ab" * 16})
    check("店铺货源：uid + 分页 + mediaType 2", body(new[3][1]) == {"uid": "ab" * 16, "pageSize": 30, "pageIndex": 0, "mediaType": 2})
    # 2026-12-15 14:15 加的四个接口：参数都要和源码里的调用点一致
    four = steps_for(idn, ["merchant_search", "base_user_info", "store_reviews", "product_recommend"], ns, "<占位>")
    wxt_of = lambda r: "wxt" in r["headers"].get("Content-Type", "").lower()
    check("商家搜索：加密体，键和值与 StoreListActivity 一致（ktype 默认 1、source 0）",
          four[0][1]["method"] == "POST" and wxt_of(four[0][1]) and "Cookie" in four[0][1]["headers"]
          and body(four[0][1]) == {"pageIndex": 0, "marketId": "", "pageSize": 30, "typeId": "", "source": 0, "ktype": 1, "keyword": "羽绒服"})
    ns0 = argparse.Namespace(**{**vars(ns), "keyword": ""})
    check("商家搜索：不填关键词就是空串（App 打开商家列表页时的默认请求）", body(steps_for(idn, ["merchant_search"], ns0, "<占位>")[0][1])["keyword"] == "")
    check("用户基本信息：GET、URL 带 uid、带会话、标 wxt（源码注解如此）",
          four[1][1]["method"] == "GET" and "getBaseUserInfo?marketCode=gz&uid=" + "ab" * 16 in four[1][1]["url"] and "Cookie" in four[1][1]["headers"] and wxt_of(four[1][1]))
    check("商家评价：GET、sellerUid + pageIndex + type 0、不带 wxt 头",
          four[2][1]["method"] == "GET" and "appraiseList?marketCode=gz&sellerUid=%s&pageIndex=0&type=0" % ("ab" * 16) in four[2][1]["url"] and not wxt_of(four[2][1]))
    check("商家评价：name@页码 换的是 pageIndex", "&pageIndex=1&" in steps_for(idn, ["store_reviews@1"], ns, "<占位>")[0][1]["url"])
    check("商品推荐：GET、pid 用的是货源的 id、不带 wxt 头",
          four[3][1]["method"] == "GET" and "productRecommend?appType=0&pid=1117962134" in four[3][1]["url"] and "Cookie" in four[3][1]["headers"] and not wxt_of(four[3][1]))
    check("新加的四个都要会话", all(e["need"] for e in (ENDPOINTS[n] for n in ("merchant_search", "base_user_info", "store_reviews", "product_recommend"))))
    # 2026-12-15 14:55 加的十五个接口（其中 3 个试过不通，已移到 FAILED）：参数都要和源码里的注解、调用点一致
    ns15 = argparse.Namespace(**{**vars(ns), "goods": "2233445566", "me": "cd" * 16})
    plain = lambda r: json.loads(r["body"].decode("utf-8") if isinstance(r["body"], bytes) else r["body"])
    nob = lambda r: r["body"] in (None, b"")
    f = {n: r for _, r, n in steps_for(idn, ["voice_timeline", "merchants_by_type", "goods_spec", "viewed_products", "hot_brands", "recent_sales",
                                            "followed_merchants", "appraise_list", "appraise_preview", "complaints", "kefu_reviews", "carousel"], ns15, "<占位>")}
    check("语音货源时间线：加密体，8 个固定键与 VoiceResultActivity 一致",
          f["voice_timeline"]["method"] == "POST" and wxt_of(f["voice_timeline"])
          and body(f["voice_timeline"]) == {"pageIndex": 0, "pageSize": 30, "searchType": 2, "voice": "羽绒服", "keyWord": "", "mediaType": 2, "assure": 0, "online": 0})
    check("按类型取商家：GET、无参数、标 wxt", f["merchants_by_type"]["method"] == "GET" and wxt_of(f["merchants_by_type"]) and nob(f["merchants_by_type"]))
    check("商品规格：aliyizhan.com、明文体只有 goodsCode", "aliyizhan.com/shopping/findGoodsSpec.action" in f["goods_spec"]["url"] and not wxt_of(f["goods_spec"])
          and plain(f["goods_spec"]) == {"goodsCode": "2233445566"})
    check("指定用户货源：值是字符串形态的 pageIndex/pageSize + uid（源码如此）", "getMyViewPersonProduct.action?appType=1" in f["viewed_products"]["url"]
          and plain(f["viewed_products"]) == {"pageIndex": "0", "pageSize": "30", "uid": "ab" * 16})
    check("热门类型品牌：GET、URL 不带 marketCode（源码如此）、不标 wxt", f["hot_brands"]["method"] == "GET" and "hotTypeBrands.action" in f["hot_brands"]["url"]
          and "marketCode" not in f["hot_brands"]["url"] and not wxt_of(f["hot_brands"]))
    check("最近售出：aliyizhan.com、index / size 4 / goodsCode", "aliyizhan.com/product/getRecentlySaleList.action?index=0&size=4&goodsCode=2233445566" in f["recent_sales"]["url"])
    check("试过不通的 3 个已移出白名单：指定它们会被拒并说明原因",
          set(FAILED) == {"source_notice", "week_info", "recent_deals"} and not (set(FAILED) & set(ENDPOINTS))
          and all("试过、不通" in (dies(lambda n=n: parse_ids([n])) or "") for n in FAILED))
    check("关注的商家：明文体 pageIndex / pageSize 10 / normal 2（源码 FocusFragmentV2）", plain(f["followed_merchants"]) == {"pageIndex": 0, "pageSize": 10, "normal": 2})
    check("评价排行：pageIndex / type 0 / 空 typeId", "getAppraiseList?marketCode=gz&pageIndex=0&type=0&typeId=&" in f["appraise_list"]["url"])
    check("评价预览：sellerUid", "previewAppraise?marketCode=gz&sellerUid=" + "ab" * 16 in f["appraise_preview"]["url"])
    check("投诉明细：sellerUid 用登录账号自己的 id（源码 TouSuFragment 如此）", plain(f["complaints"]) == {"pageIndex": "0", "pageSize": "30", "sellerUid": "cd" * 16})
    check("客服评价：pageIndex / pageSize 10", "kefuCommentList?marketCode=gz&pageIndex=0&pageSize=10&" in f["kefu_reviews"]["url"])
    check("轮播：type 2 / pageSize 10（源码 getCarouselList2(2, 10)）", "getCarouselList?marketCode=gz&type=2&pageSize=10&" in f["carousel"]["url"])
    check("白名单里的这些都要会话、都带 equipUUID", all("Cookie" in r["headers"] and "equipUUID=" in r["url"] for r in f.values()))
    check("白名单里没有写接口（全部是源码里标成读的，外加登录单独处理）", all(e["method"] in ("GET", "POST") for e in ENDPOINTS.values()) and "appInfo" not in ENDPOINTS)
    # name@页码：同一批里取多页
    check("name@页码 解析：login timeline@0 timeline@1", parse_ids(["login", "timeline@0", "timeline@1"]) == [("timeline", 0), ("timeline", 1)])
    check("name@页码：页码不合法不发", (dies(lambda: parse_ids(["timeline@x"])) or "").startswith("页码"))
    check("name@页码：同名同页重复不发", (dies(lambda: parse_ids(["timeline@1", "timeline@1"])) or "").startswith("接口重复"))
    pg = steps_for(idn, ["timeline@0", "timeline@1"], ns, "<占位>")
    pt0, pt1 = (w.decrypt_body(r["url"], r["body"]) for _, r, _ in pg)
    check("name@页码：两条请求的体只差 pageIndex", pt0.replace('"pageIndex":0', '"pageIndex":1') == pt1 and "第 1 页" in pg[1][0])
    # 闸门（只调 gate，不发送）。批准说明一律用带时间的，免得检查因为别的原因「碰巧」通过
    def g(ids, **kw):
        kw.setdefault("used", 0)                                   # 自测不读真实台账：当天已发数一律用假数
        return gate(ids, argparse.Namespace(**{"page": 0, "size": 30, "pid": "1117962134", "keyword": "羽绒服", "uid": "ab" * 16, "goods": "", "max": 2, **{k: v for k, v in kw.items() if k != "used"}}),
                    quiet=True, used=kw["used"])
    A = "用户 13:40 批准"

    def refused(name, ids, expect, **kw):
        why = dies(lambda: g(ids, **kw))
        check("闸门：%s → 不发" % name, why is not None and expect in why)
    check("闸门（对照）：批准说明合规时放行 1 条", g(["now_city"], send=True, approval=A) == 1)
    check("闸门：不带 --send 不发", g(["now_city"], send=False, approval=A) == 0)
    check("闸门：不带 --approval 不发", g(["now_city"], send=True, approval="") == 0)
    refused("批准说明太短", ["now_city"], "至少 6 个字", send=True, approval="好")
    refused("批准说明没有时间（13:26 误发的那种）", ["now_city"], "批准的时间", send=True, approval="用户批准这一次")
    refused("批准说明带「测试」字样", ["now_city"], "测试", send=True, approval="测试 13:40")
    refused("超过 --max", ["login", "timeline", "sticky"], "超过 --max", send=True, approval=A)
    refused("--max 超过硬上限", ["now_city"], "只能在 1 到", send=True, approval=A, max=99)
    refused("货号不合法", ["product_detail"], "--pid", send=True, approval=A, pid="../x")
    refused("不在白名单", ["appInfo"], "不认识的接口", send=True, approval=A)
    refused("size 超范围", ["timeline"], "--size", send=True, approval=A, size=200, max=3)
    refused("缺关键词", ["timeline_search"], "--keyword", send=True, approval=A, keyword="")
    refused("缺 uid", ["store_info"], "--uid", send=True, approval=A, uid="")
    refused("商品推荐缺 pid", ["product_recommend"], "--pid", send=True, approval=A, pid="", max=3)
    refused("用户基本信息缺 uid", ["base_user_info"], "--uid", send=True, approval=A, uid="", max=3)
    refused("商家评价缺 uid", ["store_reviews"], "--uid", send=True, approval=A, uid="", max=3)
    check("闸门（对照）：商家搜索不填关键词也放行 2 条", g(["merchant_search"], send=True, approval=A, keyword="", max=3) == 2)
    refused("商家搜索关键词太长", ["merchant_search"], "--keyword", send=True, approval=A, keyword="长" * 41, max=3)
    refused("两批合成一批超过 --max", ["login", "merchant_search", "base_user_info", "store_reviews", "product_recommend"], "超过 --max", send=True, approval=A, max=3)
    refused("语音时间线缺关键词", ["voice_timeline"], "--keyword", send=True, approval=A, keyword="", max=3)
    refused("商品规格缺货号", ["goods_spec"], "--goods", send=True, approval=A, goods="", max=3)
    refused("最近售出缺货号", ["recent_sales"], "--goods", send=True, approval=A, goods="", max=3)
    refused("货号不合法", ["goods_spec"], "--goods", send=True, approval=A, goods="12 34", max=3)
    refused("评价预览缺 uid", ["appraise_preview"], "--uid", send=True, approval=A, uid="", max=3)
    check("闸门（对照）：登录 + 3 条读正好 4 条放行", g(["complaints", "carousel", "goods_spec"], send=True, approval=A, goods="2233445566", max=4) == 4)
    refused("当天额度已用完", ["now_city"], "超过上限", send=True, approval=A, used=DAY_CAP)
    check("闸门（对照）：当天额度还差 1 条时放行 1 条", g(["now_city"], send=True, approval=A, used=DAY_CAP - 1) == 1)
    check("闸门：--offline 不查批准说明里的「测试」字样（它本来就不联网）", g(["now_city"], send=True, approval="离线回放测试", offline=True) == 1)
    check("闸门：--offline 的批准说明没有时间也放行", g(["now_city"], send=True, approval="离线回放不带时间", offline=True) == 1)
    # 响应判断与解密路径
    GZ = w.build("GET", G + "market/getNowCity.action?marketCode=gz")
    AL = w.build("GET", "https://aliyizhan.com/chatmessages/getMarketUnReadOrderMsgCount.action")
    good = '{"encrypt":false,"code":null,"msg":null,"data":{"createTime":null,"count":0},"success":true}'
    ecb = lambda t: w.encrypt_body(G + "x.action", t)[0]
    cbc = lambda t: w.encrypt_body("https://aliyizhan.com/x.action", t)[0]
    WXT = [("Content-Type", "application/wxt;charset=UTF-8")]
    cases = [("gz wxt", GZ, 200, WXT, ecb(good), True), ("aliyizhan wxt CBC", AL, 200, WXT, cbc(good), True),
             ("aliyizhan 明文", AL, 200, [], good.encode(), True), ("U1008", GZ, 200, WXT, ecb('{"msg":"x","code":"U1008","success":false}'), False),
             ("HTTP 403", AL, 403, WXT, cbc(good), False), ("验证页", AL, 200, [("Content-Type", "text/html")], b"<html>captcha</html>", False),
             ("wxt 乱码", AL, 200, WXT, bytes(range(64)), False), ("wxt 空体", AL, 200, WXT, b"", False)]
    for name, req, st, hl, data, want in cases:
        try:
            judge(req, st, hl, data)
            got = True
        except Stop:
            got = False
        check("响应判断：%s → %s" % (name, "放行" if want else "停"), got == want)
    # 端到端（假传输）：登录 1 次 → 读 3 条
    tmp = Path(tempfile.mkdtemp(prefix="gxhy_selftest_"))
    ledger, out_root = tmp / "ledger.jsonl", tmp / "runs"
    fl = next(x for x in exchanges() if "appInfo.action" in x["url"])["response"]
    b6 = json.loads((LIVE / "20261215_batch6_bodies.json").read_text(encoding="utf-8"))
    SESS = "ef" * 16
    canned = {"appInfo.action": (200, WXT + [("Set-Cookie", "JSESSIONID=%s;domain=aliyizhan.com;path=/;Secure;HttpOnly" % SESS)], ecb(fl)),
              "getMarketFriendsTimeLineV6.action": (200, WXT, ecb(b6["getMarketFriendsTimeLineV6"]["plaintext"])),
              "getMarketUnReadOrderMsgCount.action": (200, [("Content-Type", "application/json;charset=UTF-8")], good.encode()),
              "getNowCity.action": (200, WXT, ecb(good))}
    for k in ("findArchivesMouths.action", "getBaseUserInfo"):      # 14:15 加的四个：两个加密响应、两个明文
        canned[k] = (200, WXT, ecb(good))
    for k in ("appraiseList", "productRecommend"):
        canned[k] = (200, [("Content-Type", "application/json;charset=UTF-8")], good.encode())
    seen, cookies = [], []

    def fake(req):
        seen.append(urlsplit(req["url"]).path.rsplit("/", 1)[-1])
        cookies.append(req["headers"].get("Cookie"))
        return canned[seen[-1]] + (1,)
    results, bodies = execute(["timeline", "unread_count", "now_city"], ns, "自测（假传输，不联网）", transport=fake, gap=0, log=lambda *_: None,
                              ledger=ledger, out_root=out_root, mode="offline")
    check("端到端：登录 1 次 + 读 3 条，顺序正确", seen == ["appInfo.action", "getMarketFriendsTimeLineV6.action", "getMarketUnReadOrderMsgCount.action", "getNowCity.action"])
    check("端到端：读请求带的是登录发回的真会话，不是占位符", cookies == [None, "JSESSIONID=%s;" % SESS, "JSESSIONID=%s;" % SESS, None])
    check("端到端：登录响应的明文不落盘、读接口的各落 1 份", sorted(bodies) == ["getMarketFriendsTimeLineV6", "getMarketUnReadOrderMsgCount", "getNowCity"])
    dump = json.dumps(results, ensure_ascii=False) + "".join(bodies.values()) + (ledger.read_text(encoding="utf-8")) + json.dumps(
        [json.loads(p.read_text(encoding="utf-8")) for p in out_root.rglob("*.json")], ensure_ascii=False)
    check("端到端：台账、记录、明文里都没有会话号和设备标识的明文", SESS not in dump and idn.uuid not in dump and idn.secrets[-1] not in dump)
    check("端到端：台账先记 sent 再记 result，各 4 行", [json.loads(x)["ev"] for x in ledger.read_text(encoding="utf-8").splitlines()] == ["sent", "result"] * 4)
    check("端到端：4 条都是放行", len(results) == 4 and all("stop_reason" not in r and "error" not in r for r in results))
    # 端到端（假传输）：第 1 条读回 U1008 就停，后面的不发
    seen.clear()
    bad = dict(canned, **{"getMarketUnReadOrderMsgCount.action": (200, WXT, ecb('{"msg":"x","code":"U1008","success":false}'))})

    def fake_bad(req):
        seen.append(urlsplit(req["url"]).path.rsplit("/", 1)[-1])
        return (bad.get(seen[-1]) or canned.get(seen[-1])) + (1,)
    results, _ = execute(["unread_count", "now_city"], ns, "自测（假传输，不联网）", transport=fake_bad, gap=0, log=lambda *_: None,
                         ledger=ledger, out_root=out_root, mode="offline")
    check("端到端：第 1 条读回 U1008 就停，后面的不发", seen == ["appInfo.action", "getMarketUnReadOrderMsgCount.action"] and "U1008" in results[-1].get("stop_reason", ""))
    # 端到端（假传输）：登录本身回 U1008 → 停，一条读都不发
    seen.clear()
    bad_login = dict(canned, **{"appInfo.action": (200, WXT + [("Set-Cookie", "JSESSIONID=%s;" % SESS)], ecb('{"msg":"x","code":"U1008","success":false}'))})

    def fake_login(req):
        seen.append(urlsplit(req["url"]).path.rsplit("/", 1)[-1])
        return (bad_login.get(seen[-1]) or canned.get(seen[-1])) + (1,)
    results, _ = execute(["timeline"], ns, "自测（假传输，不联网）", transport=fake_login, gap=0, log=lambda *_: None, ledger=ledger, out_root=out_root, mode="offline")
    check("端到端：登录回 U1008 就停，读接口不发", seen == ["appInfo.action"])
    # 端到端（假传输）：登录响应结构不对（没有 user 对象）→ 停，不崩
    seen.clear()
    malformed = dict(canned, **{"appInfo.action": (200, WXT + [("Set-Cookie", "JSESSIONID=%s;" % SESS)], ecb(good))})

    def fake_malformed(req):
        seen.append(urlsplit(req["url"]).path.rsplit("/", 1)[-1])
        return (malformed.get(seen[-1]) or canned.get(seen[-1])) + (1,)
    results, _ = execute(["timeline"], ns, "自测（假传输，不联网）", transport=fake_malformed, gap=0, log=lambda *_: None,
                         ledger=ledger, out_root=out_root, mode="offline")
    check("端到端：登录响应结构不对就停，不崩", seen == ["appInfo.action"] and "结构不对" in results[-1].get("stop_reason", ""))
    # 端到端（假传输）：同路径的两个接口（timeline、timeline_search）各存各的明文
    seen.clear()
    results, bodies = execute(["timeline", "timeline_search"], ns, "自测（假传输，不联网）", transport=fake, gap=0, log=lambda *_: None,
                              ledger=ledger, out_root=out_root, mode="offline")
    check("端到端：同路径的两个接口各存各的明文", sorted(bodies) == ["getMarketFriendsTimeLineV6", "timeline_search@getMarketFriendsTimeLineV6"])
    # 端到端（假传输）：同一批里取第 0、1 页
    seen.clear()
    results, bodies = execute(["timeline@0", "timeline@1"], ns, "自测（假传输，不联网）", transport=fake, gap=0, log=lambda *_: None,
                              ledger=ledger, out_root=out_root, mode="offline")
    check("端到端：同一批里取第 0、1 页，两条都发、明文各存各的",
          len(results) == 3 and sorted(bodies) == ["getMarketFriendsTimeLineV6", "timeline.p1@getMarketFriendsTimeLineV6"])
    # 端到端（假传输）：14:15 加的四个接口各走一遍（商家搜索是加密体，用户基本信息是加密响应）
    seen.clear()
    results, bodies = execute(["merchant_search", "base_user_info", "store_reviews", "product_recommend"], ns, "自测（假传输，不联网）", transport=fake, gap=0, log=lambda *_: None,
                              ledger=ledger, out_root=out_root, mode="offline")
    check("端到端：新加的四个接口 登录 1 次 + 读 4 条，明文各存一份",
          seen == ["appInfo.action", "findArchivesMouths.action", "getBaseUserInfo", "appraiseList", "productRecommend"] and len(results) == 5
          and sorted(bodies) == ["appraiseList", "findArchivesMouths", "getBaseUserInfo", "productRecommend"]
          and all("stop_reason" not in r and "error" not in r for r in results))
    seen.clear()
    bad_new = dict(canned, **{"getBaseUserInfo": (200, WXT, ecb('{"msg":"x","code":"U1008","success":false}'))})

    def fake_new(req):
        seen.append(urlsplit(req["url"]).path.rsplit("/", 1)[-1])
        return (bad_new.get(seen[-1]) or canned.get(seen[-1])) + (1,)
    results, _ = execute(["merchant_search", "base_user_info", "store_reviews"], ns, "自测（假传输，不联网）", transport=fake_new, gap=0, log=lambda *_: None,
                         ledger=ledger, out_root=out_root, mode="offline")
    check("端到端：新接口回 U1008 就停，后面的不发",
          seen == ["appInfo.action", "findArchivesMouths.action", "getBaseUserInfo"] and "U1008" in results[-1].get("stop_reason", ""))
    # 端到端（假传输）：投诉明细的 sellerUid 取的是登录响应里账号自己的 id；这个 id 不出现在台账、记录、明文里
    seen.clear()
    got = {}

    def fake_me(req):
        k = urlsplit(req["url"]).path.rsplit("/", 1)[-1]
        seen.append(k)
        if k == "complaintDetailsListV2":
            got["body"] = json.loads(req["body"])
        return (canned.get(k) or ((200, WXT, ecb(good)) if w.is_gz(req["url"]) else (200, [("Content-Type", "application/json;charset=UTF-8")], good.encode()))) + (1,)
    results, bodies = execute(["complaints", "goods_spec", "carousel"], ns15, "自测（假传输，不联网）", transport=fake_me, gap=0, log=lambda *_: None,
                              ledger=ledger, out_root=out_root, mode="offline")
    own = str(json.loads(fl)["data"]["user"]["id"])
    check("端到端：投诉明细的 sellerUid 就是登录发回的账号自己的 id",
          seen == ["appInfo.action", "complaintDetailsListV2", "findGoodsSpec.action", "getCarouselList"]
          and got.get("body") == {"pageIndex": "0", "pageSize": "30", "sellerUid": own} and len(results) == 4)
    dump = json.dumps(results, ensure_ascii=False) + "".join(bodies.values()) + ledger.read_text(encoding="utf-8") + json.dumps(
        [json.loads(p.read_text(encoding="utf-8")) for p in out_root.rglob("*.json")], ensure_ascii=False)
    check("端到端：账号自己的 id 不出现在台账、记录、明文里", own not in dump)
    # 端到端（假传输）：网络层抛异常 → 记录后停，不重试
    calls = []

    def fake_die(req):
        calls.append(1)
        raise OSError("network down")
    results, _ = execute(["now_city"], ns, "自测（假传输，不联网）", transport=fake_die, gap=0, log=lambda *_: None, ledger=ledger, out_root=out_root, mode="offline")
    check("端到端：网络层出错只发 1 次、不重试、记录里有 error", calls == [1] and "error" in results[-1])
    shutil.rmtree(tmp, ignore_errors=True)                        # 临时台账和临时输出一并清掉
    print("自测结束：失败 %d 项。全程用假传输、临时台账和临时目录，没有联网，也没碰真实台账。" % ok[0])
    return ok[0]


def main(argv):
    ap = argparse.ArgumentParser(description="共享货源 App 后端的只读客户端（带护栏）。不带 --send 和 --approval 只预演。")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="列出允许的读接口")
    sub.add_parser("selftest", help="离线自测，不联网")
    for name in ("plan", "get"):
        p = sub.add_parser(name, help="只构造、打印（不联网）" if name == "plan" else "发送（要 --send 和 --approval）")
        p.add_argument("endpoints", nargs="+", help="接口名，可加 login 表示需要登录；见 list")
        p.add_argument("--page", type=int, default=0)
        p.add_argument("--size", type=int, default=30)
        p.add_argument("--pid", default="", help="商品详情的货号（时间线里每条的 code）；商品推荐要用货源的 32 位 id（每条的 id）")
        p.add_argument("--keyword", default="", help="搜索关键词（timeline_search、keyword_suggest 必填；merchant_search 可不填）")
        p.add_argument("--uid", default="", help="商家 uid（store_info、store_products、base_user_info、store_reviews、viewed_products、week_info、appraise_preview；商家列表里每条的 uid）")
        p.add_argument("--goods", default="", help="10 位货号（goods_spec、recent_sales；时间线、店铺货源里每条的 code）")
        p.add_argument("--max", type=int, default=2, help="这次最多发几条（含登录），默认 2，上限 %d" % HARD_MAX)
        p.add_argument("--send", action="store_true", help="真的发送")
        p.add_argument("--approval", default="", help="用户这一次的批准说明，要带时间，会记进台账")
        p.add_argument("--offline", action="store_true", help="离线回放：用抓到的真实响应当假传输，台账和输出写临时目录，不联网")
    args = ap.parse_args(argv)                                     # 选项要写在接口名前面：plan --pid X product_detail merchants
    if args.cmd == "list":
        print("%-16s %-10s %-5s %-5s %-14s %s" % ("接口名", "说明", "方法", "会话", "额外参数", "电脑直发成功"))
        for n, e in ENDPOINTS.items():
            extra = "、".join(x for x, on in (("--pid", e["pid"]), ("--keyword", e.get("keyword")), ("--uid", e.get("uid")), ("--goods", e.get("goods")), ("登录账号id", e.get("me"))) if on)
            print("%-16s %-10s %-5s %-5s %-14s %s" % (n, e["title"], e["method"], "要" if e["need"] else "不要", extra, e["verified"] or "还没发过"))
        print("当天台账里已发送 %d 条，上限 %d。" % (ledger_sent_today(LEDGER), DAY_CAP))
        for n, why in FAILED.items():
            print("试过、不通，不再发——%s：%s" % (n, why))
        return 0
    if args.cmd == "selftest":
        return 1 if selftest() else 0
    names = names_of(args.endpoints)
    check_args(args, names)
    idn = Identity()
    login = [("登录", idn.login_request(), None)] if need_session(args.endpoints, names) else []
    steps = login + steps_for(idn, parse_ids(args.endpoints), args, "<登录发回的 JSESSIONID>" if login else None, "<登录账号自己的 id>")
    print("将按顺序发 %d 条（间隔 %.0f 秒）：" % (len(steps), GAP))
    describe(steps)
    if gate(args.endpoints, args) == 0:
        return 0
    if args.offline:
        tmp = Path(tempfile.mkdtemp(prefix="gxhy_offline_"))
        try:
            results, _ = execute(args.endpoints, args, args.approval.strip(), transport=offline_transport, ledger=tmp / "ledger.jsonl",
                                 out_root=tmp / "runs", mode="offline")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)                 # 回放用的临时台账和输出不留
        print("--offline：没有联网，临时目录已清掉。")
    else:
        results, _ = execute(args.endpoints, args, args.approval.strip())
    return 0 if all("stop_reason" not in r and "error" not in r for r in results) else 3


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
