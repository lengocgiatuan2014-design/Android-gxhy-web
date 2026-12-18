#!/usr/bin/env python3
"""生成 web 前端离线模式用的假数据 web/fixtures/data.json（给 web_server.py 的离线模式用）。

结构照真实响应：键名、键序、嵌套层次、每个键的类型和「为空的比例」，都取自已落盘（已打码）的真实响应明文；
值全部是现编的——没有任何真实的商家、货源、评价、联系方式、设备或账号的值。少数整数代码（state、mediaType、
newMembersType、评分这类标识/开关）照抄样本，因为界面靠它们区分样式；其余数字、所有字符串都是生成的。

生成完自检：夹具里长度不小于 6 的字符串（图片占位路径除外），没有一条和样本里的某个字符串值完全相同；
夹具里像手机号的串都以 1390000 开头（这是我编的号段）。web_server.py 的 selftest 会再跑一遍。

用法（仓库根）：
  python -I -X utf8 scripts/web_fixtures.py            # 重新生成，并自检
  python -I -X utf8 scripts/web_fixtures.py --check    # 只自检现有的 data.json
"""
import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / "artifacts" / "live_calls"
RUN = ROOT / "capture" / "first_launch_20261215_102050"            # 首启抓到的接口原文（结构来源之一）
OUT = ROOT / "web" / "fixtures" / "data.json"

N_PRODUCTS, N_MERCHANTS, N_REVIEWS = 72, 30, 60
TZ = timezone(timedelta(hours=8))
BASE = int(datetime(2026, 12, 15, 10, 0, 0, tzinfo=TZ).timestamp() * 1000)   # 假数据的时间都写在 2026-12-15 前后
FAKE_MOBILE = "1390000"                                                   # 假手机号的号段
ALIAS = {"热搜词": "weekHotKeyWord", "全部分类与人群属性": "getAllTypeAndCrowdAttr", "当前城市": "getNowCity"}   # 早先的记录文件用中文名

CATS = ["羽绒服", "卫衣", "牛仔裤", "毛衣", "大衣", "连衣裙", "风衣", "打底衫", "马甲", "围巾", "短靴", "双面呢", "羊绒衫", "衬衫", "西裤",
        "针织衫", "T恤", "半身裙", "休闲裤", "皮衣", "棉服", "棒球服", "阔腿裤", "吊带"]
ADJ = ["加厚", "新款", "韩版", "宽松", "修身", "高腰", "显瘦", "工厂直供", "一件代发", "现货", "高端定制", "原单", "尾货", "顶级精工", "秋冬季", "情侣款", "大码"]
STYLES = ["女", "男", "女宽松", "男修身", "情侣", "女装", "男装", "中长款", "短款", "连帽", "立领"]
FABRIC = ["全棉", "涤纶", "羊毛混纺", "90白鸭绒", "牛仔布", "雪纺", "针织面料", "灯芯绒", "腈纶", "奥绒"]
FEATURE = ["做工精细", "不起球不褪色", "版型正", "颜色正", "厚度适中", "上身效果好", "不易变形", "克重足"]
DEAL = ["一件代发", "批量拿货", "七天退换", "48小时内发货", "来样定制", "支持退换"]
CITY = ["广州", "杭州", "深圳", "东莞", "佛山", "中山", "泉州", "温州", "苏州", "宁波"]
BIZ = ["锦程", "恒达", "优品", "鑫源", "盛泰", "瑞丰", "宏图", "佳艺", "晨曦", "羽尚", "衣恋", "韩姿", "尚品", "雅韵", "云帆", "领航", "启航", "卓越", "锐意", "新潮",
       "锦尚", "汇美", "丽人", "恒信", "天成", "和兴", "广源", "伟业"]
BIZ_SUFFIX = ["服饰", "服装厂", "贸易商行", "制衣厂", "服装商行", "服饰有限公司", "服装经营部", "时装屋"]
MARKETS = ["示例服装批发市场", "示例时装城", "示例服装城", "示例布匹市场", "示例大厦"]
MERCHANT_TAG = ["源头工厂", "实力商家", "新品频出", "老牌档口"]
STORE_TAG = ["回头率", "好评率", "发货速度", "响应速度"]
SERVICES = ["48小时发货", "7天包换", "退货包运费", "极速退款", "正品保障"]
CROWDS = ["女装", "男装", "童装", "中老年", "大码"]
TYPES = ["女装", "男装", "童装", "鞋靴", "箱包", "配饰", "家居服", "运动装", "中老年装", "大码装"]
TYPE_EN = ["Women", "Men", "Kids", "Shoes", "Bags", "Accessories", "Homewear", "Sportswear", "Elderly", "PlusSize"]
BRANDS = ["示例", "样例", "演示", "虚拟", "参考", "样板", "练习", "习作"]
HOT_WORDS = ["羽绒服", "卫衣", "牛仔裤", "毛衣", "大衣", "连衣裙", "风衣", "打底衫", "马甲", "围巾", "短靴", "双面呢", "羊绒", "衬衫", "西裤", "童装", "运动裤", "皮衣", "针织衫"]
VOCAB = HOT_WORDS + ["羽绒", "羽绒内胆", "牛仔裤女", "牛仔裤男", "阔腿牛仔裤", "卫衣女", "连帽卫衣", "毛衣女", "高领毛衣", "毛衣裙", "大衣女", "毛呢大衣",
                     "连衣裙秋冬", "针织连衣裙", "长款风衣", "短款风衣", "打底衫女", "加绒打底衫", "羽绒服男", "轻薄羽绒服", "儿童羽绒服", "马甲女", "棉马甲",
                     "羊绒衫女", "双面呢大衣", "皮衣男", "皮衣女", "西裤男", "休闲西裤", "衬衫男", "衬衫女", "白衬衫", "运动裤男", "运动裤女"]
