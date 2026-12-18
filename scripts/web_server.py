#!/usr/bin/env python3
"""共享货源 App 后端的本地接口服务：给 web 前端（web/ 目录里的静态页面）用。

页面只跟这个服务说话（http://127.0.0.1:<端口>/api/...），由它去调 App 的后端。发请求的部分直接用 scripts/app_client.py
（白名单、构造器、响应判断、停止条件、台账格式都是那一套代码），这里不另写一份。

两种模式：
  · 离线（默认）：数据来自 web/fixtures/data.json（scripts/web_fixtures.py 生成的假数据），一个字节都不往外发。做界面、改样式都用它。
  · 真发：必须同时给 --send、--approval "<谁 几点 说：可以>"（要带时间）和 --budget <本次最多发几条>，缺任何一个都按离线启动并说明原因。
      登录（appInfo.action）在本次运行里只做一次；每条请求都记进 artifacts/live_calls/ledger.jsonl（via = web）；
      遇到停止条件（非 200、success 不为 true、像验证页、网络出错）就停，之后一律拒绝，直到重启服务；
      「电脑没发过的接口或参数组合」（/api/catalog 里 tier 为 2 的）真发时还要再加 --allow-unverified 才放行；
      某个 tier 2 接口在服务端已经失效时，重启时加 --block-unverified <接口名,逗号分隔> 把它单独拦住（加了 --allow-unverified 也不发它）；
      联系方式（微信号、手机号）默认打码后再给页面，启动时加 --show-contact 才原样给。

用法（仓库根；python -I）：
  python -I -X utf8 scripts/web_server.py                       # 离线模式，http://127.0.0.1:8787，托管 web/ 目录
  python -I -X utf8 scripts/web_server.py --port 9000 --web-dir artifacts/web_ui
  python -I -X utf8 scripts/web_server.py --send --approval "用户 16:30 说：可以联调，预算 12 条" --budget 12
  python -I -X utf8 scripts/web_server.py --host 0.0.0.0 --port 9002 --allow-host 192.0.2.1:9002 --send ...   # 部署在服务器上、用公网地址打开（2026-12-18 加，默认不开）
  python -I -X utf8 scripts/web_server.py selftest              # 离线自测：只在 127.0.0.1 的临时端口上起一次服务，不碰真实台账
  （端口上已经有别的服务在听时不起、直接报错——Windows 上两个进程是能绑同一个端口的，请求会被先绑的那个接走。）
  （默认只监听 127.0.0.1。要让别的机器访问：--host 0.0.0.0 加 --allow-host <浏览器地址栏里的主机名:端口>，Host 不在本机和这个名单里的一律 403。
    服务没有登录和密码，对外监听前先在网络层限制来源，比如云主机的安全组只放行自己的 IP。）

本地接口（默认只监听 127.0.0.1；不开跨域。页面放在 web/ 目录里由本服务托管，或者用开发服务器的代理把 /api 和 /img 转过来）：
  GET  /api/status        运行状态：模式、预算、已发条数、是否已停、游客账号的几个标志
  GET  /api/catalog       能调的接口目录：每个接口要哪些参数、电脑发过没有、返回什么
  POST /api/call          {"endpoint": "timeline", "page": 0, "keyword": "", "uid": "", "pid": "", "goods": ""}
  GET  /img/ph/<类别>/<名字>.svg   离线模式的占位图
  GET  / 其它路径          web/ 目录里的静态文件（前端放这里）
"""
import argparse
import base64
import hashlib
import http.client
import json
import re
import shutil
import socket
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, parse_qsl, unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import api_v1
import app_client as c  # 白名单、构造器、响应判断、台账格式：都用它的
import web_fixtures as fx  # 离线夹具：生成与自检

WEB = ROOT / "web"
FIXTURES = WEB / "fixtures" / "data.json"
WEB_RUNS = c.LIVE / "web_runs"                 # 真发模式下每条请求的元数据（不存响应体）
HARD_BUDGET = 100000  # --budget 单次运行上限，实际发送仍受每日上限约束。
MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
        ".json": "application/json; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
        ".gif": "image/gif", ".ico": "image/x-icon", ".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf", ".map": "application/json",
        ".txt": "text/plain; charset=utf-8", ".xml": "application/xml", ".webmanifest": "application/manifest+json"}
KIND_LABEL = {"goods": "示例图", "avatar": "头像", "banner": "推广图", "icon": "分类", "back": "店招", "review": "评价图", "label": "标签", "qr": "二维码", "misc": "图片"}
PALETTE = ["#F6D5D8", "#D5E3F6", "#D9F0D8", "#F6EBD0", "#E6D8F3", "#D6EFEF", "#F3DCC8", "#DDE8D9"]

# ---------------------------------------------------------------- 接口目录
# tier 1：这种形态（URL、方法、头、体里的键和固定值）电脑发过并读通，时间见 verified。
# tier 2：App 首启见过、或者源码里有调用点，但电脑没发过这种形态——要么是新接口，要么是同一个接口换了参数值。
E, G = c.ENDPOINTS, c.G
WEB_API = {}


def _add(name, base=None, about="", **kw):
    spec = dict(E[base]) if base else {}
    spec.update(kw)
    spec.update(name=name, about=about)
    WEB_API[name] = spec


_add("now_city", "now_city", "当前城市（含客服微信、小程序码等联系方式）")
_add("hot_keywords", "hot_keywords", "搜索页的「搜索热词」：[{score, name}]，score 界面上不显示")
_add("all_types", "all_types", "全部分类、人群、服务、退货期限、品牌（筛选页和「商户」页顶部的分类条用）")
_add("sticky", "sticky", "推广位：10 张图，每条 {id, uid, image, create_time, end_time, action, ext…}")
_add("timeline", "timeline", "「找货」页的两列货源流：data.result 是货源数组；data.superShow、data.attr 在这一页不展示")
_add("unread_count", "unread_count", "未读订单消息数：data.count")
_add("product_detail", "product_detail", "商品详情：data.product（货源）、data.archies（商家）、data.storeAppraiseStatistics（店铺评分）、data.storeAppraise[]（评价预览）")
_add("merchants", "merchants", "「商户」页按分类的商家格子（每页最多 80 个商家）；带 typeId 是点了某个分类之后的那一页（2026-12-18 起算已验证，真发不用 --allow-unverified，见 TYPE_ID_VERIFIED）", page=True,
     params=lambda a: {"pageIndex": a.page, "pageSize": 80, "typeId": a.type_id, "source": "0"}, extra={"typeId": ""})
_add("timeline_search", "timeline_search", "按关键词搜货源：结构和 timeline 相同（data.result 是货源数组）。2026-12-18 起搜索结果页打字的关键词用它（App 的 VoiceResultActivity 对打字的关键词也是这个接口带 keyWord）。带筛选条件时另带 crowdId / serviceId / bTypeId / sTypeId / attrName / brand 里的若干个（App 的筛选页）",
     params=lambda a: dict({"pageIndex": a.page, "pageSize": a.size, "attention": 1, "online": 0, "assure": 0, "keyWord": a.keyword}, **search_filters(a)), filters=True)
_add("keyword_suggest", "keyword_suggest", "搜索联想词：字符串数组")
_add("store_info", "store_info", "商家主页头部：data.archies（商家）、data.user（商家账号）、data.userLabel[]（分类标签）等")
def store_products_params(a):
    """店铺货源的请求体，照 App 的两处：MerchantHomeModel.requestProduct（商家主页：带 mediaType 2；搜关键词时 keyWord 加 type 4）、
    MerchantSearchViewModel.requestProduct（店铺分类页签：type 1 加 labels [分类 id]，不带 mediaType）"""
    if a.label:                                         # 分类页里搜关键词时两个都带（先 put type 4、再被 type 1 覆盖，键的顺序也照这个来）
        return dict({"uid": a.uid, "pageSize": a.size, "pageIndex": a.page}, **({"keyWord": a.keyword} if a.keyword else {}), type=1, labels=[a.label])
    return dict({"uid": a.uid, "pageSize": a.size, "pageIndex": a.page, "mediaType": 2}, **({"keyWord": a.keyword, "type": 4} if a.keyword else {}))


_add("store_products", "store_products", "商家主页的货源列表（带发布者 pvo）；带 keyword 是店内搜索（keyWord 加 type 4）；带 label 是店铺分类页签里的列表（type 1 加 labels [分类 id]）",
     params=store_products_params, keyword="optional", label=True)
_add("merchant_search", "merchant_search", "商家搜索：商家数组；不填关键词就是默认列表。ktype 1 搜商家名/简介，2 搜微信找商家", page=True,
     params=lambda a: {"pageIndex": a.page, "marketId": "", "pageSize": 30, "typeId": "", "source": 0, "ktype": a.ktype, "keyword": a.keyword},
     extra={"ktype": (1, 2)}, type_names={"ktype": {1: "搜商家名/简介", 2: "搜微信找商家"}})
_add("base_user_info", "base_user_info", "用户名片弹窗：{nickName, createMessage, iconUrl, id}")
_add("store_reviews", "store_reviews", "商家评价列表：每条含评价人 userVO、被评商家 archivesMouthsVO、商品 orderGoodsVO[]、图片 pictureUrlList[]",
     extra={"type": (0, 1, 2)}, type_names={"type": {0: "全部", 1: "有图", 2: "好评"}})
_add("product_recommend", "product_recommend", "商品详情页底部的推荐货源（每条和店铺货源同构，pvo 为空）")
_add("voice_timeline", "voice_timeline", "语音搜索：只有语音识别出来的话才走它（App 的 VoiceResultActivity 里 mSpeechResultStr 不为空时）；打字的关键词走 timeline_search。识别不了的说法上游回 success:false（code -1 加一句提示），这一种按「没有识别」处理，不算停止条件（2026-12-18 加，见 VOICE_UNRECOGNIZED）")
_add("merchants_by_type", "merchants_by_type", "按类型分组的商家入口（App 这一版没有页面用它）")
_add("goods_spec", "goods_spec", "商品规格弹窗：data.goodsSpec[] 每项 {specName, specGoodsPrice, specGoodsStorage, specSaleNum…}（界面只显示 specName）")
_add("viewed_products", "viewed_products", "「我在该店铺浏览过的货」：货源数组（游客态多半是空的）")
_add("hot_brands", "hot_brands", "筛选页的「热门品牌」：{类型id: [{id, name, icon, eng, search…}]}")
_add("recent_sales", "recent_sales", "商品详情的「最近购买」：{total, monthSaleCount, list[]}")
_add("followed_merchants", "followed_merchants", "关注页「异常商家」子页签的旧形态（normal=2、每页 10）；游客态是空数组")
_add("appraise_list", "appraise_list", "评价榜单：每条结构同商家评价，另带被评商家 archivesMouthsVO；type 0 最新、1 总榜",
     extra={"type": (0, 1)}, type_names={"type": {0: "最新", 1: "总榜"}})
_add("appraise_preview", "appraise_preview", "商家评价页顶部统计：好评率 overallScoreRate、三项评分均值、pictureNum、allNum")
_add("complaints", "complaints", "售后记录（登录账号自己作为商家的投诉明细；游客态是空数组）")
_add("carousel", "carousel", "好评播报的数据：[{nickName, iconUrl, orderPrice, timeDiff, createdTime, sysTime}]（App 里没找到展示它的调用点）")
# 下面四个 2026-12-15 18:24–18:26 经本服务从电脑发过并读通（当时按 tier 2 放行的）。换了榜单类型、关注页签，或带了分类 / 人群 / 关键词的形态没发过，仍按 tier 2 处理（见 VERIFIED_EXTRA 和 tier_of）
_add("category_search", title="首页分类图标", about="「找货」页那排圆形分类图标（9 个，界面自己再补一个「更多」）；图标地址不在返回里，见 /api/catalog 的 image 部分", verified="18:24",
     need=True, method="GET", url=G + "marketTypeStore/categorySearchList?marketCode=gz&size=9", wxt=False, params=None, pid=False)
_add("ads_keyword", title="搜索框轮播词", about="「找货」页搜索框里轮播的提示词：字符串数组", verified="18:24",
     need=True, method="GET", url=G + "keyword/adsKeyWord.action?marketCode=gz", wxt=True, params=None, pid=False)
_add("rank_merchants", title="榜单商家", about="「榜单」页六个子页签的商家列表，source 选榜单", verified="18:26",
     need=True, method="POST", url=G + "market/findArchivesMouths.action?marketCode=gz", wxt=True, pid=False,
     params=lambda a: {"pageIndex": a.page, "pageSize": 30, "source": a.source, "typeId": a.type_id, "crow": a.crow},
     extra={"source": (5, 7, 8, 9, 10, 11), "typeId": "", "crow": ""},
     type_names={"source": {5: "本月销量", 7: "入驻时长", 8: "担保排行", 9: "发货速度", 10: "回复速度", 11: "退货款率"}, "typeId": "分类 id，可空", "crow": "人群 id，可空"})
_add("follow_list", title="关注页列表", about="「关注」页三个子页签的列表，normal 选页签；带关键词时按关键词搜、normal 自动按 0 发（源码如此）", verified="18:26",
     need=True, method="POST", url=G + "market/findMarketArchivesMouthsByAttention.action?marketCode=gz", wxt=False, pid=False, keyword="optional",
     params=lambda a: {"pageIndex": a.page, "pageSize": 30, "keyword": a.keyword, "normal": 0 if a.keyword else a.normal},
     extra={"normal": (0, 1, 2, 3)}, type_names={"normal": {0: "全部", 1: "我的关注", 2: "异常商家", 3: "即将到期"}})

# 下面两个 2026-12-16 加：「消息」页顶上的两行（MessageFragment）。system_notices 的「第 0 页、每页 1 条」在 12-16 12:45 的真机抓包里原样都有
# （App 走 HTTP/2 发的），自测拿抓包逐项对拍，所以这一种形态算 tier 1；列表页的「每页 30 条」和翻页只有源码依据，算 tier 2。order_notices 只有源码依据，算 tier 2。
_add("system_notices", "system_notices", "「消息」页「官方通知」一行（size 1 取最新一条）和「系统消息」列表（每页 30 条）：[{id, title, desc, url, imgurl, createTime, type, ext…}]")
_add("order_notices", "order_notices", "「订单通知」列表：OrderNoticeEntity 数组；游客态多半是空的")
PAGED = {"timeline", "timeline_search", "voice_timeline", "store_products", "store_reviews", "appraise_list", "rank_merchants", "follow_list", "merchant_search",
         "system_notices", "order_notices", "merchants"}