REVIEWS = ["质量很好，和描述一致，发货也快。", "版型不错，面料手感好，会回购。", "老板服务态度好，尺码标准。", "第一次拿货，包装仔细，没有色差。",
           "性价比高，档口位置好找。", "回复及时，补货很快。", "衣服有点薄，但整体还行。", "拿了几次货了，一直很稳定。", "款式和图片一样，销量不错。",
           "发货速度快，包装结实。", "尺码偏小一点，下次拿大一码。", "颜色很正，客户反馈好。"]
NOTICE_TITLE = ["平台服务时间调整公告", "冬季货源上新提醒", "关于规范商品描述的说明", "物流时效说明", "账号安全提醒", "春节前后发货安排", "新手拿货指南", "退换货规则更新说明"]
NOTICE_DESC = ["这是离线模式的示例通知，内容是编的。", "点开可以查看详情（示例地址，打不开）。", "平台会不定期发布通知，这里是示例。", "示例：请以 App 里的实际通知为准。"]
ATTR_NAMES = ["面料", "厚薄", "版型", "风格", "衣长", "袖长", "领型", "图案", "流行元素", "上市年份季节"]
ATTR_VALUES = ["牛仔布", "加厚", "宽松", "通勤", "常规", "长袖", "连帽", "纯色", "刺绣", "2026年冬季"]
GENERIC = {"48小时发货", "7天包换", "退货包运费", "极速退款", "正品保障"}      # 服务标签这种通用短语，撞上了也不算泄露

# 标识、开关、评分这类整数代码：照抄样本（各条目本来就该是同一个取值空间里的值）
KEEP = re.compile(r"^(state|mediaType|membersType|newMembersType|merchantType|auth|promise|is\w+|hasCollect|freeShip|display|type|t|hid|del|edit|loginType|wxUser|"
                  r"mobileVerified|allowPicProduct|collectCount|friendsCount|guaranteeLevel|addType|mouthState|isSellOut|isApply|protectStatus|memberDiscountType|"
                  r"collectPriceType|source|sourceType|overallScore|qualityScore|serviceScore|shipScore|pictureNum|isHidden|sort|pid)$")
ID_KEYS = re.compile(r"^(id|uid|holder|pid|sellerUid|parentId|productId|userCode|marketId|levelId|cityId|chatUid|wx_id|bw_id|gLevelId|shopId|brandId|"
                     r"label_id|systemId|cid|tid|surperCode|specCode|click_uuid|marketCityId|goodsCode)$")
PHONE_KEYS = ("phone", "mobilePhone", "cityPhone", "innerPhone")
WX_KEYS = ("wxNumber", "weChatNo", "wsWx", "wsWxNumber", "cityWxNumber", "wechatId", "wx")
COUNT_KEYS = ("views", "attention", "weekAttention", "wsWeekAttention", "mouthSale", "goodappraise", "review", "clickCount", "newUserNo", "releaseNumber",
              "invitNumber", "attentionInit", "shipValue", "money", "integral", "mSale", "collectedCount", "downloadedCount", "uploadedCount", "durationNum",
              "specialMakeNum", "merchantMonthlySales", "userSum", "searchNum", "productCount", "num", "val", "monthSaleCount", "total", "allNum", "overallScoreNum",
              "countNum", "userCount", "returnRate")
AVATAR = re.compile(r"(?i)(icon|avatar|head)")
TYPE_ICON_KEYS = ("typeIcon", "typeSelect", "iconBg", "blackWs", "typeIconWs2", "typeIconV4", "typeIconV4Sel", "enTypeIconV4", "enTypeIconV4Sel", "typeIconV5",
                  "typeIconV5Sel", "typeIconV6")
FLAGS_01 = ("freeShip", "hasCollect", "isAttention", "black", "sponsor", "guarantee", "promise", "auth", "display", "isSellOut", "isApply", "isFans", "isCustomer",
            "wxUser", "allowPicProduct", "isHidden", "isWillExpire")
GUEST_ZERO = ("hasCollect", "isAttention", "black", "isFans", "isCustomer", "isHidden")
FORCE_NULL = ("password", "sessionId", "authorizedCode")                 # 凭据类的键在假数据里一律为空


# ---------------------------------------------------------------- 样本与骨架
def plaintext(v):
    if isinstance(v, dict) and "plaintext" in v:
        v = v["plaintext"]
    return json.loads(v) if isinstance(v, str) else v


def sources():
    """({接口路径名: 明文对象}, 首启每条请求的响应原文)。只用来取结构；接口名取 URL 最后一段（去掉 .action）。"""
    out, first, every = {}, [], []
    files = sorted((LIVE / "runs").glob("*/bodies.json")) + sorted(LIVE.glob("*_bodies.json"))
    for f in files:
        for k, v in json.loads(f.read_text(encoding="utf-8")).items():
            obj = plaintext(v)
            if not (isinstance(obj, dict) and "data" in obj):
                continue                                                           # 没拿到的（U1008）不用
            every.append(obj)
            out.setdefault(ALIAS.get(k, k.split("@")[-1].replace(".action", "")), obj)
    for row in json.loads((RUN / "app_api_exchanges.json").read_text(encoding="utf-8")):       # 首启见过的几个（当前城市、分类图标、广告词…）
        first.append(row.get("response") or "")
        try:
            out.setdefault(row["url"].split("?")[0].rsplit("/", 1)[-1].replace(".action", ""), json.loads(row["response"]))
        except (ValueError, TypeError):
            pass                                                                   # 被 logcat 截断的不用
    return out, first, every


def skel(x):
    """一个值的类型骨架：[类型, 为空的比例, 附加]。附加：标量是样本值，列表是元素骨架和样本长度，字典是各键的骨架。"""
    if x is None:
        return ["null", 1.0, None]
    if isinstance(x, bool):
        return ["bool", 0.0, x, True]
    if isinstance(x, (int, float)):
        return ["num", 0.0, x, True]
    if isinstance(x, str):
        return ["str", 0.0, x, True]
    if isinstance(x, list):
        return ["list", 0.0, skel_many(x) if x else None, len(x)]
    return ["dict", 0.0, skel_dict([x])]


def skel_dict(dicts):
    """一组同类对象的合并骨架：键取并集（按第一次出现的顺序），每个键记下为空的比例和第一个非空值的类型。"""
    keys = []
    for d in dicts:
        for k in d:
            if k not in keys:
                keys.append(k)
    out = {}
    for k in keys:
        vals = [d[k] for d in dicts if k in d]
        nn = [v for v in vals if v is not None]
        if not nn:
            out[k] = ["null", 1.0, None]
        elif isinstance(nn[0], dict):
            out[k] = ["dict", 1 - len(nn) / len(vals), skel_dict(nn)]
        elif isinstance(nn[0], list):
            inner = [e for v in nn for e in v]
            out[k] = ["list", 1 - len(nn) / len(vals), skel_many(inner) if inner else None, round(sum(len(v) for v in nn) / len(nn))]
        else:
            out[k] = ["bool" if isinstance(nn[0], bool) else "num" if isinstance(nn[0], (int, float)) else "str", 1 - len(nn) / len(vals), nn[0],
                      all(v == nn[0] for v in nn)]                                # 最后一位：非空的样本值是否全都相同
    return out


def skel_many(items):
    dicts = [x for x in items if isinstance(x, dict)]
    return ["dict", 0.0, skel_dict(dicts)] if dicts else skel(items[0])


# ---------------------------------------------------------------- 生成
class Ctx:
    """一次填充的上下文。seed 决定随机数（同样的 seed 永远得到同样的值）；ov 是指定的值（关联关系），键是从根到这里的路径（"user.nickName"），
    值可以是从上下文取值的函数；counts 是列表的长度；force_null 是强制为空的键（任何层级）；path 是当前在哪一层。"""

    def __init__(self, seed, ov=None, counts=None, force_null=(), path=()):
        self.seed, self.ov, self.counts, self.force_null, self.path = seed, ov or {}, counts or {}, set(FORCE_NULL) | set(force_null), tuple(path)

    def sub(self, key):
        """进入下级键 key（顶层的 key 是空的，不算进路径）。"""
        return Ctx("%s/%s" % (self.seed, key), self.ov, self.counts, self.force_null, self.path + ((key,) if key else ()))

    def el(self, i):
        """列表里的第 i 个元素：路径不变，seed 里记下序号（idx() 用）。"""
        return Ctx("%s#%d" % (self.seed, i), self.ov, self.counts, self.force_null, self.path)

    def name(self, key=""):
        """查指定的值用的键：就是到当前这一层为止的路径（sub() 已经把本层的键记进 path 了）；在根上时就是键本身。"""
        return ".".join(self.path) if self.path else key


def digest(ctx, key, tag=""):
    return hashlib.blake2b(("%s|%s|%s" % (ctx.seed, key, tag)).encode("utf-8"), digest_size=16).digest()


def r01(ctx, key, tag=""):
    return int.from_bytes(digest(ctx, key, tag)[:8], "big") / 2 ** 64


def ri(ctx, key, lo, hi, tag=""):
    return lo + int(r01(ctx, key, tag) * (hi - lo + 1)) % (hi - lo + 1)


def pick(ctx, key, pool, tag=""):
    return pool[ri(ctx, key, 0, len(pool) - 1, tag)]


def hexid(ctx, key, tag=""):
    return digest(ctx, key, tag).hex()


def idx(ctx):
    """列表里第几项（列表元素的 seed 以 #序号 开头一段，后面可能还接着子键）。"""
    m = re.search(r"#(\d+)(/|$)", ctx.seed)
    return int(m.group(1)) if m else 0


def ts(ctx, key, days=30):
    return BASE - ri(ctx, key, 0, days * 24 * 3600 * 1000, "ts")


def ymdhms(t):
    return datetime.fromtimestamp(t / 1000, TZ).strftime("%Y-%m-%d %H:%M:%S")


def placeholder(ctx, key):
    kind = "avatar" if AVATAR.search(key) else "misc"
    return "/img/ph/%s/%s.svg" % (kind, hexid(ctx, key, "ph")[:10])