SIZEABLE = {"timeline", "timeline_search", "store_products", "system_notices"}
for _n in ("store_reviews", "appraise_list"):        # 这两个的 type 是 URL 里的参数（电脑发过的是 0）
    WEB_API[_n]["url"] = E[_n]["url"].replace("type=0", "type={type}")
DEFAULT_EXTRA = {"type": 0, "source": 8, "normal": 1, "ktype": 1}
# 扩展参数取这些值时电脑发过；换值就没发过。键是页面传的参数名，EXTRA_ATTR 把它对应到 args 里的字段名
EXTRA_ATTR = {"type": "type", "ktype": "ktype", "source": "source", "normal": "normal", "typeId": "type_id", "crow": "crow"}
VERIFIED_EXTRA = {"type": 0, "ktype": 1, "source": 8, "normal": 1, "typeId": "", "crow": ""}
# 带分类 id 的形态里只有一种电脑发过：「商户」页点某一栏分类（merchants 带 typeId）。请求体和 App 的 MerchantFragment.requestMerchantData、
# HomeFragment.initView 一致（typeId 是这一栏分类 id 的字符串、source "0"、每页 80），2026-12-16 16:17 从电脑发过 typeId "4"（200、80 条）；
# 换一栏只是换 id，所以 2026-12-18 起整个算 tier 1。榜单页带分类（rank_merchants 带 typeId）没发过，仍是 tier 2。
TYPE_ID_VERIFIED = {"merchants"}
# 语音搜索（voice_timeline）识别不了说法时，上游正常回的是 success:false、code -1 加一句提示；App 里是把这句提示 toast 出来、留在页面上
# （VoiceResultActivity 的 onResult）。这不是登录失效或风控，所以只有这一种不算停止条件（2026-12-18 加：网页把打字的关键词发给了语音接口，
# 搜「鞋子」时服务因此停下过）。别的 success:false 照旧停。
VOICE_UNRECOGNIZED = "无法识别你说的商品信息"
CONTACT_KEY = re.compile(r"^(wxNumber|weChatNo|wsWx|wsWxNumber|cityWxNumber|wechatId|wx|phone|mobilePhone|cityPhone|innerPhone|qqNumber)$", re.I)


# ---------------------------------------------------------------- 构造与校验
# 搜索筛选的可选键（2026-12-16 加，照 FollowDynamicFragment.requestDynamic）：没选的不带这个键。
# serviceId 选 1 个是整数、选多个才是数组；crowdId、sTypeId 是整数数组；brand 是字符串数组；attrName 是 {序号: [选项文字]}，序号从 1 起。
FILTER_KEYS = ("crowdId", "serviceId", "bTypeId", "sTypeId", "attrName", "brand")


def search_filters(a):
    out = {}
    if a.crowd_ids:
        out["crowdId"] = list(a.crowd_ids)
    if len(a.service_ids) == 1:
        out["serviceId"] = a.service_ids[0]
    elif a.service_ids:
        out["serviceId"] = list(a.service_ids)
    if a.btype is not None:
        out["bTypeId"] = a.btype
    if a.stype:
        out["sTypeId"] = list(a.stype)
    if a.attrs:
        out["attrName"] = a.attrs
    if a.brands:
        out["brand"] = [str(x) for x in a.brands]           # App 里是 String[]，数字 id 也写成字符串
    return out


def has_filters(a):
    return bool(a.crowd_ids or a.service_ids or a.btype is not None or a.stype or a.attrs or a.brands)


def _ints(params, key):
    v = params.get(key, [])
    if isinstance(v, int) and not isinstance(v, bool):
        v = [v]
    if not isinstance(v, list) or len(v) > 20 or any(isinstance(x, bool) or not isinstance(x, int) or not 0 <= x <= 999999 for x in v):
        raise ValueError("%s 要是最多 20 个非负整数（一个也写成数组）" % key)
    return tuple(v)


def _ids(params, key):
    v = params.get(key, [])
    if isinstance(v, (str, int)) and not isinstance(v, bool):
        v = [v]
    if not isinstance(v, list) or len(v) > 20 or any(isinstance(x, bool) or not isinstance(x, (str, int)) or not re.fullmatch(r"[0-9A-Za-z_,-]{1,40}", str(x)) for x in v):
        raise ValueError("%s 要是最多 20 个 id 组成的数组" % key)
    return tuple(str(x) for x in v)


def _attrs(params):
    v = params.get("attrName", {})
    if not isinstance(v, dict) or len(v) > 30:
        raise ValueError("attrName 要是一个对象：键是从 1 起的序号，值是选项文字组成的数组")
    out = {}
    for k, val in v.items():
        if not re.fullmatch(r"[1-9][0-9]?", str(k)) or not isinstance(val, list) or not 1 <= len(val) <= 20 \
                or any(not isinstance(x, str) or not re.fullmatch(r"[^\x00-\x1f\x7f]{1,40}", x) for x in val):
            raise ValueError("attrName 的键要是从 1 起的序号，值是 1 到 20 个选项文字")
        out[str(k)] = list(val)
    return out


def ns(**kw):
    """一次接口调用的参数（名字和 app_client 的 args 相同，另加几个扩展参数）。"""
    base = dict(page=0, size=30, pid="", keyword="", uid="", goods="", me="", type=0, source=8, normal=1, type_id="", crow="", ktype=1,
                btype=None, stype=(), crowd_ids=(), service_ids=(), brands=(), attrs=None, label="")
    base.update({k: v for k, v in kw.items() if v is not None})
    return argparse.Namespace(**base)


def build_request(idn, spec, a, session):
    """按目录里的形态构造一条请求。已验证的接口构造出来的请求必须和 app_client.Identity.read_request 的逐字节相同（selftest 逐个对拍）。"""
    params = spec["params"](a) if spec["params"] else None
    cookie = "JSESSIONID=%s;" % session if spec["need"] else ""
    url = spec["url"].format(pid=a.pid, uid=a.uid or "", page=a.page, goods=a.goods or "", type=a.type)
    r = c.w.build(spec["method"], url, params=params, wxt=spec["wxt"], uuid=idn.uuid, ua=idn.ua, non_zh=True, cookie=cookie)
    assert ("Cookie" in r["headers"]) == spec["need"], "会话头的有无不对"
    return r


def cache_key(name, a):
    """缓存键：这次调用的全部参数。要能当字典的键，所以里面的列表都转成元组
    （2026-12-16 16:18 真发时，带属性筛选的那一条因为键里有列表在本地报错，没有发出去）。"""
    return (name, a.page, a.size, a.pid, a.keyword, a.uid, a.goods, a.type, a.source, a.normal, a.type_id, a.crow, a.ktype, a.label,
            a.btype, tuple(a.stype), tuple(a.crowd_ids), tuple(a.service_ids), tuple(a.brands), tuple(sorted((k, tuple(v)) for k, v in (a.attrs or {}).items())))


def tier_of(name, a):
    """这次调用的形态有没有证据：新接口（电脑没发过、抓包里也没有）是 2；系统消息只有「第 0 页、每页 1 条」在抓包里有，其余是 2；
    扩展参数不是电脑发过的那个值，或者关注页带了关键词（那种形态服务端按 normal=0 处理），也是 2。
    例外是 TYPE_ID_VERIFIED 里的商户页带分类：typeId 换成哪一栏都算 1。"""
    extra = WEB_API[name].get("extra") or {}
    if name == "timeline_search" and has_filters(a):        # 带筛选条件的搜索、店内搜索：只有源码依据
        return 2
    if name == "store_products" and (a.keyword or a.label):     # 店内搜索、店铺分类页签：只有源码依据
        return 2
    if name == "follow_list" and a.keyword:
        return 2
    if name == "system_notices" and (a.page, a.size) != (0, 1):
        return 2
    if not (WEB_API[name].get("verified") or WEB_API[name].get("captured")):
        return 2
    if name in TYPE_ID_VERIFIED:                          # 商户页带分类：只有 typeId 和电脑发过的那次不同，见 TYPE_ID_VERIFIED
        return 1
    return 2 if any(k in extra and getattr(a, EXTRA_ATTR[k]) != v for k, v in VERIFIED_EXTRA.items()) else 1


def _int(params, key, lo, hi, default):
    v = params.get(key, default)
    if isinstance(v, bool) or not re.fullmatch(r"-?\d{1,6}", str(v)):
        raise ValueError("%s 要是 %d 到 %d 之间的整数" % (key, lo, hi))
    v = int(v)
    if not lo <= v <= hi:
        raise ValueError("%s 要在 %d 到 %d 之间" % (key, lo, hi))
    return v


def _str(params, key, pattern, why):
    v = params.get(key, "")
    if not isinstance(v, str) or not re.fullmatch(pattern, v):
        raise ValueError(why)
    return v


def validate(name, params=None):
    """把页面传来的参数校验成 Namespace；不合法就抛 ValueError（页面收到 400）。"""
    params = {} if params is None else params
    if not isinstance(params, dict):
        raise ValueError("请求体要是一个 JSON 对象")
    spec = WEB_API[name]
    known = ("page", "size", "pid", "keyword", "uid", "goods", "type", "source", "normal", "typeId", "crow", "ktype") + (FILTER_KEYS if spec.get("filters") else ()) + (("label",) if spec.get("label") else ())
    for k in params:                                    # 不认识的参数不悄悄忽略
        if k != "endpoint" and k not in known:
            raise ValueError("不认识的参数：%s" % k)
    if "page" in params and name not in PAGED:
        raise ValueError("%s 没有分页，不接受 page" % name)
    if "size" in params and name not in SIZEABLE:
        raise ValueError("%s 不接受 size" % name)
    kw = {"page": _int(params, "page", 0, 1000, 0), "size": _int(params, "size", 1, 80, 30)}
    if spec.get("pid"):
        kw["pid"] = _str(params, "pid", r"[0-9A-Za-z]{1,32}", "%s 要给 pid（%s）" % (
            name, "货源的 32 位 id，货源条目的 id 字段" if name == "product_recommend" else "货号，货源条目的 code 字段"))
    if spec.get("goods"):
        kw["goods"] = _str(params, "goods", r"[0-9A-Za-z]{1,32}", "%s 要给 goods（货号，货源条目的 code 字段）" % name)
    if spec.get("uid"):
        kw["uid"] = _str(params, "uid", r"[0-9A-Za-z]{1,32}", "%s 要给 uid（商家的 uid）" % name)
    if spec.get("keyword"):
        v = params.get("keyword", "")
        if not isinstance(v, str):
            raise ValueError("keyword 要是字符串")
        if v:
            if not re.fullmatch(r"[^\x00-\x1f\x7f]{1,40}", v):
                raise ValueError("keyword 要 1 到 40 个字，不含控制字符")
        elif spec["keyword"] is True and not (spec.get("filters") and any(k in params for k in FILTER_KEYS)):     # 带筛选条件时 App 也发空关键词
            raise ValueError("%s 要给 keyword（关键词）" % name)
        kw["keyword"] = v
    elif "keyword" in params:
        raise ValueError("%s 不接受 keyword" % name)
    if "label" in params:
        kw["label"] = _str(params, "label", r"[0-9A-Za-z]{1,40}", "label 要给店铺分类的 id（store_info 里 userLabel 的 label_id）")
    for k, allowed in (spec.get("extra") or {}).items():
        if k in ("typeId", "crow"):
            kw["type_id" if k == "typeId" else k] = _str(params, k, r"[0-9A-Za-z_,-]{0,40}", "%s 只能是字母、数字、下划线、逗号、横线" % k)
        else:
            v = _int(params, k, -1, 99, DEFAULT_EXTRA.get(k, 0))
            if v not in allowed:
                raise ValueError("%s 只能是 %s 之一" % (k, "、".join(str(x) for x in allowed)))
            kw[k] = v
    if spec.get("filters"):
        kw["crowd_ids"], kw["service_ids"], kw["stype"], kw["brands"], kw["attrs"] = (_ints(params, "crowdId"), _ints(params, "serviceId"), _ints(params, "sTypeId"),
                                                                                     _ids(params, "brand"), _attrs(params))
        if "bTypeId" in params:
            kw["btype"] = _int(params, "bTypeId", 0, 999999, 0)
    return ns(**kw)


def approval_problem(text):
    """真发送的批准说明要写得出「谁、什么时候批准的」，且不能是测闸门用的字样。规则和 app_client.gate 相同（selftest 对拍）。"""
    text = (text or "").strip()
    if len(text) < 6:
        return "--approval 要写清是谁、什么时候批准的（至少 6 个字）"
    if not re.search(r"(?<!\d)\d{1,2}:\d{2}(?!\d)", text):
        return "--approval 要写上批准的时间（例如「用户 16:30 说：可以联调」）"
    if re.search(r"测试|自测|假传输|模拟|离线|test", text, re.I):
        return "--approval 里有「测试」字样：测闸门只用 selftest，不要用真发送"
    return None


def parse_allow_host(text):
    """--allow-host 的值：逗号分隔的「主机名:端口」，去空白、转小写、去重。只认浏览器地址栏里会出现的写法（字母、数字、点、连字符加端口），别的抛 ValueError。"""
    out = []
    for item in (text or "").split(","):
        h = item.strip().lower()
        if not h:
            continue
        if not re.fullmatch(r"[a-z0-9.\-]+:\d{1,5}", h) or not 1 <= int(h.rsplit(":", 1)[1]) <= 65535:
            raise ValueError("--allow-host 要写成「主机名:端口」，例如 192.0.2.1:9002；不认识的是：%s" % item.strip())
        if h not in out:
            out.append(h)
    return tuple(out)


def resolve_mode(send, approval, budget):
    """要不要真发。返回 (真发吗, 不真发的原因)。三个条件缺一个都不真发。"""
    if not send:
        return False, None
    why = approval_problem(approval)
    if why:
        return False, why
    if not 1 <= budget <= HARD_BUDGET:
        return False, "--budget 要在 1 到 %d 之间（本次最多发几条，含登录）" % HARD_BUDGET
    return True, None