def fake_str(key, ctx):
    if ID_KEYS.match(key):
        return hexid(ctx, key)
    if key == "code":
        return str(1000000000 + ri(ctx, key, 0, 899999999))
    if key in WX_KEYS:
        return "fx_%s_%03d" % (pick(ctx, key, ["fushi", "zhiyi", "shanghang"]), ri(ctx, key, 1, 999))
    if key in PHONE_KEYS:
        return FAKE_MOBILE + "%04d" % ri(ctx, key, 0, 9999)
    if key == "qqNumber":
        return "" if r01(ctx, key, "q") < 0.7 else "90000%03d" % ri(ctx, key, 1, 999)
    if key in ("evitcaKeew", "password"):
        return None
    if key in ("shipFastView", "replyFastView", "shipFast", "replyFast"):
        return pick(ctx, key, ["24小时内", "12小时内", "1小时内", "当天", "3天内"])
    if key == "returnRateView":
        return "%d%%" % ri(ctx, key, 1, 30)
    if key == "onlineTime":
        return pick(ctx, key, ["1小时前在线", "今天在线", "3天内在线"])
    if key in ("createdTime", "sysTime", "lastLoginData"):
        return ymdhms(ts(ctx, key, 3))
    if key in ("showExpireTime", "expireTime", "show_time", "end_time", "lastEditDate", "expireColor") and not key.endswith("Color"):
        return "2026-%02d-%02d" % (ri(ctx, key, 11, 12), ri(ctx, key, 1, 28))
    if key == "houseNumber":
        return "%d%s%02d" % (ri(ctx, key, 1, 6), pick(ctx, key, list("ABC")), ri(ctx, key, 1, 40, "n"))
    if key == "watermark":
        return "无"
    if key == "memType":
        return str(ri(ctx, key, 0, 3))
    if key == "levelDesc":
        return "普通会员"
    if key == "termName":
        return "7天包换"
    if key == "serviceName":
        return pick(ctx, key, SERVICES)
    if key == "address":
        return "广东" + pick(ctx, key, ["广州", "东莞", "佛山"])
    if key == "cityName":
        return pick(ctx, key, CITY) + "市"
    if key == "score":
        return str(ri(ctx, key, 1, 9))
    if re.search(r"^(en[A-Z]|eng$|typeEng)", key):
        return "Sample"
    if re.search(r"(?i)url|icon|^pic$|^image$|^imgurl$|^bg$|thumb|picturePath|blackWs|qr$", key):
        return placeholder(ctx, key)
    return "示例文本"


def fake_num(key, ctx, observed):
    if key == "id" or (ID_KEYS.match(key) and not isinstance(observed, str)):
        return 1 + int(hexid(ctx, key)[:4], 16) % 400
    if key in FLAGS_01:                                    # 0/1 开关：游客态该是 0 的一律 0，其余三成左右为 1（样本里就是有 0 有 1）
        return 0 if key in GUEST_ZERO else (1 if r01(ctx, key, "f") < 0.3 else 0)
    if key == "newMembersType":                           # 会员 / 冠名等级代码：样本里出现过的几种里挑一个
        return pick(ctx, key, [0, 31, 40, 50, 101, 110, 130, 160])
    if KEEP.match(key) and isinstance(observed, (int, float)) and not isinstance(observed, bool) and abs(observed) <= 200:
        return observed
    if key in ("price", "orderPrice") or re.search(r"(?i)price$", key):
        v = ri(ctx, key, 15, 1980)
        return float(v) if isinstance(observed, float) else v
    if key == "deadline":                              # 商家的入驻月数（2026-12-15 真实的榜单数据实测：几十；不是时间戳）
        return ri(ctx, key, 1, 120)
    if re.search(r"(?i)time(?!Diff)|date|^now$|^edit$", key):
        return ts(ctx, key)
    if key in COUNT_KEYS:
        return ri(ctx, key, 0, 100 if key in ("specialMakeNum",) else 9000)
    if key == "timeDiff":
        return ri(ctx, key, 1, 900)
    if key == "floor":
        return ri(ctx, key, 1, 8)
    if re.search(r"(?i)avg$|Rate$", key):
        return round(r01(ctx, key), 2)
    return ri(ctx, key, 0, 500)


def fill(node, key, ctx):
    """按骨架填一个值。指定的值优先；其次按真实的为空比例置空；再次按键名规则生成。"""
    kind, nr, payload = node[0], node[1], node[2]
    if kind == "null" or key in ctx.force_null:
        return None
    if ctx.name(key) in ctx.ov:
        v = ctx.ov[ctx.name(key)]
        return v(ctx) if callable(v) else v
    if key not in ctx.counts and r01(ctx, key, "null") < nr:      # 指定了长度的列表不会被置空
        return None
    if len(node) > 3 and node[3] and key not in ctx.ov and (kind == "bool" or (kind == "str" and len(payload) <= 3)):
        return payload                                                         # 样本里恒定的布尔值、以及 3 个字以内的短串（空串、"无"这类）照抄；更长的字符串一律重编，免得把真实文案抄进来
    if kind == "str":
        return fake_str(key, ctx)
    if kind == "num":
        return fake_num(key, ctx, payload)
    if kind == "bool":
        return r01(ctx, key, "b") < 0.5
    if kind == "list":                                   # 长度：指定的 > 样本长度（不超过 12 时）> 2 到 10 之间取一个
        n = ctx.counts.get(key, node[3] if node[3] and node[3] <= 12 else ri(ctx, key, 2, 10))
        return [fill(node[2], "", ctx.el(i)) for i in range(n)] if node[2] else []   # 元素本身不带键名：它的子键的路径就是「列表的键.子键」
    return {k: fill(v, k, ctx.sub(k)) for k, v in payload.items()}


# ---------------------------------------------------------------- 各类实体
def merchant(i):
    c = Ctx("m%02d" % i)
    name = pick(c, "biz", BIZ) + pick(c, "suf", BIZ_SUFFIX)
    n = 1 + i % 6
    return {
        "i": i, "uid": hexid(c, "uid"), "id": hexid(c, "id"), "name": name, "nick": name if len(name) <= 10 else name[:10],
        "icon": "/img/ph/avatar/m%02d.svg" % i, "market": MARKETS[i % len(MARKETS)], "city": CITY[i % len(CITY)], "floor": n,
        "house": "%d%s%02d" % (n, "ABC"[i % 3], 1 + i * 7 % 40), "wx": "fx_%s_%03d" % (["fushi", "zhiyi", "shanghang"][i % 3], i + 1), "phone": FAKE_MOBILE + "%04d" % i,
        "remark": "主营%s、%s，%s，%s。档口长期稳定出货，欢迎实地看货。" % (CATS[i % len(CATS)], CATS[(i * 7 + 3) % len(CATS)], DEAL[i % len(DEAL)], DEAL[(i + 2) % len(DEAL)]),
    }


def product(j, ms):
    c = Ctx("p%03d" % j)
    price = 15 + (j * 37) % 1900
    t = "【%s】%s %s %03d" % (pick(c, "adj", ADJ), pick(c, "cat", CATS), pick(c, "st", STYLES), j)
    return {
        "j": j, "id": hexid(c, "id"), "code": str(1000000000 + j * 7919 % 900000000),
        "title": ("%d 💰 %s" % (price, t)) if j % 3 == 0 else t, "price": price, "pics": ["/img/ph/goods/p%03d-%d.svg" % (j, k) for k in range(6 + j % 6)],
        "description": "本款为%s%s，面料%s，%s。支持%s，%s。拿货前请联系档口确认颜色和尺码。" % (
            pick(c, "adj", ADJ), pick(c, "cat", CATS), pick(c, "f", FABRIC), pick(c, "fe", FEATURE), pick(c, "s1", DEAL), pick(c, "s2", DEAL)),
        "created": BASE - (j * 31 + 5) * 3600 * 1000, "views": 20 + (j * 613) % 8000, "holder": ms[j % len(ms)]["uid"],
    }


def items(obj, *path):
    """从明文对象里按路径取列表；取不到就是空列表。"""
    for p in path:
        obj = obj.get(p) if isinstance(obj, dict) else None
    return obj if isinstance(obj, list) else []