def parse_block(text):
    """--block-unverified 的值：逗号分隔的接口名，去空去重。有不认识的接口名就抛 ValueError。"""
    names = [x.strip() for x in (text or "").split(",") if x.strip()]
    bad = [n for n in names if n not in WEB_API]
    if bad:
        raise ValueError("--block-unverified 里有不认识的接口：%s（能拦的看 /api/catalog）" % ", ".join(bad))
    return tuple(dict.fromkeys(names))


def mask_value(v):
    """一个联系方式值：手机号留前 3 后 4，其它留首尾各 2 位。"""
    if isinstance(v, list):
        return [mask_value(x) for x in v]
    if not isinstance(v, str) or not v:
        return v
    if re.fullmatch(r"1[3-9]\d{9}", v):
        return v[:3] + "****" + v[-4:]
    return v[:2] + "****" + v[-2:] if len(v) > 4 else "****"


def mask_contact(obj):
    """发往页面之前给联系方式打码：联系方式类的键（微信号、手机号、QQ）里的值留首尾；任何字符串里独立出现的手机号留前 3 后 4。
    启动时加了 --show-contact（用户要求联系方式不打码、有什么显示什么）就不走这一步，原样给页面。"""
    if isinstance(obj, dict):
        return {k: (mask_value(v) if CONTACT_KEY.match(k) else mask_contact(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [mask_contact(v) for v in obj]
    if isinstance(obj, str):
        return c.PHONE.sub(r"\1****\3", obj)
    return obj


class Refused(Exception):
    """这次调用没有发出去，或者发了但按停止条件停了。HTTP 一律回 409。"""


def voice_unrecognized(name, req, status, hl, data):
    """voice_timeline 的「没有识别」回包：返回给页面的 data（一份空的语音搜索结果，另带 recognized=false 和那句提示）；不是这种回包返回 None。
    只认三个条件同时成立：HTTP 200、success 是 false、code 是 -1、msg 以 VOICE_UNRECOGNIZED 开头。"""
    if name != "voice_timeline" or status != 200:
        return None
    try:
        if "wxt" in next((v for k, v in hl if k.lower() == "content-type"), "").lower():
            pt = c.w.decrypt_body(req["url"], data)
        else:
            pt = data
        j = json.loads(pt.decode("utf-8") if isinstance(pt, bytes) else pt)
    except Exception:
        return None
    if not isinstance(j, dict) or j.get("success") is not False or str(j.get("code")) != "-1" or not str(j.get("msg") or "").startswith(VOICE_UNRECOGNIZED):
        return None
    return {"result": {"searchKey": [], "tokenizer": None, "goodsDOS": []}, "superShow": [], "attr": [], "recognized": False, "message": str(j.get("msg"))}


# ---------------------------------------------------------------- 离线：假数据怎么答
def rotate(items, page, size, shift=7):
    """翻页的假象：每一页往后错开 shift 条再取 size 条。"""
    if not items:
        return []
    s = (page * shift) % len(items)
    return (items[s:] + items[:s])[:size]


RANK_KEY = {5: ("mouthSale", False), 7: ("durationNum", False), 8: ("guarantee", False), 9: ("shipValue", False), 10: ("shipValue", False), 11: ("returnRate", True)}


class Offline:
    """离线模式的假传输。输入是和真发送一模一样的请求（build_request 构造），输出是按接口挑好的假数据。
    回包是明文 JSON（真的 gz.aliyizhan.com 回包是加密的；离线模式没有必要加解密——2026-12-16 前还因为纯 Python 的 AES 解 100 KB 要 3 秒多，现在解密已走系统加密库，见 wxt_codec._native）。"""

    def __init__(self, data):
        self.d = data
        fx_, prods = data["fixed"], list(data["products"].values())
        self.feed = [p["feed"] for p in prods]
        self.morder = [data["merchants"][u] for u in data["merchant_order"]]
        self.reviews, self.specs = data["reviews"], data["specs"]
        self.login_text = json.dumps(data["login"], ensure_ascii=False)
        has = lambda kw, *texts: any(kw in (t or "") for t in texts)
        pick_m = lambda m, ktype, kw: has(kw, m["wxNumber"]) if ktype == 2 else has(kw, m["nickName"], m["remark"], m["describeInfo"], m["marketName"])
        of = lambda uid: [p["list"] for p in prods if p["holder"] == uid]

        def label_pick(items, label_id):                 # 假数据里货源和分类没有归属关系：按分类 id 把货源分开，不同页签内容不同、同一个页签稳定
            return [x for i, x in enumerate(items) if i % 5 == int(hashlib.md5(str(label_id).encode("utf-8")).hexdigest(), 16) % 5]
        self.handlers = {
            "now_city": lambda q, b: fx_["now_city"], "hot_keywords": lambda q, b: fx_["hot_keywords"], "all_types": lambda q, b: fx_["all_types"],
            "sticky": lambda q, b: fx_["sticky"], "carousel": lambda q, b: fx_["carousel"], "unread_count": lambda q, b: fx_["unread_count"],
            "merchants_by_type": lambda q, b: fx_["merchants_by_type"], "hot_brands": lambda q, b: data["hot_brands"],
            "category_search": lambda q, b: fx_["category"], "ads_keyword": lambda q, b: fx_["ads_keyword"],
            "timeline": lambda q, b: {"result": rotate(self.feed, int(b["pageIndex"]), int(b["pageSize"])), "superShow": [], "attr": []},
            "timeline_search": lambda q, b: {"result": [p for p in self.feed if has(b["keyWord"], p["title"], p["description"])][:int(b["pageSize"])], "superShow": [], "attr": []},
            "voice_timeline": lambda q, b: {"result": {"searchKey": [b["voice"]], "tokenizer": None, "goodsDOS": [p for p in self.feed if has(b["voice"], p["title"], p["description"])][:30]},
                                            "superShow": self.feed[:5],
                                            "attr": [{"id": "attr%d" % i, "name": n, "options": "", "enName": None, "marketCrowdDOList": None} for i, n in enumerate(("服务", "人群"))]},
            "keyword_suggest": lambda q, b: [w for w in data["keywords"]["vocab"] if b["keyWord"] and b["keyWord"] in w][:20],
            "merchants": lambda q, b: self.morder[:80],
            "merchant_search": lambda q, b: [m for m in self.morder if not b["keyword"] or pick_m(m, b["ktype"], b["keyword"])][:30],
            "rank_merchants": lambda q, b: self.ranked(b["source"])[:30],
            "followed_merchants": lambda q, b: [],
            "follow_list": lambda q, b: [m for m in self.morder if b["keyword"] and has(b["keyword"], m["nickName"], m["remark"])][:30],
            "product_detail": lambda q, b: self.detail(q["pid"][0]),
            "store_info": lambda q, b: data["stores"][b["userName"]],
            "store_products": lambda q, b: rotate([p for p in (label_pick(of(b["uid"]), b["labels"][0]) if "labels" in b else of(b["uid"]))
                                                     if not b.get("keyWord") or has(b["keyWord"], p["title"], p["description"])], int(b["pageIndex"]), int(b["pageSize"])),
            "viewed_products": lambda q, b: ([] if int(b["uid"][:2], 16) % 2 else of(b["uid"])),
            "base_user_info": lambda q, b: self.card(q["uid"][0]),
            "store_reviews": lambda q, b: rotate([r for r in self.reviews if r["sellerUid"] == q["sellerUid"][0] and self.review_type(r, int(q["type"][0]))], int(q["pageIndex"][0]), 30),
            "appraise_list": lambda q, b: rotate(self.ranked_reviews(int(q["type"][0])), int(q["pageIndex"][0]), 30),
            "appraise_preview": lambda q, b: self.preview(q["sellerUid"][0]),
            "product_recommend": lambda q, b: [dict(p["list"], pvo=None) for p in prods if p["id"] != q["pid"][0]][:25],
            "goods_spec": lambda q, b: self.specs[b["goodsCode"]],
            "recent_sales": lambda q, b: self.sales(q["goodsCode"][0]),
            "complaints": lambda q, b: [],
            "system_notices": lambda q, b: fx_["system_notices"][int(b["pageIndex"]) * int(b["pageSize"]):(int(b["pageIndex"]) + 1) * int(b["pageSize"])],
            "order_notices": lambda q, b: [],
        }

    @staticmethod
    def review_type(r, t):
        return t == 0 or (t == 1 and bool(r["pictureUrlList"])) or (t == 2 and (r.get("overallScore") or 0) >= 4)

    def ranked(self, source):
        key, asc = RANK_KEY.get(source, ("attention", False))
        return sorted(self.morder, key=lambda m: (m.get(key) is None, (m.get(key) or 0) * (1 if asc else -1)))

    def ranked_reviews(self, t):
        return sorted(self.reviews, key=(lambda r: (-(r.get("createdTime") or 0), r["sellerUid"])) if t == 0 else (lambda r: (-(r.get("overallScore") or 0), r["sellerUid"])))

    def detail(self, code):
        p = next((x for x in self.d["products"].values() if x["code"] == code), None)
        if p is None:
            raise c.Stop("货号不存在（离线假数据里没有这个货号）")
        return {"product": p["detail"], "punishCloseConcat": 0, "storeAppraiseStatistics": self.preview(p["holder"]), "closeConcat": 0,
                "archies": self.d["merchants"][p["holder"]], "hasCollect": 0, "storeAppraise": [r for r in self.reviews if r["sellerUid"] == p["holder"]][:1],
                "views": p["views"]}

    def preview(self, uid):
        rs = [r for r in self.reviews if r["sellerUid"] == uid] or self.reviews[:1]
        avg = lambda k: round(sum(r.get(k) or 0 for r in rs) / len(rs), 1)
        return {"shipScoreAvg": avg("shipScore"), "overallScoreNum": float(len(rs)), "qualityScoreAvg": avg("qualityScore"),
                "overallScoreRate": round(sum(1 for r in rs if (r.get("overallScore") or 0) >= 4) / len(rs), 2),
                "pictureNum": sum(len(r.get("pictureUrlList") or []) for r in rs), "serviceScoreAvg": avg("serviceScore"), "allNum": len(rs), "isHidden": 0}

    def card(self, uid):
        u = self.d["users"].get(uid)
        if u is None:
            raise c.Stop("用户不存在（离线假数据里没有这个 uid）")
        return {"nickName": u["nickName"], "createMessage": "%d天前注册" % (1 + int(uid[:2], 16) % 900), "iconUrl": u["iconUrl"], "id": uid}

    def sales(self, code):
        # 最近购买：留档的真实样本都是空列表（total 0）。有记录时的字段照 App 的 BuyListEntity，createTime 是 long（毫秒），
        # 这里给 2026-12-11 起的毫秒时间戳，页面按 App 的 getFormatTime 显示成「N天前」
        n = int(hashlib.blake2b(code.encode(), digest_size=2).hexdigest(), 16) % 30
        base = 1796947200000            # 2026-12-11 08:00（UTC+8）
        return {"total": n, "monthSaleCount": n // 3,
                "list": [{"icon": "/img/ph/avatar/b%d.svg" % i, "nick_name": "买家示例%02d" % i, "specInfo": "白色 / L",
                          "createTime": base + i * 86400000} for i in range(min(4, n))]}

    def __call__(self, req):
        u = urlsplit(req["url"])
        if req["_name"] is None:                        # 登录
            assert u.path == "/market/appInfo.action", u.path
            hl = [("Content-Type", c.w.WXT), ("Set-Cookie", "JSESSIONID=%s;domain=aliyizhan.com;path=/;Secure;HttpOnly" % ("0" * 32))]
            return 200, hl, c.w.encrypt_body(req["url"], self.login_text)[0], 1
        name, spec = req["_name"], WEB_API[req["_name"]]
        assert u.path == urlsplit(spec["url"]).path and req["method"] == spec["method"], "请求和目录对不上：%s %s" % (req["method"], u.path)
        assert ("Cookie" in req["headers"]) == spec["need"], "会话头的有无不对：%s" % name
        body = {}
        if req["body"]:
            wxt = "wxt" in req["headers"].get("Content-Type", "").lower()
            raw = req["body"]
            body = json.loads(c.w.decrypt_body(req["url"], raw) if wxt else (raw.decode("utf-8") if isinstance(raw, bytes) else raw))
        try:
            data = self.handlers[name](dict(parse_qs(u.query)), body)
        except c.Stop:
            raise
        except Exception as e:                          # 假数据答不上来 = 这条请求的形态和预期不符（参数名变了之类），按停止条件报，不静默给空
            raise c.Stop("离线假数据答不上来（%s: %s）" % (type(e).__name__, c.mask(e)))
        text = json.dumps({"encrypt": False, "code": None, "msg": None, "data": data, "success": True}, ensure_ascii=False)
        return 200, [("Content-Type", "application/json;charset=UTF-8")], text.encode("utf-8"), 1


# ---------------------------------------------------------------- 服务核心
# 详情页按访问刷新；仅这四项不读写跨访问的服务端缓存，仍走原有预算、限速和停止检查。
DETAIL_NO_CACHE = frozenset({'product_detail', 'recent_sales', 'product_recommend', 'goods_spec'})


class Service:
    """transport 必须显式传进来（离线：Offline；真发：app_client.send；自测：假的）。没有默认值，免得哪条路径悄悄走真发送。"""

    def __init__(self, transport, live, budget=0, approval="", allow_unverified=False, show_contact=False, cache_ttl=0, ledger=None, meta_path=None,
                 log=print, gap=c.GAP, day_used=None, day_cap=None, idn=None, block_unverified=()):
        if transport is None:
            raise TypeError("transport 必须显式给：离线传 Offline(...)，真发传 app_client.send，自测传假的")
        if live and not ledger:
            raise ValueError("真发模式必须给台账路径")
        self.transport, self.live, self.budget, self.approval = transport, live, budget, approval
        self.allow_unverified, self.show_contact, self.cache_ttl = allow_unverified, show_contact, cache_ttl
        self.block_unverified = frozenset(block_unverified)   # 点名拦住的 tier 2 接口（在服务端已经失效的那种）：allow_unverified 也不放
        self.ledger, self.meta_path, self.log, self.gap = ledger, meta_path, log, gap
        self._day_used, self._day_cap = day_used, day_cap
        self.lock = threading.RLock()
        self.idn = idn or c.Identity()                  # 设备身份：构造请求要用。离线模式也用真的构造，保证走的是同一条路
        self.session, self.me, self.profile, self.secrets = None, "", None, list(self.idn.secrets)
        self.used, self.stopped, self.last_sent, self.cache = 0, None, 0.0, {}

    # ---- 状态
    def day_used(self):
        return self._day_used if self._day_used is not None else c.ledger_sent_today(c.LEDGER)

    def day_cap(self):
        return c.DAY_CAP if self._day_cap is None else self._day_cap

    def quota(self):
        day = self.day_used() if self.live else None
        cap = self.day_cap()
        remaining = max(0, min(self.budget - self.used, cap - day)) if self.live else None
        return {"used": self.used, "budget": self.budget if self.live else None, "remaining": remaining,
                "day_used": day, "day_cap": cap}

    def status(self):
        return {"api_version": "v1", "mode": "live" if self.live else "offline", "live": self.live, **self.quota(),
                "stopped": self.stopped, "logged_in": bool(self.session), "profile": self.profile, "cache_ttl": self.cache_ttl,
                "approval": self.approval if self.live else None, "allow_unverified": self.allow_unverified, "show_contact": self.show_contact,
                "block_unverified": sorted(self.block_unverified),
                "note": "实时数据：每条请求都会计入使用额度。" if self.live else "离线数据：仅使用本地示例，不会发送请求。"}

    def catalog(self):
        out = []
        for name, s in WEB_API.items():
            extra = s.get("extra") or {}
            out.append({"name": name, "title": s["title"], "method": s["method"], "host": urlsplit(s["url"]).hostname, "path": urlsplit(s["url"]).path,
                        "query": re.sub(r"\{(\w+)\}", r"<\1>", urlsplit(s["url"]).query), "need_session": s["need"], "tier": s.get("tier", 1),
                        "pc_verified": s.get("verified"), "capture_verified": s.get("captured"), "about": s.get("about", ""),
                        "args": {"page": name in PAGED, "size": name in SIZEABLE,
                                 "keyword": "必填" if s.get("keyword") is True else "可选" if s.get("keyword") else None,
                                 "uid": bool(s.get("uid")), "pid": ("货源的 32 位 id（货源条目的 id）" if name == "product_recommend" else "货号（货源条目的 code）") if s.get("pid") else None,
                                 "goods": bool(s.get("goods")),
                                 "label": bool(s.get("label")),
                                 "filters": list(FILTER_KEYS) if s.get("filters") else None,
                                 "extra": {k: (list(v) if isinstance(v, tuple) else v) for k, v in extra.items()}, "extra_names": s.get("type_names") or {}}})
        return {"endpoints": out, "tiers": {"1": "这种形态电脑发过并读通（时间见 pc_verified），或者和真机抓包里 App 发出的一条逐项相同（时间见 capture_verified）", "2": "App 首启见过或源码里有调用点，但电脑没发过这种形态；真发要 --allow-unverified"},
                "failed": c.FAILED,
                "image": {"placeholder": "/img/ph/<类别>/<名字>.svg（离线模式的占位图）",
                          "category_icon_url": "https://vxt-product-picture-test.oss-cn-qingdao.aliyuncs.com/icon/market/category/{categoryId}.png（首页分类图标：地址是 App 自己按 categoryId 拼的，不在接口返回里）"}}

    def _err(self, msg, stopped=False):
        return {"ok": False, "error": msg, "stopped": stopped, "quota": self.quota()}

    # ---- 调用
    def call(self, params):
        """页面的一次调用。返回 (HTTP 状态码, 给页面的 JSON 对象)。"""
        name = params.get("endpoint") if isinstance(params, dict) else None
        if name in c.FAILED:
            return 404, self._err("这个接口试过、在服务端已经不通，不再发：%s" % c.FAILED[name])
        if not isinstance(name, str) or name not in WEB_API:
            return 404, self._err("不认识的接口：%r（能调的看 /api/catalog）" % (name,))
        try:
            a = validate(name, params)
        except ValueError as e:
            return 400, self._err(str(e))
        tier = tier_of(name, a)
        if self.live and tier > 1 and (not self.allow_unverified or name in self.block_unverified):
            why = ("，并且启动时用 --block-unverified 点名拦住了，不发" if self.allow_unverified else "。要发的话，重启服务时加 --allow-unverified")
            return 403, dict(self._err("%s 这种形态电脑没发过（tier 2）%s。" % (name, why)), tier=tier)
        if self.stopped:
            return 409, self._err("已经停了：%s 重启服务之前不会再发任何请求。" % self.stopped, stopped=True)
        cacheable = self.live and self.cache_ttl and name not in DETAIL_NO_CACHE
        key = cache_key(name, a) if cacheable else None
        with self.lock:
            hit = self._cache_get(key) if cacheable else None
            if hit:
                return hit
            if self.live:
                need = 1 + (1 if WEB_API[name]["need"] and not self.session else 0)
                why = self._budget_problem(need)
                if why:
                    return 409, self._err(why)
            try:
                text, how, ms = self._fetch(name, a)
            except Refused as e:
                return 409, self._err(str(e), stopped=True)
            obj = json.loads(text)
            if self.live and not self.show_contact:
                obj = mask_contact(obj)
                out_text = json.dumps(obj, ensure_ascii=False)
                for s in self.secrets:                  # 设备标识、会话号、登录账号自己的凭据：不给页面
                    if s and len(s) >= 8:
                        out_text = out_text.replace(s, s[:4] + "…" + s[-4:])
                obj = json.loads(out_text)
            res = {"ok": True, "endpoint": name, "tier": tier, "cached": False, "ms": ms, "decrypt": how, "response": obj,
                   "data": obj.get("data") if isinstance(obj, dict) else None, "quota": self.quota(),
                   "masked_contact": bool(self.live and not self.show_contact), "contact_mode": ("raw" if self.show_contact else "masked") if self.live else None}
            if cacheable:
                self.cache[key] = (time.time() + self.cache_ttl, res)
            return 200, res

    def _cache_get(self, key):
        hit = self.cache.get(key)
        if not hit:
            return None
        if hit[0] < time.time():
            del self.cache[key]
            return None
        return 200, dict(hit[1], cached=True, quota=self.quota())

    def _budget_problem(self, need):
        if self.used + need > self.budget:
            return "本次预算不够：已发 %d 条，上限 %d 条，这次要发 %d 条（含登录）。重启服务并给新的 --budget 之前不会再发。" % (self.used, self.budget, need)
        day = self.day_used()
        if day + need > self.day_cap():
            return "今天的额度不够：台账里今天已发 %d 条，日上限 %d（app_client.DAY_CAP），这次要发 %d 条。" % (day, self.day_cap(), need)
        return None

    def _fetch(self, name, a):
        spec = WEB_API[name]
        if spec["need"] and not self.session:
            self._login()
        if spec.get("me"):
            a = argparse.Namespace(**{**vars(a), "me": self.me})
        if self.live and self.gap:                       # 和 app_client 一样：两条之间隔 2 秒
            time.sleep(max(0.0, self.gap - (time.perf_counter() - self.last_sent)))
        req = build_request(self.idn, spec, a, self.session if spec["need"] else None)
        req["_name"] = name
        text, how, ms = self._one(req, spec["title"], name)
        return text, how, ms

    def _login(self):
        req = self.idn.login_request()
        req["_name"] = None
        text, _, _ = self._one(req, "登录", None)
        hl = self._last_headers
        session = next((m.group(1) for k, v in hl if k.lower() == "set-cookie" for m in [re.search(r"JSESSIONID=([^;,\s]+)", v)] if m), None)
        data = json.loads(text).get("data")
        user = data.get("user") if isinstance(data, dict) else None
        if not session or not isinstance(user, dict):
            self.stopped = "登录响应的结构不对（没有会话号或没有 user 对象）"
            raise Refused(self.stopped)
        self.session, self.secrets = session, self.secrets + [session] + [str(user[k]) for k in c.SECRET_KEYS if user.get(k)]
        self.me = str(user["id"]) if user.get("id") else ""
        self.profile = {k: data.get(k) for k in ("binding", "isProxy", "hasBuySupply", "marketSource", "wsSource", "isAddFriend", "firstLogin")}

    def _one(self, req, title, name):
        """发一条、判断、记账。返回 (明文, 解密方式, 毫秒)；按停止条件停下时抛 Refused。"""
        short = c.mask(req["url"]).split("?")[0].rsplit("/", 1)[-1]
        if self.live:
            self._ledger({"t": c.now(), "ev": "sent", "mode": "real", "via": "web", "step": title, "endpoint": name, "url": c.mask(req["url"]), "approval": self.approval})
        self.used += 1
        self.last_sent = time.perf_counter()
        error = stopped = None
        rec = c.request_out(req) | {"step": title, "endpoint": name}
        try:
            status, hl, data, ms = self.transport(req)
        except c.Stop as e:                              # 离线假数据答不上来
            error = stopped = str(e)
        except Exception as e:                           # 网络层出错：记录后停，不重试
            error = stopped = "%s 网络层出错，没有重试：%s" % (title, c.mask(e))
        if error is None:
            self._last_headers = hl
            rec.update(status=status, ms=ms, raw_len=len(data), content_type=next((v for k, v in hl if k.lower() == "content-type"), "") or None,
                       raw_sha256=hashlib.sha256(data).hexdigest(), response_headers=c.headers_out(hl))
            try:
                text, how = c.judge(req, status, hl, data)
            except c.Stop as e:
                benign = voice_unrecognized(name, req, status, hl, data)   # 语音搜索「没有识别」：按正常回包处理，不停
                if benign is None:
                    text = how = None
                    stopped = str(e)
                else:
                    text = json.dumps({"encrypt": False, "code": None, "msg": None, "data": benign, "success": True}, ensure_ascii=False)
                    how = "ECB+base64" if c.w.is_gz(req["url"]) else "明文"
                    rec.update(decrypt=how, plaintext_len=len(text.encode("utf-8")), note="语音搜索没有识别，按正常回包处理")
            else:
                rec.update(decrypt=how, plaintext_len=len(text.encode("utf-8")))
        if stopped:
            rec["stop_reason"] = stopped
        if self.live:
            self._ledger({"t": c.now(), "ev": "result", "mode": "real", "via": "web", "step": title, "endpoint": name, "status": rec.get("status"),
                          "ok": stopped is None, "stop_reason": stopped})
            self._meta(rec)
            self.log("%s %s → %s" % (title, short, ("HTTP %s，%d 毫秒，%s；已发 %d/%d" % (rec["status"], rec["ms"], rec.get("decrypt", ""), self.used, self.budget))
                                     if stopped is None else "停：" + stopped))
        else:
            self.log("离线 %s %s → 假数据" % (title, short))
        if stopped:
            self.stopped = stopped
            raise Refused(stopped)
        return text, how, ms

    def _ledger(self, row):
        c.ledger_add(row, self.ledger)

    def _meta(self, rec):
        if self.meta_path:
            self.meta_path.parent.mkdir(parents=True, exist_ok=True)
            with self.meta_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def load_offline():
    """离线模式启动前：夹具要在、自检要过（免得有人把真实数据塞进夹具）。"""
    if not FIXTURES.is_file():
        raise SystemExit("夹具不存在：%s。先跑：python -I -X utf8 scripts/web_fixtures.py" % FIXTURES)
    data = json.loads(FIXTURES.read_text(encoding="utf-8"))
    smp, first, _ = fx.sources()
    problems = fx.check(data, smp, first)
    if problems:
        raise SystemExit("夹具自检没过，不启动：\n  " + "\n  ".join(problems))
    return Offline(data)


# ---------------------------------------------------------------- HTTP
def placeholder_svg(kind, name):
    h = int(hashlib.blake2b((kind + "/" + name).encode("utf-8"), digest_size=4).hexdigest(), 16)
    bg, fg = PALETTE[h % len(PALETTE)], "#8A8A99"
    w, hh = (400, 200) if kind == "banner" else (200, 200)
    if kind == "avatar":
        body = '<circle cx="100" cy="78" r="34" fill="%s"/><path d="M40 176c6-40 30-58 60-58s54 18 60 58z" fill="%s"/>' % (fg, fg)
    elif kind == "qr":
        # 假二维码：三个定位角 + 由名字决定的黑白格（外圈留 1 格白边），扫不出东西
        M = 0xFFFFFFFFFFFFFFFF
        state = int(hashlib.blake2b(("qr/" + name).encode("utf-8"), digest_size=8).hexdigest(), 16) | 1
        cells = []
        for y in range(21):
            for x in range(21):
                if x < 7 and y < 7:
                    fx, fy = x, y
                elif x > 13 and y < 7:
                    fx, fy = x - 14, y
                elif x < 7 and y > 13:
                    fx, fy = x, y - 14
                else:
                    fx = fy = None
                    state ^= (state << 13) & M
                    state ^= state >> 7
                    state ^= (state << 17) & M
                on = (fx in (0, 6) or fy in (0, 6) or (2 <= fx <= 4 and 2 <= fy <= 4)) if fx is not None else state & 1
                if on:
                    cells.append('<rect x="%d" y="%d" width="1" height="1"/>' % (x + 1, y + 1))
        w, hh, bg = 23, 23, "#ffffff"
        body = '<g fill="#1d1d1d">%s</g>' % "".join(cells)
    else:
        body = ('<text x="%d" y="%d" text-anchor="middle" dominant-baseline="central" font-family="sans-serif" font-size="22" fill="%s">%s</text>'
                % (w // 2, hh // 2, fg, KIND_LABEL.get(kind, KIND_LABEL["misc"])))
    ow, oh = (200, 200) if kind == "qr" else (w, hh)          # 二维码的坐标格是 23，显示尺寸仍是 200
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" width="%d" height="%d"><rect width="%d" height="%d" fill="%s"/>%s</svg>'
            % (w, hh, ow, oh, w, hh, bg, body)).encode("utf-8")


HINT = ("前端还没有放进来。\n\n把静态文件放到 %s 目录里（入口 index.html），刷新页面即可。\n"
        "本地接口：GET /api/status、GET /api/catalog、POST /api/call；离线占位图 /img/ph/<类别>/<名字>.svg。\n说明见 docs/web_frontend.md。\n")


def make_handler(service, web_dir, allowed_hosts=()):
    allowed = {n: api_v1.query_keys(n, spec, PAGED, SIZEABLE, FILTER_KEYS) |
               {k for k in ('uid', 'pid', 'goods') if spec.get(k)} for n, spec in WEB_API.items()}

    class Handler(BaseHTTPRequestHandler):
        server_version = "gxhy-web/1.0"
        extra_hosts = frozenset(h.strip().lower() for h in allowed_hosts if h and h.strip())   # --allow-host：对外监听时，浏览器地址栏里的「主机名:端口」

        def log_message(self, fmt, *args):
            pass

        def _host_ok(self):
            host = (self.headers.get("Host") or "").lower()
            port = self.server.server_address[1]
            return host in ("127.0.0.1:%d" % port, "localhost:%d" % port) or host in self.extra_hosts

        def _send(self, code, body, ctype="application/json; charset=utf-8", cache="no-store"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, code, obj):
            self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

        def _static(self, rel):
            rel = unquote(rel).split("?")[0].split("#")[0]
            if rel.startswith("/img/ph/"):             # 占位图：名字里只认字母数字，内容不反映名字
                parts = [p for p in rel[len("/img/ph/"):].split("/") if p]
                if len(parts) == 2 and re.fullmatch(r"[0-9A-Za-z_-]{1,40}", parts[0]) and re.fullmatch(r"[0-9A-Za-z_-]{1,60}\.svg", parts[1]):
                    self._send(200, placeholder_svg(parts[0], parts[1]), "image/svg+xml", cache="public, max-age=86400")
                else:
                    self._send(404, b"not found", "text/plain")
                return
            if any(seg.startswith(".") for seg in rel.split("/") if seg) or "\\" in rel or "\x00" in rel:
                self._send(404, b"not found", "text/plain")
                return
            target = web_dir if rel in ("/", "") else web_dir / rel.lstrip("/")
            if target.is_dir():
                target = target / "index.html"
            try:
                ok = target.resolve().is_relative_to(web_dir.resolve()) and target.is_file()
            except OSError:
                ok = False
            if not ok:
                if rel in ("/", ""):
                    self._send(200, (HINT % web_dir).encode("utf-8"), "text/plain; charset=utf-8")
                else:
                    self._send(404, b"not found", "text/plain")
                return
            self._send(200, target.read_bytes(), MIME.get(target.suffix.lower(), "application/octet-stream"), cache="no-cache")

        def do_GET(self):
            if not self._host_ok():
                self._json(403, {"ok": False, "error": "只接受 127.0.0.1 / localhost 的请求"})
            elif self.path.startswith(api_v1.PREFIX):
                if self.command != 'GET':
                    self._json(405, {'ok': False, 'error': 'v1 只接受 GET'})
                    return
                start = time.perf_counter()
                try:
                    code, result = api_v1.dispatch(self.path, service, allowed, self.headers.get('X-GXHY-Mode', ''))
                except Exception:
                    code, result = api_v1.error(500, '服务内部错误')
                self._json(code, dict(result, http_ms=int((time.perf_counter()-start)*1000)))
            elif self.path == "/api/status":
                self._json(200, service.status())
            elif self.path == "/api/catalog":
                self._json(200, service.catalog())
            elif self.path.startswith("/api/"):
                self._json(404, {"ok": False, "error": "没有这个接口"})
            else:
                self._static(self.path)

        def do_HEAD(self):
            self.do_GET()

        def do_POST(self):
            if not self._host_ok():
                self._json(403, {"ok": False, "error": "只接受 127.0.0.1 / localhost 的请求"})
                return
            if self.path.split("?")[0] != "/api/call":
                self._json(404, {"ok": False, "error": "没有这个接口"})
                return
            if "application/json" not in (self.headers.get("Content-Type") or ""):
                self._json(415, {"ok": False, "error": "请求体要标 Content-Type: application/json"})
                return
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if not 0 < n <= 4096:
                self._json(400, {"ok": False, "error": "请求体要在 1 到 4096 字节之间"})
                return
            try:
                params = json.loads(self.rfile.read(n).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                self._json(400, {"ok": False, "error": "请求体不是合法的 JSON"})
                return
            t0 = time.perf_counter()
            try:
                code, obj = service.call(params)
            except Exception as e:                      # 服务自己的错：如实告诉页面，不假装成功
                code, obj = 500, {"ok": False, "error": "服务出错：%s" % c.mask(e), "quota": service.quota()}
            obj["http_ms"] = int((time.perf_counter() - t0) * 1000)
            self._json(code, obj)

        def do_OPTIONS(self):                           # 不开跨域：预检直接拒绝
            self._json(403, {"ok": False, "error": "这个服务不开放跨域；把页面放在 web/ 目录里由它托管，或者用开发服务器的代理"})

    return Handler


def port_busy(port):
    """这个端口上是不是已经有别的服务在听（连得上就是有）。port 为 0（随便挑一个）时不算。"""
    if not port:
        return False
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.5)
    try:
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


def serve(service, port, web_dir=WEB, host="127.0.0.1", allowed_hosts=()):
    # Python 的 HTTP 服务默认允许复用地址，Windows 上这意味着两个进程能绑同一个端口、请求被先绑的那个接走（2026-12-15 在 8765 端口撞过一次）。
    # 所以先探一下：有人在听就不起，宁可报错。
    if port_busy(port):
        raise SystemExit("端口 %d 已经有别的服务在听（可能是你开的静态预览服务）。换一个 --port。" % port)
    httpd = ThreadingHTTPServer((host, port), make_handler(service, web_dir, allowed_hosts))
    httpd.daemon_threads = True
    return httpd


def run(service, port, web_dir=WEB, duration=0, host="127.0.0.1", allowed_hosts=()):
    httpd = serve(service, port, web_dir, host, allowed_hosts)
    if duration > 0:                                   # 自己退出（跑检查用），不用手工杀进程
        timer = threading.Timer(duration, httpd.shutdown)
        timer.daemon = True
        timer.start()
    print("共享货源本地接口服务  http://127.0.0.1:%d/" % httpd.server_address[1])
    if host not in ("127.0.0.1", "localhost"):
        print("  监听地址：%s（--host）%s" % (host, "；Host 是 %s 的请求也接受（--allow-host）" % "、".join(allowed_hosts) if allowed_hosts
                                       else "；没有给 --allow-host，Host 不是本机的请求都会被 403 拒绝"))
    print("  模式：%s" % ("真发（每条请求都记台账）" if service.live else "离线（假数据，不往外发任何请求）"))
    if service.live:
        print("  本次预算 %d 条（含登录）；今天台账已发 %d 条，日上限 %d。" % (service.budget, service.day_used(), service.day_cap()))
        print("  %s" % ("电脑没发过的接口也放行（--allow-unverified）。" if service.allow_unverified else "电脑没发过的接口会被拒绝（要放行加 --allow-unverified）。"))
        print("  %s" % ("联系方式原样给页面（--show-contact）。" if service.show_contact else "联系方式打码后给页面（要原样加 --show-contact）。"))
    if duration > 0:
        print("  %d 秒后自动退出。" % duration)
    print("  前端目录：%s" % web_dir)
    try:
        httpd.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    print("\n已停止。%s" % (("本次共发出 %d 条（含登录）。%s" % (service.used, ("停：%s" % service.stopped) if service.stopped else "")) if service.live
                        else "离线模式没有发出任何请求（处理了 %d 次假数据）。" % service.used))


# ---------------------------------------------------------------- 自测
def dies(fn):
    """跑 fn；它以 ValueError / TypeError / SystemExit 结束就返回退出说明，否则返回 None。"""
    try:
        fn()
        return None
    except (ValueError, TypeError, SystemExit) as e:
        return str(e) if str(e) else "exit"


def selftest():
    """离线自测：不碰网络（只在 127.0.0.1 的临时端口上起一次服务）、不碰真实台账；真发逻辑全用假传输测。返回失败的项数。"""
    ok = [0]

    def check(name, cond):
        ok[0] += not cond
        print("%s %s" % ("对" if cond else "错", name))

    real_before = c.LEDGER.read_bytes() if c.LEDGER.is_file() else b""
    real_runs_before = sorted(p.name for p in WEB_RUNS.glob("*.jsonl")) if WEB_RUNS.is_dir() else []
    # 1) 夹具
    data = json.loads(FIXTURES.read_text(encoding="utf-8"))
    smp, first, every = fx.sources()
    problems = fx.check(data, smp, first)
    check("夹具自检：没有真实值、手机号全是编的号段、各池子不空", not problems)
    login_row = next(x for x in json.loads((c.RUN / "app_api_exchanges.json").read_text(encoding="utf-8")) if "appInfo.action" in x["url"])
    nometa = lambda d: {k: v for k, v in d.items() if k != "meta"}
    check("夹具可复现：重新生成的结果和文件里的一模一样（meta 里记的图片主机名除外）",
          json.dumps(nometa(fx.build(smp, every, login_row["response"])), ensure_ascii=False) == json.dumps(nometa(data), ensure_ascii=False))
    # 2) 目录与构造
    idn = c.Identity()
    a = ns(pid="1117962134", keyword="羽绒服", uid="ab" * 16, goods="2233445566", me="cd" * 16, page=2, size=20)
    base = [n for n in WEB_API if n in E and WEB_API[n].get("tier", 1) == 1]
    plain = lambda n: argparse.Namespace(**{**vars(a), "keyword": ""}) if n == "store_products" else a      # 店铺货源带关键词是另一种形态（店内搜索）
    same = [n for n in base if build_request(idn, WEB_API[n], plain(n), "<会话>") == idn.read_request(n, plain(n), "<会话>")]
    check("构造对拍：%d 个已验证接口，本服务构造的请求和 app_client 构造的逐字节相同" % len(base), len(same) == len(base) == 29)
    check("构造：改了 type 的那两个接口，type=0 时 URL 和电脑发过的一样", all("type=0" in build_request(idn, WEB_API[n], ns(uid="ab" * 16), "<会话>")["url"] for n in ("store_reviews", "appraise_list"))
          and "&type=1" in build_request(idn, WEB_API["store_reviews"], ns(uid="ab" * 16, type=1), "<会话>")["url"])
    r = build_request(idn, WEB_API["rank_merchants"], ns(source=7), "<会话>")
    check("构造：榜单商家的请求体 = RankMerchantFragment 里的 5 个键", json.loads(c.w.decrypt_body(r["url"], r["body"])) == {"pageIndex": 0, "pageSize": 30, "source": 7, "typeId": "", "crow": ""})
    def body(n, **kw):                                # 请求体的明文（加密的解开，明文的直接读）
        raw = build_request(idn, WEB_API[n], ns(**kw), "<会话>")["body"]
        return json.loads(c.w.decrypt_body(WEB_API[n]["url"], raw) if WEB_API[n]["wxt"] else (raw.decode("utf-8") if isinstance(raw, bytes) else raw))
    check("构造：关注页列表 = MineFocusFragment 的键；带关键词时 normal 自动为 0", body("follow_list", normal=3) == {"pageIndex": 0, "pageSize": 30, "keyword": "", "normal": 3}
          and body("follow_list", normal=3, keyword="羽绒") == {"pageIndex": 0, "pageSize": 30, "keyword": "羽绒", "normal": 0})
    check("构造：商家搜索 ktype=1 时和 app_client 构造的相同；ktype=2 只差 ktype 这一个值，且算 tier 2",
          build_request(idn, WEB_API["merchant_search"], ns(keyword="羽绒"), "<会话>") == idn.read_request("merchant_search", ns(keyword="羽绒"), "<会话>")
          and body("merchant_search", keyword="羽绒", ktype=2) == {"pageIndex": 0, "marketId": "", "pageSize": 30, "typeId": "", "source": 0, "ktype": 2, "keyword": "羽绒"}
          and tier_of("merchant_search", ns(ktype=2)) == 2 and tier_of("merchant_search", ns()) == 1
          and validate("merchant_search", {"keyword": "x", "ktype": 2}).ktype == 2 and dies(lambda: validate("merchant_search", {"ktype": 3})) is not None)
    check("构造：tier 2 的两个 GET 也带会话、带 equipUUID", all("Cookie" in build_request(idn, WEB_API[n], ns(), "<会话>")["headers"] and "equipUUID=" in build_request(idn, WEB_API[n], ns(), "<会话>")["url"]
                                                          for n in ("category_search", "ads_keyword")))
    cap_p = c.ROOT / "capture" / "second_launch_20261216_124500" / "tls_http2.json"
    if cap_p.is_file():
        items = json.loads(cap_p.read_text(encoding="utf-8"))
        row = next((x for x in items if x["request"] and x["request"]["headers"][0].get(":path", "").startswith("/market/findMarketMsg.action")), None)
        if row:
            hdr = row["request"]["headers"][0]
            rq = build_request(idn, WEB_API["system_notices"], ns(size=1), "<会话>")
            u = urlsplit(rq["url"])
            same_cap = (rq["method"] == hdr[":method"] and u.hostname == hdr[":authority"] and u.path == hdr[":path"].split("?")[0]
                        and parse_qsl(u.query) == parse_qsl(hdr[":path"].split("?", 1)[1])
                        and rq["body"] == base64.b64decode(row["request"]["body"]).decode("utf-8")
                        and rq["headers"].get("Content-Type") == hdr.get("content-type") and rq["headers"].get("User-Agent") == hdr.get("user-agent"))
            text, _how = c.judge(rq, 200, [("Content-Type", row["response"]["headers"][-1].get("content-type", ""))], base64.b64decode(row["response"]["body"]))
            got = json.loads(text)
            check("抓包对拍：系统消息（第 0 页、每页 1 条）构造的请求和 2026-12-16 12:45 真机上 App 发的那条逐项相同；抓包里的响应按电脑端的规则解得开、success 为真、data 是数组",
                  same_cap and got.get("success") is True and isinstance(got.get("data"), list))
        else:
            print("  跳过：抓包文件里没有 findMarketMsg 这一条，系统消息没有做抓包对拍")
    else:
        print("  跳过：没有 2026-12-16 12:45 的抓包文件，系统消息没有做抓包对拍")
    # 3) 校验
    bad = lambda name, **kw: dies(lambda: validate(name, kw))
    check("校验：未知参数、缺参数、越界、不接受的参数都会被拒", all(bad(n, **kw) for n, kw in [
        ("timeline", {"foo": 1}), ("timeline_search", {}), ("store_info", {}), ("goods_spec", {}), ("rank_merchants", {"source": 0}), ("follow_list", {"normal": 9}),
        ("store_reviews", {"type": 5, "uid": "ab" * 16}), ("timeline", {"page": -1}), ("timeline", {"page": "x"}), ("timeline", {"size": 0}), ("now_city", {"page": 1}),
        ("now_city", {"keyword": "x"}), ("product_recommend", {"pid": "1 2"}), ("product_detail", {"pid": "../x"}), ("timeline_search", {"keyword": "长" * 41}),
        ("merchant_search", {"keyword": "a\x00b"}), ("store_info", {"uid": 123})]) and dies(lambda: validate("timeline", [])) is not None)
    check("校验（对照）：合规的参数通过，默认值对", validate("store_reviews", {"uid": "ab" * 16, "type": 2, "page": 3}).type == 2 and validate("rank_merchants", {"source": 7}).source == 7
          and validate("follow_list").normal == 1 and validate("timeline").size == 30 and validate("merchant_search").keyword == "" and validate("timeline_search", {"keyword": "羽绒"}).keyword == "羽绒")
    gate_ns = lambda text: argparse.Namespace(page=0, size=30, pid="", keyword="羽绒服", uid="ab" * 16, goods="", max=2, send=True, approval=text)
    texts = ["用户 16:30 说：可以联调", "用户批准这一次", "好", "测试 16:30", "自测", "  ", "用户 09:05 批准继续"]
    agree = all((approval_problem(t) is None) == (dies(lambda t=t: c.gate(["now_city"], gate_ns(t), quiet=True, used=0)) is None) for t in texts)
    check("批准说明：和 app_client.gate 的判断在 %d 个样例上一致" % len(texts), agree and approval_problem("用户 16:30 说：可以联调") is None and approval_problem("用户批准这一次"))
    check("模式判定：不带 --send、批准说明不合规、没给 --budget，任何一种都不真发", resolve_mode(False, "用户 16:30 说：可以", 12)[0] is False
          and resolve_mode(True, "用户批准这一次", 12)[0] is False and resolve_mode(True, "用户 16:30 说：可以", 0)[0] is False
          and resolve_mode(True, "用户 16:30 说：可以", HARD_BUDGET + 1)[0] is False and resolve_mode(True, "用户 16:30 说：可以", 12) == (True, None))
    check("预算边界：100000 条可用，100001 条拒绝", resolve_mode(True, "用户 16:30 说：可以", 100000) == (True, None)
          and resolve_mode(True, "用户 16:30 说：可以", 100001)[0] is False)
    check("分档：已验证接口默认是 1，type 换值是 2；2026-12-15 18:24 后四个新接口已发的形态是 1，换了榜单 / 页签 / 分类 / 人群 / 关键词的是 2",
          tier_of("store_reviews", ns()) == 1 and tier_of("store_reviews", ns(type=1)) == 2 and tier_of("appraise_list", ns(type=1)) == 2
          and all(tier_of(n, ns()) == 1 for n in ("category_search", "ads_keyword", "rank_merchants", "follow_list")) and tier_of("timeline", ns()) == 1
          and tier_of("rank_merchants", ns(source=7)) == 2 and tier_of("rank_merchants", ns(type_id="x")) == 2 and tier_of("rank_merchants", ns(crow="y")) == 2
          and tier_of("follow_list", ns(normal=3)) == 2 and tier_of("follow_list", ns(keyword="羽绒")) == 2)
    check("分档：系统消息「第 0 页、每页 1 条」和抓包里的一样算 1，每页 30 条或翻页算 2；订单通知只有源码依据算 2",
          tier_of("system_notices", ns(size=1)) == 1 and tier_of("system_notices", ns()) == 2 and tier_of("system_notices", ns(page=1, size=1)) == 2
          and tier_of("order_notices", ns()) == 2)
    check("筛选形态（2026-12-16 加）：搜索结果的请求体 = FollowDynamicFragment 的键，没选的筛选不带键；serviceId 选 1 个是整数、多个是数组",
          body("timeline_search", keyword="围裙") == {"pageIndex": 0, "pageSize": 30, "attention": 1, "online": 0, "assure": 0, "keyWord": "围裙"}
          and body("timeline_search", keyword="围裙", btype=4, stype=[227]) == {"pageIndex": 0, "pageSize": 30, "attention": 1, "online": 0, "assure": 0, "keyWord": "围裙", "bTypeId": 4, "sTypeId": [227]}
          and body("timeline_search", keyword="", service_ids=[5])["serviceId"] == 5 and body("timeline_search", keyword="", service_ids=[5, 1])["serviceId"] == [5, 1]
          and body("timeline_search", keyword="", crowd_ids=[1, 2], brands=[257], attrs={"1": ["高帮"]}) == {"pageIndex": 0, "pageSize": 30, "attention": 1, "online": 0, "assure": 0, "keyWord": "", "crowdId": [1, 2], "attrName": {"1": ["高帮"]}, "brand": ["257"]}
          and tier_of("timeline_search", ns(keyword="x")) == 1
          and all(tier_of("timeline_search", ns(keyword="x", **kw)) == 2 for kw in ({"btype": 4}, {"stype": [227]}, {"crowd_ids": [1]}, {"service_ids": [5]}, {"brands": ["257"]}, {"attrs": {"1": ["高帮"]}})))
    v = validate("timeline_search", {"keyword": "围裙", "bTypeId": 4, "sTypeId": [227], "serviceId": 5, "crowdId": [1, 2], "brand": [257], "attrName": {"1": ["高帮"]}})
    check("筛选校验：合规的通过（brand 里的数字转成字符串）；类型不对、越界、别的接口带筛选键都会被拒",
          (v.btype, v.stype, v.service_ids, v.crowd_ids, v.brands, v.attrs) == (4, (227,), (5,), (1, 2), ("257",), {"1": ["高帮"]})
          and all(bad("timeline_search", **kw) for kw in ({"keyword": "x", "sTypeId": "227"}, {"keyword": "x", "sTypeId": [-1]}, {"keyword": "x", "crowdId": [True]},
                                                           {"keyword": "x", "serviceId": ["5"]}, {"keyword": "x", "bTypeId": -1}, {"keyword": "x", "brand": ["a b"]},
                                                           {"keyword": "x", "attrName": {"0": ["高帮"]}}, {"keyword": "x", "attrName": {"1": "高帮"}}, {"keyword": "x", "attrName": {"2": ["a\x00b"]}}))
          and bad("timeline", sTypeId=[1]) and bad("merchants", attrName={})
          and validate("timeline_search", {"crowdId": [1]}).keyword == "" and bad("timeline_search"))
    check("按分类与店内搜索（2026-12-16 加）：商户页带 typeId、店铺货源带关键词的请求体和源码一致，不带时和 app_client 构造的相同；商户页带分类 2026-12-18 起算 tier 1，店铺货源带关键词算 tier 2",
          body("merchants", type_id="4") == {"pageIndex": 0, "pageSize": 80, "typeId": "4", "source": "0"} and tier_of("merchants", ns()) == 1 and tier_of("merchants", ns(type_id="4")) == 1
          and tier_of("merchants", ns(type_id="16", page=2)) == 1
          and body("store_products", uid="ab" * 16, keyword="羽绒") == {"uid": "ab" * 16, "pageSize": 30, "pageIndex": 0, "mediaType": 2, "keyWord": "羽绒", "type": 4}
          and tier_of("store_products", ns(uid="ab" * 16)) == 1 and tier_of("store_products", ns(uid="ab" * 16, keyword="羽绒")) == 2
          and validate("merchants", {"page": 1, "typeId": "4"}).page == 1 and body("merchants", page=1)["pageIndex"] == 1)
    kl = [cache_key("store_products", ns(uid="ab" * 16, label=x)) for x in ("", "2999714", "4110500")]
    check("店铺分类页签（2026-12-17 加）：带 label 的请求体和 MerchantSearchViewModel.requestProduct 一致（type 1、labels、不带 mediaType），算 tier 2；带关键词时另带 keyWord；别的接口不接受 label",
          body("store_products", uid="ab" * 16, label="2999714") == {"uid": "ab" * 16, "pageSize": 30, "pageIndex": 0, "type": 1, "labels": ["2999714"]}
          and "mediaType" not in body("store_products", uid="ab" * 16, label="2999714")
          and "labels" not in body("store_products", uid="ab" * 16) and "labels" not in body("store_products", uid="ab" * 16, keyword="鞋")
          and body("store_products", uid="ab" * 16, label="2999714", keyword="鞋") == {"uid": "ab" * 16, "pageSize": 30, "pageIndex": 0, "keyWord": "鞋", "type": 1, "labels": ["2999714"]}
          and body("store_products", uid="ab" * 16, label="2999714", page=1)["pageIndex"] == 1
          and tier_of("store_products", ns(uid="ab" * 16, label="2999714")) == 2 and tier_of("store_products", ns(uid="ab" * 16)) == 1
          and validate("store_products", {"uid": "ab" * 16, "label": "2999714"}).label == "2999714"
          and len(set(kl)) == 3 and isinstance(hash(kl[1]), int)
          and all(bad("store_products", **kw) for kw in ({"uid": "ab" * 16, "label": "29 97"}, {"uid": "ab" * 16, "label": ""}))
          and bad("store_reviews", label="2999714") and bad("timeline", label="2999714"))
    k1, k2, k0 = cache_key("timeline_search", ns(keyword="x", attrs={"1": ["高帮"], "2": ["a", "b"]}, brands=[257])), cache_key("timeline_search", ns(keyword="x", attrs={"2": ["a", "b"], "1": ["高帮"]}, brands=[257])), cache_key("timeline_search", ns(keyword="x"))
    check("缓存键能当字典的键（带属性、品牌筛选时也是），筛选相同顺序不同算同一条，不带筛选算另一条", isinstance(hash(k1), int) and k1 == k2 and k1 != k0)
    svc0 = Service(transport=lambda req: None, live=False, log=lambda *_: None, idn=idn)
    cat = svc0.catalog()["endpoints"]
    check("目录：33 个接口——31 个电脑读通过（27 个早先的 + 2026-12-15 18:24 后经本服务发的 4 个），系统消息的一种形态和真机抓包对拍过，订单通知只有源码依据；主机只有 gz.aliyizhan.com 和 aliyizhan.com",
          len(cat) == 33 and sum(1 for e in cat if e["tier"] == 1 and e["pc_verified"]) == 31 and sum(1 for e in cat if e.get("capture_verified")) == 1
          and {e["host"] for e in cat} == {"gz.aliyizhan.com", "aliyizhan.com"})
    check("目录：白名单里只有客服评价没进目录（没有页面用它）；试过不通的 3 个列在 failed 里", set(E) - set(WEB_API) == {"kefu_reviews"} and svc0.catalog()["failed"] == c.FAILED)
    check("联系方式打码：微信留首尾、手机留前 3 后 4、描述里独立的手机号也打、非联系方式的键不动",
          mask_contact({"wxNumber": "abcdef123456", "phone": "13900000000", "qqNumber": "", "title": "致电 13900000000 详谈", "nickName": "示例服饰", "list": ["wx"]})
          == {"wxNumber": "ab****56", "phone": "138****5678", "qqNumber": "", "title": "致电 138****5678 详谈", "nickName": "示例服饰", "list": ["wx"]})
    check("Service 不给 transport 就构造不出来；真发模式不给台账路径也构造不出来", dies(lambda: Service(transport=None, live=False)) and dies(lambda: Service(transport=lambda r: None, live=True)))
    # 4) 离线：每个接口走一遍（构造真请求 → 假传输 → 响应判断）
    off = Offline(data)
    svc = Service(transport=off, live=False, log=lambda *_: None, idn=idn)
    feeds = [p["feed"] for p in data["products"].values()]
    code0, id0, uid0 = data["product_order"][0], next(iter(data["product_ids"])), data["merchant_order"][0]
    kw0 = feeds[0]["title"].split("】", 1)[1].split(" ")[0]      # 第一条货源标题里的品名（【加厚】羽绒服 女 000 → 羽绒服）
    cases = [(n, {}) for n in ("now_city", "hot_keywords", "all_types", "sticky", "carousel", "unread_count", "merchants_by_type", "hot_brands", "category_search", "ads_keyword",
                               "merchants", "merchant_search", "followed_merchants", "appraise_list", "complaints")] + [
        ("timeline", {"page": 0}), ("timeline", {"page": 1}), ("timeline_search", {"keyword": kw0}), ("voice_timeline", {"keyword": "羽绒"}),
        ("keyword_suggest", {"keyword": "羽绒"}), ("rank_merchants", {"source": 7}), ("follow_list", {"normal": 1}), ("product_recommend", {"pid": id0}),
        ("goods_spec", {"goods": code0}), ("recent_sales", {"goods": code0}), ("product_detail", {"pid": code0}), ("store_info", {"uid": uid0}),
        ("store_products", {"uid": uid0}), ("viewed_products", {"uid": uid0}), ("base_user_info", {"uid": uid0}), ("store_reviews", {"uid": uid0}),
        ("store_reviews", {"uid": uid0, "type": 1}), ("appraise_preview", {"uid": uid0}), ("appraise_list", {"type": 1}),
        ("system_notices", {"size": 1}), ("system_notices", {}), ("order_notices", {})]
    failed = []
    for name, kw in cases:
        code, obj = svc.call(dict(endpoint=name, **kw))
        if code != 200 or not obj.get("ok") or "data" not in obj:
            failed.append((name, kw, code, obj.get("error")))
    check("离线：%d 个接口 %d 次调用全部成功（外加登录 1 次）" % (len({n for n, _ in cases}), len(cases)), not failed and svc.used == len(cases) + 1 and svc.session and svc.profile["binding"] is False)
    for f in failed:
        print("    失败：%s" % (f,))
    ids = lambda page: [x["id"] for x in svc.call({"endpoint": "timeline", "page": page})[1]["data"]["result"]]
    check("离线：翻页有变化（第 1 页和第 0 页不是同一批），每页 30 条", ids(0) != ids(1) and len(ids(0)) == 30 and len(ids(1)) == 30)
    o = svc.call({"endpoint": "product_detail", "pid": code0})[1]["data"]
    check("离线：商品详情按货号取，货源、商家、评分、评价预览都在", o["product"]["code"] == code0 and o["archies"]["uid"] == o["product"]["holder"]
          and "overallScoreRate" in o["storeAppraiseStatistics"] and len(o["storeAppraise"]) == 1)
    o = svc.call({"endpoint": "store_reviews", "uid": uid0})[1]["data"]
    o1 = svc.call({"endpoint": "store_reviews", "uid": uid0, "type": 1})[1]["data"]
    check("离线：商家评价都属于这个商家；有图筛选后每条都带图", bool(o) and all(x["sellerUid"] == uid0 for x in o) and all(x["pictureUrlList"] for x in o1))
    o = svc.call({"endpoint": "store_products", "uid": uid0})[1]["data"]
    check("离线：店铺货源都属于这个商家，带 pvo", o and all(x["holder"] == uid0 and isinstance(x["pvo"], dict) for x in o))
    labs = [x["label_id"] for x in svc.call({"endpoint": "store_info", "uid": uid0})[1]["data"]["userLabel"]]
    sets = [{x["id"] for x in svc.call({"endpoint": "store_products", "uid": uid0, "label": lab})[1]["data"]} for lab in labs]
    whole = {x["id"] for x in o}
    check("离线：店铺分类页签——每个分类拿到的是这家店货源的一部分，页签之间内容不一样，翻页取同一批里的后一页",
          len(labs) >= 2 and all(0 < len(s) <= 30 and s < whole for s in sets) and len({frozenset(s) for s in sets}) == len(sets)
          and len(svc.call({"endpoint": "store_products", "uid": uid0, "label": labs[0], "page": 1})[1]["data"]) <= 30)
    o = svc.call({"endpoint": "product_recommend", "pid": id0})[1]["data"]
    check("离线：商品推荐 25 条、不含自己、pvo 为空", len(o) == 25 and id0 not in [x["id"] for x in o] and all(x["pvo"] is None for x in o))
    check("离线：搜索按关键词过滤，搜得到 / 搜不到两种情况都对", len(svc.call({"endpoint": "timeline_search", "keyword": feeds[0]["title"][-3:]})[1]["data"]["result"]) >= 1
          and svc.call({"endpoint": "timeline_search", "keyword": "不存在的词"})[1]["data"]["result"] == [] and svc.call({"endpoint": "keyword_suggest", "keyword": "羽绒"})[1]["data"])
    r7 = [m["durationNum"] for m in svc.call({"endpoint": "rank_merchants", "source": 7})[1]["data"]]
    check("离线：榜单按所选维度排好序（入驻时长从大到小）", len(r7) == 30 and r7 == sorted(r7, reverse=True))
    used_before = svc.used
    x1 = svc.call({"endpoint": "product_detail", "pid": "0000000000"})
    x2 = svc.call({"endpoint": "base_user_info", "uid": "zz" * 16})
    x3 = svc.call({"endpoint": "timeline"})
    check("离线：不存在的货号按停止条件报错（409）；停下之后的调用一律被拒且不再碰传输",
          x1[0] == 409 and x1[1].get("stopped") is True and "货号不存在" in x1[1]["error"] and x2[0] == 409 and x3[0] == 409 and svc.used == used_before + 1)
    check("离线：状态里写明是离线、没有预算", svc.status()["mode"] == "offline" and svc.status()["budget"] is None and svc.status()["live"] is False)
    check("离线：不认识的接口、试过不通的接口、参数不合法，都是 4xx 且不碰传输", svc0.call({"endpoint": "appInfo"})[0] == 404 and svc0.call({"endpoint": "week_info"})[0] == 404
          and svc0.call({"endpoint": "timeline", "page": -1})[0] == 400 and svc0.used == 0)
    # 5) 真发逻辑（假传输）
    tmp = Path(tempfile.mkdtemp(prefix="gxhy_web_selftest_"))
    try:
        SESS, WXT, JH = "ef" * 16, [("Content-Type", "application/wxt;charset=UTF-8")], [("Content-Type", "application/json;charset=UTF-8")]
        good = '{"encrypt":false,"code":null,"msg":null,"data":{"count":0},"success":true}'
        seen = []
        plan = {}                                     # 接口名 → (状态码, 响应头, 响应体)；没列的用默认的好回包

        def fake(req):
            name = req["_name"]
            seen.append(name)
            if name in plan:
                return plan[name] + (1,)
            if name is None:
                return 200, WXT + [("Set-Cookie", "JSESSIONID=%s;domain=aliyizhan.com;path=/;Secure;HttpOnly" % SESS)], c.w.encrypt_body(c.APPINFO_URL, off.login_text)[0], 1
            return 200, JH, good.encode("utf-8"), 1

        def live(**kw):
            kw.setdefault("day_used", 0)
            return Service(transport=fake, live=True, ledger=tmp / "ledger.jsonl", meta_path=tmp / "meta.jsonl", log=lambda *_: None, gap=0,
                           approval="用户 16:30 说：可以联调", idn=idn, **kw)

        s1 = live(budget=3)
        c1 = s1.call({"endpoint": "timeline"})
        c2 = s1.call({"endpoint": "product_detail", "pid": "1117962134"})
        n = len(seen)
        c3 = s1.call({"endpoint": "store_info", "uid": "ab" * 16})
        check("真发逻辑：预算 3 条 → 登录 1 + 读 2 发出去了，第 3 条读被拒且没碰传输", c1[0] == 200 and c2[0] == 200 and c3[0] == 409 and "预算不够" in c3[1]["error"]
              and len(seen) == n == 3 and s1.used == 3 and s1.quota()["remaining"] == 0)
        check("真发逻辑：登录只做一次，读请求带的是登录发回的会话，游客标志取到了", seen.count(None) == 1 and s1.session == SESS and s1.profile["binding"] is False and s1.status()["logged_in"])
        rows = [json.loads(x) for x in (tmp / "ledger.jsonl").read_text(encoding="utf-8").splitlines()]
        check("台账：先记 sent 再记 result、各 3 行、via 都是 web、批准说明在里面、当天计数是 3",
              [r["ev"] for r in rows] == ["sent", "result"] * 3 and all(r["via"] == "web" for r in rows) and all(r["approval"] for r in rows if r["ev"] == "sent")
              and c.ledger_sent_today(tmp / "ledger.jsonl") == 3)
        meta = [json.loads(x) for x in (tmp / "meta.jsonl").read_text(encoding="utf-8").splitlines()]
        dump = (tmp / "ledger.jsonl").read_text(encoding="utf-8") + (tmp / "meta.jsonl").read_text(encoding="utf-8")
        check("元数据：每条请求一行，只有状态/长度/哈希/结构，没有响应体；台账和元数据里没有会话号、设备标识",
              len(meta) == 3 and all("raw_sha256" in m and not any(k in m for k in ("data", "body", "plaintext")) for m in meta) and SESS not in dump and idn.uuid not in dump)
        seen.clear()
        s2 = live(budget=10, cache_ttl=60)
        s2.call({"endpoint": "timeline"})
        x2 = s2.call({"endpoint": "timeline"})
        x3 = s2.call({"endpoint": "timeline", "page": 1})
        check("缓存：开了 TTL 之后，同一条请求第 2 次不发（标 cached），换页才再发", seen == [None, "timeline", "timeline"] and x2[1]["cached"] is True and x3[1]["cached"] is False)
        seen.clear()
        detail_svc = live(budget=9, cache_ttl=120)
        reads = [{"endpoint": "product_detail", "pid": code0}, {"endpoint": "recent_sales", "goods": code0},
                 {"endpoint": "product_recommend", "pid": "ab" * 16}, {"endpoint": "goods_spec", "goods": code0}]
        replies = [detail_svc.call(q) for q in reads * 2]
        check("详情：二次进入四项都重新读取，不存缓存，仍受预算限制",
              all(code == 200 and not out['cached'] for code, out in replies) and not detail_svc.cache
              and detail_svc.call(reads[0])[0] == 409 and seen == [None] + [q['endpoint'] for q in reads] * 2)
        seen.clear()
        s3 = live(budget=10)
        y1 = s3.call({"endpoint": "rank_merchants", "source": 7})
        y2 = s3.call({"endpoint": "store_reviews", "uid": "ab" * 16, "type": 1})
        y3 = s3.call({"endpoint": "store_reviews", "uid": "ab" * 16})
        y4 = s3.call({"endpoint": "rank_merchants", "source": 8, "typeId": "4"})
        check("分档拦截：没加 --allow-unverified 时，tier 2 的接口和换了 type 的调用都被拒（403）且不碰传输，连登录都没做；tier 1 照常",
              y1[0] == 403 and y2[0] == 403 and y3[0] == 200 and y4[0] == 403 and seen == [None, "store_reviews"] and y2[1]["tier"] == 2 and y3[1]["tier"] == 1)
        seen.clear()
        y5 = s3.call({"endpoint": "merchants", "typeId": "4"})
        y6 = s3.call({"endpoint": "merchants", "page": 1, "typeId": "16"})
        check("商户页分类（2026-12-18 加）：没加 --allow-unverified 时，带 typeId 的 merchants 照常发、回包标 tier 1（登录本次运行里已经做过，不再发）；榜单页带分类还是被拒",
              y5[0] == 200 and y6[0] == 200 and y5[1]["tier"] == 1 and y6[1]["tier"] == 1 and seen == ["merchants", "merchants"])
        seen.clear()
        vurl, turl = c.G + "market/getVoiceFriendsTimeLineV2.action?marketCode=gz", c.G + "market/getMarketFriendsTimeLineV6.action?marketCode=gz"
        unrec = '{"msg":"无法识别你说的商品信息，请重新录入。例如：我想买lv包包，阿迪运动鞋，羽绒服 等","code":"-1","success":false}'
        plan["voice_timeline"] = (200, WXT, c.w.encrypt_body(vurl, unrec)[0])
        s8 = live(budget=10)
        u1 = s8.call({"endpoint": "voice_timeline", "keyword": "鞋子"})
        plan["timeline"] = (200, WXT, c.w.encrypt_body(turl, unrec)[0])
        u2 = s8.call({"endpoint": "timeline"})
        rows8 = [json.loads(x) for x in (tmp / "ledger.jsonl").read_text(encoding="utf-8").splitlines()][-4:]
        check("语音搜索「没有识别」（2026-12-18 加）：voice_timeline 回 success:false、code -1、msg 以「无法识别你说的商品信息」开头时按正常回包处理——200、空的语音搜索结果、带 recognized=false 和那句提示，不停、台账记 ok=true、元数据里有备注，后面照常；同样的话回在别的接口上照旧停（409、台账记 ok=false）",
              u1[0] == 200 and u1[1]["data"]["recognized"] is False and u1[1]["data"]["result"]["goodsDOS"] == [] and "无法识别" in u1[1]["data"]["message"]
              and u2[0] == 409 and s8.stopped is not None and "success=False" in s8.stopped
              and [r["ev"] for r in rows8] == ["sent", "result", "sent", "result"] and [r["ok"] for r in rows8 if r["ev"] == "result"] == [True, False]
              and (tmp / "meta.jsonl").read_text(encoding="utf-8").count("语音搜索没有识别") == 1)
        del plan["timeline"]
        plan["voice_timeline"] = (200, WXT, c.w.encrypt_body(vurl, '{"msg":"x","code":"U1008","success":false}')[0])
        s9 = live(budget=10)
        u3 = s9.call({"endpoint": "voice_timeline", "keyword": "鞋子"})
        del plan["voice_timeline"]
        check("语音搜索别的 success:false（比如 U1008）照旧是停止条件，后面的调用一律 409",
              u3[0] == 409 and s9.stopped is not None and "U1008" in s9.stopped and s9.call({"endpoint": "voice_timeline", "keyword": "鞋子"})[0] == 409)
        seen.clear()
        s4 = live(budget=10, allow_unverified=True)
        z1 = s4.call({"endpoint": "follow_list", "normal": 3})
        z2 = s4.call({"endpoint": "rank_merchants", "source": 9})
        check("分档放行：加了 --allow-unverified 之后 tier 2 的也能发", z1[0] == 200 and z2[0] == 200 and seen == [None, "follow_list", "rank_merchants"] and z1[1]["tier"] == 2)
        seen.clear()
        s4b = live(budget=10, allow_unverified=True, block_unverified=("rank_merchants",))
        b1 = s4b.call({"endpoint": "rank_merchants", "source": 9})
        b2 = s4b.call({"endpoint": "follow_list", "normal": 3})
        check("--block-unverified：加了 --allow-unverified 也单独拦住点名的 tier 2 接口（403、不碰传输、连登录都没做），别的 tier 2 照常；状态里能看到拦了谁；接口名写错会报错",
              b1[0] == 403 and b1[1]["tier"] == 2 and "block-unverified" in b1[1]["error"] and b2[0] == 200 and b2[1]["tier"] == 2 and seen == [None, "follow_list"]
              and s4b.status()["block_unverified"] == ["rank_merchants"] and s4.status()["block_unverified"] == []
              and dies(lambda: parse_block("rank_merchants,nope")) is not None and parse_block(" follow_list, rank_merchants ,follow_list") == ("follow_list", "rank_merchants"))
        seen.clear()
        plan["store_info"] = (200, WXT, c.w.encrypt_body(c.G + "x.action", '{"msg":"没有登录或登陆超时，请重新登录！","code":"U1008","success":false}')[0])
        s5 = live(budget=10)
        w1 = s5.call({"endpoint": "timeline"})
        n = len(seen)
        w2 = s5.call({"endpoint": "store_info", "uid": "ab" * 16})
        w3 = s5.call({"endpoint": "timeline"})
        check("停止条件：一条读回 U1008 → 记下原因、之后的调用一律 409 且不再碰传输、状态里能看到停的原因",
              w1[0] == 200 and w2[0] == 409 and "U1008" in w2[1]["error"] and w3[0] == 409 and len(seen) == n + 1 == 3 and "U1008" in s5.status()["stopped"] and w3[1]["stopped"] is True)
        rows = [json.loads(x) for x in (tmp / "ledger.jsonl").read_text(encoding="utf-8").splitlines()]
        check("台账：停下那次也记了 result（ok=false、带原因）", rows[-1]["ev"] == "result" and rows[-1]["ok"] is False and "U1008" in rows[-1]["stop_reason"])
        seen.clear()
        plan.clear()
        plan[None] = (200, WXT, c.w.encrypt_body(c.APPINFO_URL, '{"msg":"x","code":"U1008","success":false}')[0])
        s6 = live(budget=10)
        v = s6.call({"endpoint": "timeline"})
        check("停止条件：登录本身回 U1008 → 停，一条读都不发", seen == [None] and v[0] == 409 and s6.session is None and "U1008" in s6.stopped)
        seen.clear()
        plan.clear()

        def boom(req):
            seen.append(req["_name"])
            raise OSError("network down")
        s7 = Service(transport=boom, live=True, idn=idn, ledger=tmp / "ledger.jsonl", meta_path=tmp / "meta2.jsonl", log=lambda *_: None, gap=0, day_used=0, budget=10, approval="用户 16:30 说：可以联调")
        v = s7.call({"endpoint": "now_city"})
        check("网络出错：只发 1 次、不重试、记下原因并停下", seen == ["now_city"] and v[0] == 409 and "网络层出错" in s7.stopped and s7.call({"endpoint": "now_city"})[0] == 409 and len(seen) == 1)
        seen.clear()
        plan.clear()
        s8 = live(budget=10, day_used=c.DAY_CAP - 1)
        check("显示剩余额度取本次与当天可用条数的较小值", s8.quota()["remaining"] == 1)
        v = s8.call({"endpoint": "timeline"})
        v2 = s8.call({"endpoint": "now_city"})
        check("日上限：今天台账已发到只差 1 条时，要登录 + 读（2 条）的被拒且没碰传输；免登录的 1 条放行",
              v[0] == 409 and "今天的额度不够" in v[1]["error"] and seen == ["now_city"] and v2[0] == 200 and s8.day_used() == c.DAY_CAP - 1)
        seen.clear()
        plan.clear()
        contact = json.dumps({"encrypt": False, "code": None, "msg": None, "success": True, "data": [
            {"wxNumber": "abcdef123456", "phone": "13900000000", "nickName": "示例", "remark": "致电 13900000000", "id": "ff" * 16}]}, ensure_ascii=False)
        plan["merchants"] = (200, WXT, c.w.encrypt_body(c.G + "x.action", contact)[0])
        s9, s10 = live(budget=10), live(budget=10, show_contact=True)
        m1 = s9.call({"endpoint": "merchants"})[1]["response"]["data"][0]
        m2 = s10.call({"endpoint": "merchants"})[1]["response"]["data"][0]
        check("联系方式：默认打码后给页面（masked_contact = true）；加了 --show-contact 才原样给",
              m1["wxNumber"] == "ab****56" and m1["phone"] == "138****5678" and m1["remark"] == "致电 138****5678" and s9.call({"endpoint": "merchants"})[1]["masked_contact"] is True
              and m2["wxNumber"] == "abcdef123456" and m2["phone"] == "13900000000")
        out = json.dumps([s1.call({"endpoint": "merchants"})[1], s9.status()], ensure_ascii=False) + (tmp / "ledger.jsonl").read_text(encoding="utf-8")
        check("给页面的内容、台账里都没有会话号和设备标识", SESS not in out and idn.uuid not in out)
        s11 = live(budget=2)
        check("预算 2：登录 + 1 条读正好用完；再要免登录的也被拒", s11.call({"endpoint": "timeline"})[0] == 200 and s11.used == 2 and s11.call({"endpoint": "now_city"})[0] == 409)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    check("真实台账和 web_runs 目录自始至终没被碰", (c.LEDGER.read_bytes() if c.LEDGER.is_file() else b"") == real_before
          and (sorted(p.name for p in WEB_RUNS.glob("*.jsonl")) if WEB_RUNS.is_dir() else []) == real_runs_before)
    # 6) HTTP 层：离线模式，127.0.0.1 临时端口
    svc = Service(transport=Offline(data), live=False, log=lambda *_: None, idn=idn)
    tmp_web = Path(tempfile.mkdtemp(prefix="gxhy_web_static_"))
    httpd = serve(svc, 0, tmp_web)
    th = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
    th.start()
    port = httpd.server_address[1]
    try:
        def req(method, path, body=None, headers=None, host=None):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
            if host:
                conn.putrequest(method, path, skip_host=True)
                conn.putheader("Host", host)
                for k, v in (headers or {}).items():
                    conn.putheader(k, v)
                if body is not None:
                    conn.putheader("Content-Length", str(len(body)))
                conn.endheaders(body)
            else:
                conn.request(method, path, body=body, headers=headers or {})
            r = conn.getresponse()
            data = r.read()
            conn.close()
            return r.status, r.getheader("Content-Type"), data
        st, ct, body_ = req("GET", "/api/status")
        check("HTTP：GET /api/status 是 200 的 JSON，写明离线", st == 200 and "json" in ct and json.loads(body_)["mode"] == "offline" and json.loads(body_)["used"] == 0)
        st, ct, body_ = req("GET", "/api/catalog")
        check("HTTP：GET /api/catalog 列出 33 个接口", st == 200 and len(json.loads(body_)["endpoints"]) == 33)
        st, ct, body_ = req("POST", "/api/call", json.dumps({"endpoint": "timeline"}).encode("utf-8"), {"Content-Type": "application/json"})
        o = json.loads(body_)
        check("HTTP：POST /api/call 取到找货流（先登录 1 次，再读 1 条）", st == 200 and o["ok"] and len(o["data"]["result"]) == 30 and o["quota"]["used"] == 2 and "http_ms" in o)
        st, ct, body_ = req("POST", "/api/call", b"not json", {"Content-Type": "application/json"})
        st2 = req("POST", "/api/call", b"{}", {"Content-Type": "text/plain"})[0]
        st3 = req("POST", "/api/other", b"{}", {"Content-Type": "application/json"})[0]
        st4, _, body4 = req("POST", "/api/call", json.dumps({"endpoint": "appInfo"}).encode(), {"Content-Type": "application/json"})
        st5, _, body5 = req("POST", "/api/call", json.dumps({"endpoint": "timeline", "page": "bad"}).encode(), {"Content-Type": "application/json"})
        check("HTTP：坏 JSON 400、类型不对 415、没有的路径 404、不认识的接口 404、参数不合法 400", (st, st2, st3, st4, st5) == (400, 415, 404, 404, 400) and o is not None)
        st, ct, svg = req("GET", "/img/ph/goods/p000-1.svg")
        st2, ct2, svg2 = req("GET", "/img/ph/avatar/m00.svg")
        st3 = req("GET", "/img/ph/goods/a%20b.svg")[0]
        check("HTTP：占位图是 SVG（货品图、头像两种），名字里有非法字符的 404", st == 200 and "svg" in ct and svg.startswith(b"<svg") and st2 == 200 and b"<circle" in svg2 and st3 == 404)
        st, ct, body_ = req("GET", "/")
        (tmp_web / "sub").mkdir()
        (tmp_web / "sub" / "a.js").write_text("console.log(1)", encoding="utf-8")
        (tmp_web / ".secret").write_text("x", encoding="utf-8")
        st2, ct2, body2 = req("GET", "/sub/a.js")
        st3 = req("GET", "/.secret")[0]
        st4, _, body4 = req("GET", "/../scripts/web_server.py")
        (tmp_web / "fixtures").mkdir()
        (tmp_web / "fixtures" / "x.json").write_text('{"a": 1}', encoding="utf-8")
        st5, ct5, body5 = req("GET", "/fixtures/x.json")
        check("HTTP：没有 index.html 时根路径给出提示；静态文件按类型返回；隐藏文件、越出 web/ 的路径都是 404；子目录里的 JSON 可以取",
              st == 200 and "前端还没有放进来".encode() in body_ and st2 == 200 and b"console.log" in body2 and "javascript" in ct2 and st3 == 404 and st4 == 404
              and st5 == 200 and "json" in ct5 and body5 == b'{"a": 1}')
        st = req("GET", "/api/status", host="evil.example.com")[0]
        st2 = req("OPTIONS", "/api/call")[0]
        st3 = req("POST", "/api/call", json.dumps({"endpoint": "now_city"}).encode(), {"Content-Type": "application/json", "Origin": "http://evil.example.com"}, host="localhost:%d" % port)[0]
        check("HTTP：Host 不是本机的 403；跨域预检 403；本机 Host 的请求照常", st == 403 and st2 == 403 and st3 == 200)
        st, _, body_ = req("GET", "/api/status")
        check("HTTP：status 里记着这几次调用（登录 1 + 读 2）", json.loads(body_)["used"] == 3)
        httpd.RequestHandlerClass.extra_hosts = frozenset({"203.0.113.9:%d" % port})
        st = req("GET", "/api/status", host="203.0.113.9:%d" % port)[0]
        st2 = req("GET", "/api/status", host="evil.example.com")[0]
        st3 = req("POST", "/api/call", json.dumps({"endpoint": "now_city"}).encode(), {"Content-Type": "application/json"}, host="203.0.113.9:%d" % port)[0]
        httpd.RequestHandlerClass.extra_hosts = frozenset()
        st4 = req("GET", "/api/status", host="203.0.113.9:%d" % port)[0]
        check("HTTP：--allow-host 名单里的 Host 放行（GET 和 POST 都是），不在名单里的仍 403；名单撤掉后又回到 403", (st, st2, st3, st4) == (200, 403, 200, 403))
        check("--allow-host 的解析：去空白、转小写、去重；缺端口或带空格的报错；空串是空名单", parse_allow_host(" 192.0.2.1:9002, EXAMPLE.com:80,192.0.2.1:9002 ") == ("192.0.2.1:9002", "example.com:80")
              and dies(lambda: parse_allow_host("example.com")) is not None and dies(lambda: parse_allow_host("a b:80")) is not None and parse_allow_host("") == ())
        check("端口上已经有服务在听时不起、直接报错（Windows 上两个进程能绑同一个端口）", "已经有别的服务在听" in (dies(lambda: serve(svc, port)) or "") and port_busy(port) and not port_busy(0))
    finally:
        httpd.shutdown()
        httpd.server_close()
        shutil.rmtree(tmp_web, ignore_errors=True)
    print("自测结束：失败 %d 项。全程没有联网（只在 127.0.0.1 的临时端口上起过一次离线服务），用的是假传输、临时台账和临时目录，没碰真实台账。" % ok[0])
    return ok[0]


def main(argv):
    ap = argparse.ArgumentParser(description="共享货源 App 后端的本地接口服务（默认离线模式，不往外发任何请求）")
    ap.add_argument("cmd", nargs="?", default="serve", choices=["serve", "selftest"])
    ap.add_argument("--port", type=int, default=8787, help="监听端口。默认 8787；8765 在这台机器上常被静态预览服务占着")
    ap.add_argument("--host", default="127.0.0.1", help="监听地址。默认 127.0.0.1（只有本机能连）；要让别的机器访问给 0.0.0.0，并同时给 --allow-host")
    ap.add_argument("--allow-host", default="", help="额外接受的 Host（浏览器地址栏里的「主机名:端口」），逗号分隔，例如 192.0.2.1:9002。只监听 127.0.0.1 时用不着")
    ap.add_argument("--web-dir", default=str(WEB), help="托管哪个目录里的静态页面（入口 index.html）。默认是项目里的 web/")
    ap.add_argument("--send", action="store_true", help="真发。还必须同时给 --approval 和 --budget，否则按离线启动")
    ap.add_argument("--approval", default="", help="用户这一次的批准说明，要带时间，会记进台账")
    ap.add_argument("--budget", type=int, default=0, help="本次运行最多发几条（含登录），1 到 %d" % HARD_BUDGET)
    ap.add_argument("--allow-unverified", action="store_true", help="真发时连电脑没发过的接口 / 参数组合（tier 2）也放行")
    ap.add_argument("--block-unverified", default="", help="点名拦住的 tier 2 接口名，逗号分隔；加了 --allow-unverified 也不发它们（某个第二档接口在服务端已经失效时用）")
    ap.add_argument("--show-contact", action="store_true", help="真发时联系方式（微信号、手机号、QQ）原样给页面，不打码")
    ap.add_argument("--cache", type=int, default=120, help="真发模式的缓存秒数（商品详情、最近购买、推荐、规格除外）；0 表示不缓存")
    ap.add_argument("--duration", type=int, default=0, help="运行多少秒后自己退出（0 表示一直运行到按 Ctrl+C）")
    args = ap.parse_args(argv)
    if args.cmd == "selftest":
        return 1 if selftest() else 0
    if not 1024 <= args.port <= 65535:
        print("--port 要在 1024 到 65535 之间")
        return 2
    web_dir = Path(args.web_dir).resolve()
    if not web_dir.is_dir():
        print("--web-dir 不是一个目录：%s" % web_dir)
        return 2
    try:
        block = parse_block(args.block_unverified)
        allow_hosts = parse_allow_host(args.allow_host)
    except ValueError as e:
        print(e)
        return 2
    live, why = resolve_mode(args.send, args.approval, args.budget)
    if live:
        service = Service(transport=c.send, live=True, budget=args.budget, approval=args.approval.strip(), allow_unverified=args.allow_unverified,
                          show_contact=args.show_contact, cache_ttl=max(0, args.cache), ledger=c.LEDGER,
                          meta_path=WEB_RUNS / (time.strftime("%Y%m%d_%H%M%S") + ".jsonl"), block_unverified=block)
    else:
        service = Service(transport=load_offline(), live=False)
    if args.send and not live:
        print("没有按真发启动：%s。现在是离线模式。\n" % why)
    run(service, args.port, web_dir, duration=max(0, args.duration), host=(args.host or "127.0.0.1").strip(), allowed_hosts=allow_hosts)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