def build(smp, every, login_response):
    """骨架从多份样本合并：同一个实体在不同接口里带的字段多少不一样（商家列表里的商家不带标签和服务，店铺信息和商家搜索里的带）。"""
    s = smp
    d = lambda o: o.get("data") if isinstance(o, dict) else None
    feeds, lists, arch, users, revs_ = [], [], [], [], []
    for o in every:
        feeds += items(o, "data", "result") + items(o, "data", "superShow") + items(o, "data", "result", "goodsDOS")
        lists += items(o, "data") if isinstance(d(o), list) and d(o) and isinstance(d(o)[0], dict) and "pictureCount" in d(o)[0] else []
        arch += items(o, "data") if isinstance(d(o), list) and d(o) and isinstance(d(o)[0], dict) and "houseNumber" in d(o)[0] else []
        arch += [d(o).get("archies")] if isinstance(d(o), dict) and isinstance(d(o).get("archies"), dict) else []
        users += [d(o).get("user")] if isinstance(d(o), dict) and isinstance(d(o).get("user"), dict) else []
        users += [x.get("pvo") for x in items(o, "data") if isinstance(x, dict) and isinstance(x.get("pvo"), dict)]
        for r in items(o, "data"):
            if isinstance(r, dict) and "overallScore" in r:
                revs_.append(r)
                arch.append(r.get("archivesMouthsVO"))
                users += [r.get("userVO"), r.get("appraiseUserVO")]
    arch, users = [x for x in arch if isinstance(x, dict)], [x for x in users if isinstance(x, dict)]
    sk_feed, sk_list = skel_many(feeds), skel_many(lists)
    sk_detail, sk_arch, sk_user = skel(s["productPrivateDetailsV2"]["data"]["product"]), skel_many(arch), skel_many(users)
    sk_rev, sk_store = skel_many(revs_), skel(s["myStoreInfoV2"]["data"])

    ms = [merchant(i) for i in range(N_MERCHANTS)]
    ps = [product(j, ms) for j in range(N_PRODUCTS)]
    by_uid = {m["uid"]: m for m in ms}

    def archies(m):
        n = m["i"]
        ov = {"id": m["id"], "uid": m["uid"], "nickName": m["nick"], "iconUrl": m["icon"], "marketName": m["market"], "cityName": m["city"] + "市", "floor": m["floor"],
              "houseNumber": m["house"], "wxNumber": m["wx"], "phone": m["phone"] if n % 4 else None, "remark": m["remark"], "describeInfo": m["remark"],
              "deadline": 3 + (n * 7) % 118,
              "marketLabelFullName": MERCHANT_TAG[n % 4], "marketLabelLogogram": MERCHANT_TAG[n % 4][:2], "archivesBack": "/img/ph/back/m%02d.svg" % n,
              # 嵌套的对象只改其中几个键，其余键照真实结构生成（标签、服务、人群每项各是什么由序号决定）
              "service.description": lambda c: SERVICES[(n + idx(c)) % 5], "service.hid": False,
              "storeTag.t": lambda c: idx(c), "storeTag.name": lambda c: STORE_TAG[idx(c) % 4], "storeTag.num": lambda c: 80 + (n * 7 + idx(c)) % 19, "storeTag.val": 0,
              "rankTag.t": lambda c: 5 + idx(c), "rankTag.name": lambda c: ["销量", "回复"][idx(c) % 2], "rankTag.num": lambda c: 1 + idx(c), "rankTag.val": 0}
        return fill(sk_arch, "", Ctx(m["uid"] + "/arch", ov, {"service": 2, "crowd": 2, "storeTag": 0 if n % 5 == 0 else 3, "rankTag": 0 if n % 3 else 2}))

    def user(m):
        n = m["i"]
        ov = {"id": m["uid"], "nickName": m["nick"], "userName": "demo_user_%02d" % n, "iconUrl": m["icon"], "wxNumber": m["wx"], "phone": FAKE_MOBILE + "%04d" % n,
              "description": m["remark"], "roles.name": "示例角色", "roles.code": "DEMO"}
        return fill(sk_user, "", Ctx(m["uid"] + "/user", ov, {"roles": 1}))

    arch = {m["uid"]: archies(m) for m in ms}
    users = {m["uid"]: user(m) for m in ms}

    def forms(p):
        m, a = by_uid[p["holder"]], arch[by_uid[p["holder"]]["uid"]]
        common = {"id": p["id"], "pid": p["id"], "code": p["code"], "title": p["title"], "price": p["price"], "description": p["description"], "createdTime": p["created"],
                  "views": p["views"], "holder": p["holder"], "parentId": p["holder"], "pictureCount": len(p["pics"]), "picturePath": p["pics"][0],
                  "pics": {"picList": p["pics"], "videoList": [], "videoThumb": []}}
        flat = {k: a.get(k) for k in ("userIcon", "floor", "houseNumber", "service", "wxNumber", "marketLabelFullName", "marketLabelLogogram", "newMembersType",
                                       "membersType", "sponsor", "guarantee")}
        flat["userIcon"] = m["icon"]
        # 真实的货源流里每条的 service 是字符串数组（商家对象里才是 {description} 对象）
        svc = [SERVICES[(p["j"] + q) % 5] for q in range(2)]
        feed = fill(sk_feed, "", Ctx(p["code"] + "/feed", dict(common, **{**flat, "service": svc}), force_null=("phone", "pvo", "shopAvatar", "wsWx")))
        lst = fill(sk_list, "", Ctx(p["code"] + "/list", dict(common, pvo=users[m["uid"]]), force_null=("phone", "wsWx")))
        n = p["j"]
        attrs = [{ATTR_NAMES[(n + k * 2) % 10]: ATTR_VALUES[(n * 3 + k) % 10]} for k in range(4)]
        detail = fill(sk_detail, "", Ctx(p["code"] + "/detail", dict(common, pvo=users[m["uid"]], attrV2=attrs), counts={"attrV2": 4}, force_null=("phone", "wsWx")))
        return {"feed": feed, "list": lst, "detail": detail}

    prods = {p["code"]: dict(p, **forms(p)) for p in ps}
    id_to_code = {p["id"]: p["code"] for p in ps}

    revs = []
    for k in range(N_REVIEWS):
        m, p, c = ms[k % len(ms)], ps[(k * 5) % len(ps)], Ctx("r%02d" % k)
        buyer = dict(users[m["uid"]], id=hexid(c, "uid"), nickName="买家示例%02d" % k, userName="demo_buyer_%02d" % k, iconUrl="/img/ph/avatar/r%02d.svg" % k, phone=None)
        pics = ["/img/ph/review/r%02d-%d.svg" % (k, q) for q in range(k % 4)]
        ov = {"uid": hexid(c, "uid"), "sellerUid": m["uid"], "description": pick(c, "txt", REVIEWS), "pictureUrlList": pics, "pictureUrl": ",".join(pics),
              "userVO": buyer, "appraiseUserVO": users[m["uid"]], "archivesMouthsVO": arch[m["uid"]], "createdTime": p["created"],
              "orderGoodsVO.goodsCode": p["code"], "orderGoodsVO.goodsName": p["title"], "orderGoodsVO.goodsImage": p["pics"][0],
              "orderGoodsVO.goodsPrice": p["price"], "orderGoodsVO.payPrice": p["price"]}
        revs.append(fill(sk_rev, "", Ctx("r%02d" % k, ov, counts={"pictureUrlList": k % 4, "orderGoodsVO": 1})))

    brand_name = lambda i: "%s%s%d" % (BRANDS[i % 8], TYPES[i % 10], i)
    brands = [{"id": i + 1, "name": brand_name(i), "search": "search?keyword=%d" % i, "icon": "/img/ph/icon/b%d.svg" % i,
               "eng": "Sample %d" % i, "sort": 0, "searchNum": 100 + i * 7} for i in range(40)]
    stores, specs = {}, {}
    for m in ms:
        n = m["i"]
        # 商家二维码图片：App 的「商家名片」把它带给小程序名片页（整个 archies 是按对象指定的，所以在这里补这个键）
        a = dict(arch[m["uid"]], qrCode="/img/ph/qr/m%02d.svg" % n)
        ov = {"archies": a, "user": users[m["uid"]], "isAttention": 1 if n % 5 == 0 else 0, "redDot": 0, "black": 0, "illegalNumV2": n % 7, "illegalNum": str(n % 7),
              "closeConcat": 1 if n % 9 == 8 else 0, "punishCloseConcat": 1 if n % 11 == 10 else 0,        # 这两个为 1 时 App 会拦住「复制微信」
              "merchantMonthlySales": 13 * n % 900, "attentionYearWeek": 3 * n % 200, "isAttentionTop": 0, "showExpireTimeColor": "#EF9631",
              "illegalNumColor": "#F84B67", "returnRate": "%d.%d%%" % (n % 30, n % 10), "friendInfo": None, "chatUid": None,
              "userLabel.uid": m["uid"], "userLabel.label_name": lambda c: "%s%d" % (MERCHANT_TAG[(n + idx(c)) % 4], idx(c)),
              "userLabel.label_url": lambda c: "/img/ph/label/l%d.svg" % idx(c), "userLabel.sort": lambda c: idx(c), "userLabel.productCount": 3}
        stores[m["uid"]] = fill(sk_store, "", Ctx(m["uid"] + "/store", ov, {"userLabel": 2 + n % 3}))
    for code, p in prods.items():
        ov = {"code": code, "picUrl": p["pics"][0], "description": p["description"], "goodsSpec.goodsCode": code,
              "goodsSpec.specName": lambda c: "%s/%d" % (["S", "M", "L", "XL"][idx(c) % 4], idx(c) + 1), "goodsSpec.specGoodsPrice": lambda c: p["price"] + idx(c),
              "goodsSpec.specGoodsStorage": lambda c: 50 - idx(c) * 7, "goodsSpec.specSaleNum": 0, "goodsSpec.sort": lambda c: idx(c),
              "goodsSpec.membershipCardPrice": lambda c: p["price"] + idx(c)}
        specs[code] = fill(skel(s["findGoodsSpec"]["data"]), "", Ctx(code + "/spec", ov, {"goodsSpec": 2 + p["j"] % 3}))

    def fixed(name, ov=None, counts=None, force_null=()):
        return fill(skel(s[name]["data"]), "", Ctx("fixed/" + name, ov or {}, counts or {}, force_null))

    login = {"encrypt": False, "code": None, "msg": None, "success": True,
             "data": fill(skel(json.loads(login_response)["data"]), "", Ctx(
                 "login", {"user.id": "0" * 32, "user.nickName": "游客示例", "user.userName": "demo_guest", "user.iconUrl": "/img/ph/avatar/guest.svg",
                           "user.description": "这是一段示例简介。", "user.integral": 0, "user.collectCount": 0, "user.friendsCount": 0,
                           "binding": False, "isProxy": False, "hasBuySupply": False, "marketSource": False, "wsSource": False, "isAddFriend": 0, "firstLogin": True},
                 force_null=("password", "sessionId", "authorizedCode", "mobilePhone", "phone", "wxNumber")))}
    return {
        "meta": {"note": "共享货源 App 接口的离线假数据：结构照真实响应，值全部是编的。由 scripts/web_fixtures.py 生成，不要手改。",
                 "counts": {"products": len(prods), "merchants": len(ms), "reviews": len(revs)}, "base_ts": BASE, "mobile_prefix": FAKE_MOBILE},
        "login": login,
        "fixed": {
            "now_city": fixed("getNowCity", {"id": "0" * 32, "name": "示例市", "code": "01", "picUrl": "/img/ph/misc/city.svg", "countNum": 0}, force_null=("cityPhone", "cityWxNumber", "wx")),
            "hot_keywords": [{"score": str(1 + i % 9), "name": w} for i, w in enumerate(HOT_WORDS)],
            "all_types": fixed("getAllTypeAndCrowdAttr", {
                **{"type." + k: (lambda c, k=k: "/img/ph/icon/t%d%s.svg" % (idx(c) % 10, "-s" if k.endswith("Sel") or k == "typeSelect" else "")) for k in TYPE_ICON_KEYS},
                "type.typeName": lambda c: TYPES[idx(c) % 10], "type.enTypeName": lambda c: TYPE_EN[idx(c) % 10], "type.typeId": lambda c: idx(c) + 1,
                "type.typeSort": lambda c: idx(c), "type.userSum": lambda c: 100 + idx(c) * 37,
                "brand.name": lambda c: brand_name(idx(c)), "brand.icon": lambda c: "/img/ph/icon/b%d.svg" % idx(c), "brand.eng": lambda c: "Sample %d" % idx(c),
                "brand.search": lambda c: "search?keyword=%d" % idx(c), "brand.sort": 0, "brand.searchNum": lambda c: 100 + idx(c) * 7,
                "crowd.name": lambda c: CROWDS[idx(c) % 5], "crowd.enName": "Sample", "crowd.sort": lambda c: idx(c),
                "service.description": lambda c: SERVICES[idx(c) % 5], "term.description": lambda c: "%d天退换" % (3 * (idx(c) + 1)), "term.sort": lambda c: idx(c),
                "searchServiceFirst.description": lambda c: SERVICES[idx(c) % 5], "searchServiceSecond.description": lambda c: SERVICES[idx(c) % 5]},
                counts={"type": 10, "brand": 40, "crowd": 4, "service": 5, "term": 5, "searchServiceFirst": 3, "searchServiceSecond": 6, "parts": 3}),
            "category": fill(skel(s["categorySearchList"]["data"]), "", Ctx("fixed/category", {
                "categoryId": lambda c: 1 + idx(c), "categoryName": lambda c: (CATS + CROWDS + TYPES)[idx(c) % len(CATS + CROWDS + TYPES)],
                "enCategoryName": lambda c: "Sample %d" % idx(c), "search": lambda c: "sample-%d" % idx(c), "searchNum": lambda c: 100 + idx(c) * 37}, counts={"": 9})),
            "ads_keyword": ["羽绒服", "卫衣", "牛仔裤", "大衣", "连衣裙"],
            "sticky": fill(skel(s["getSuperStickSourceFreeV2"]["data"]), "", Ctx("fixed/sticky", {
                "image": lambda c: "/img/ph/banner/s%02d.svg" % idx(c), "uid": lambda c: ms[idx(c) % len(ms)]["uid"], "create_time": lambda c: ts(c, "ct"),
                "end_time": lambda c: BASE + 30 * 86400 * 1000}, counts={"": 10})),
            "carousel": fill(skel(s["getCarouselList"]["data"]), "", Ctx("fixed/carousel", {
                "nickName": lambda c: "买家示例%02d" % idx(c), "iconUrl": lambda c: "/img/ph/avatar/c%02d.svg" % idx(c), "uid": lambda c: hexid(c, "uid"),
                "createdTime": lambda c: ymdhms(ts(c, "ct", 1)), "sysTime": lambda c: ymdhms(ts(c, "st", 1)), "timeDiff": lambda c: 1 + idx(c) * 7,
                "orderPrice": lambda c: 60 + idx(c) * 23}, counts={"": 10})),
            "merchants_by_type": fill(skel(s["findMarketByTypeV2"]["data"]), "", Ctx("fixed/mbt", {
                "name": lambda c: TYPES[idx(c) % 10], "typeEng": lambda c: TYPE_EN[idx(c) % 10], "description": lambda c: "%s商家" % TYPES[idx(c) % 10],
                "userCount": lambda c: 20 + idx(c) * 11, "iconBg": lambda c: "/img/ph/icon/bg%d.svg" % (idx(c) % 10)}, counts={"": 11})),
            "unread_count": {"createTime": None, "count": 0},
            "followed_merchants": [], "complaints": [],
            # 系统消息（SystemNotification）：没有留档样本，键名照实体类和 12-16 抓包里的真实响应手写，值全是编的；时间散在基准日当天、前几天、去年，用来看时间格式
            "system_notices": [{"id": hexid(Ctx("notice%d" % k), "id"), "title": NOTICE_TITLE[k], "desc": NOTICE_DESC[k % len(NOTICE_DESC)], "type": 0, "appType": 0,
                                "url": "https://example.invalid/notice/%d" % k, "imgurl": "/img/ph/banner/n%02d.svg" % k, "ext": None,
                                "createTime": [BASE + (6 * 3600 + 30 * 60) * 1000, BASE - 3 * 3600 * 1000, BASE - 86400 * 1000 * 3, BASE - 86400 * 1000 * 9,
                                               BASE - 86400 * 1000 * 40, BASE - 86400 * 1000 * 200, BASE - 86400 * 1000 * 400, BASE - 86400 * 1000 * 700][k]}
                               for k in range(8)],
            "order_notices": [],
        },
        "keywords": {"vocab": VOCAB},
        "hot_brands": {str(t): [b for b in brands if b["id"] % 11 == t][:8] for t in range(11)},
        "products": prods, "product_ids": id_to_code, "product_order": [p["code"] for p in ps],
        "merchants": {m["uid"]: dict(arch[m["uid"]], uid=m["uid"]) for m in ms}, "merchant_order": [m["uid"] for m in ms],
        "stores": stores, "users": users, "reviews": revs, "specs": specs,
    }


# ---------------------------------------------------------------- 自检
def strings(x, out):
    if isinstance(x, str):
        out.append(x)
    elif isinstance(x, dict):
        for v in x.values():
            strings(v, out)
    elif isinstance(x, list):
        for v in x:
            strings(v, out)


def image_hosts(objs):
    hosts = set()

    def walk(x):
        m = re.match(r"^https?://([^/?#]+)", x) if isinstance(x, str) else None
        if m:
            hosts.add(m.group(1))
        elif isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    for o in objs:
        walk(o)
    return sorted(hosts)


def check(data, smp, first):
    """返回问题列表（空列表就是通过）。"""
    bad, mine, real = [], [], set()
    strings(data, mine)
    for v in list(smp.values()) + [json.loads(x) for x in first if x.lstrip().startswith("{") and x.rstrip().endswith("}") and len(x) > 2]:
        tmp = []
        strings(v, tmp)
        real.update(tmp)
    mine = [s for s in mine if len(s) >= 6 and not s.startswith("/img/")]
    hit = sorted({s for s in mine if s in real and s not in GENERIC})
    if hit:
        bad.append("有 %d 个字符串和真实样本里的某个值完全相同（前 5 个）：%s" % (len(hit), hit[:5]))
    mob = re.compile(r"(?<![0-9A-Za-z])1[3-9]\d{9}(?![0-9A-Za-z])")
    odd = sorted({s for s in mine if any(not m.startswith(FAKE_MOBILE) for m in mob.findall(s))})
    if odd:
        bad.append("有 %d 个像手机号的串不是我编的号段（前 5 个）：%s" % (len(odd), odd[:5]))
    for name in ("products", "merchants", "reviews", "stores", "specs", "product_ids", "product_order", "merchant_order"):
        if not data.get(name):
            bad.append("池子是空的：%s" % name)
    return bad


def main(argv):
    ap = argparse.ArgumentParser(description="生成 web 前端离线模式的假数据")
    ap.add_argument("--check", action="store_true", help="只自检现有的 data.json")
    args = ap.parse_args(argv)
    smp, first, every = sources()
    row = next(x for x in json.loads((RUN / "app_api_exchanges.json").read_text(encoding="utf-8")) if "appInfo.action" in x["url"])
    if not args.check:
        data = build(smp, every, row["response"])
        data["meta"]["image_hosts_seen"] = image_hosts(every)
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        print("已生成 %s（%.0f KB）" % (OUT, OUT.stat().st_size / 1024))
    data = json.loads(OUT.read_text(encoding="utf-8"))
    bad = check(data, smp, first)
    for b in bad:
        print("错 " + b)
    print("自检结束：问题 %d 项。样本 %d 个接口；夹具里货源 %d、商家 %d、评价 %d。" % (
        len(bad), len(smp), len(data.get("products", {})), len(data.get("merchants", {})), len(data.get("reviews", []))))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
