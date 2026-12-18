"""v1 GET routes and standalone, loopback-only sample server. Standard library only."""
import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

# Relative path, legacy operation, legacy key for a path parameter (if different).
ROUTES = {
    'timeline': 'products', 'timeline_search': 'products/search', 'voice_timeline': 'products/voice',
    'product_recommend': 'recommendations/{id}', 'product_detail': 'products/{code}',
    'goods_spec': 'products/{code}/specs', 'recent_sales': 'products/{code}/sales',
    'viewed_products': 'merchants/{uid}/viewed-products',
    'merchants': 'merchants', 'merchant_search': 'merchants/search', 'rank_merchants': 'merchants/rank',
    'merchants_by_type': 'merchants/by-type', 'follow_list': 'following', 'followed_merchants': 'following/legacy',
    'store_info': 'merchants/{uid}', 'store_products': 'merchants/{uid}/products',
    'base_user_info': 'users/{uid}', 'store_reviews': 'merchants/{uid}/reviews',
    'appraise_preview': 'merchants/{uid}/ratings', 'appraise_list': 'reviews', 'complaints': 'complaints',
    'all_types': 'categories', 'category_search': 'categories/home', 'hot_brands': 'brands/hot',
    'hot_keywords': 'keywords/hot', 'keyword_suggest': 'keywords/suggestions', 'ads_keyword': 'keywords/ads',
    'now_city': 'city', 'sticky': 'promotions', 'carousel': 'announcements',
    'system_notices': 'notices/system', 'order_notices': 'notices/orders', 'unread_count': 'notices/unread',
}
PREFIX = '/api/v1/'
PATH_KEYS = {'product_detail': 'pid', 'product_recommend': 'pid', 'goods_spec': 'goods', 'recent_sales': 'goods'}
FILTERS = ('crowdId', 'serviceId', 'sTypeId', 'brand', 'attrName')


def path_key(name):
    match = re.search(r'{(\w+)}', ROUTES[name])
    return match[1] if match else None


def query_keys(name, spec, paged, sizeable, filters):
    keys = set(spec.get('extra') or {})
    if spec.get('keyword'):
        keys.add('keyword')
    if name in paged:
        keys.add('page')
    if name in sizeable:
        keys.add('size')
    if spec.get('filters'):
        keys.update(filters)
    return keys


def parse_route(target):
    if len(target.encode('utf8')) > 4096:
        raise ValueError('请求路径和查询串合计不能超过 4096 字节')
    raw, _, query = target.partition('?')
    if not raw.startswith(PREFIX):
        return None, {}
    relative = raw[len(PREFIX):]
    # Match literal endpoints first, regardless of registry order.
    for name, pattern in sorted(ROUTES.items(), key=lambda item: '{' in item[1]):
        key = path_key(name)
        match = re.fullmatch(pattern.replace('{' + key + '}', '([^/]+)') if key else pattern, relative)
        if match:
            break
    else:
        return None, {}
    params = {}
    for k, v in parse_qsl(query, keep_blank_values=True, strict_parsing=True, errors='strict', max_num_fields=20):
        if k in params or k in ('pid', 'uid', 'goods', 'endpoint', 'code', 'id'):
            raise ValueError('参数重复或与路径冲突：' + k)
        if k in FILTERS:
            try:
                v = json.loads(v)
            except (ValueError, RecursionError):
                raise ValueError(k + ' 需要 URL 编码后的 JSON 数组或对象') from None
            if not isinstance(v, dict if k == 'attrName' else list) or not v:
                raise ValueError(k + ' 不能为空，数组和对象须用 JSON 表示')
        params[k] = v
    if key:
        val = unquote(match[1], errors='strict')
        if not re.fullmatch('[0-9A-Za-z]{1,32}', val):
            raise ValueError(key + ' 仅支持 1 到 32 位字母或数字')
        params[PATH_KEYS.get(name, key)] = val
    return name, params


def error(status, message):
    return status, {'ok': False, 'error': message}


def dispatch(target, service, allowed, mode):
    # No navigation, prefetch or copied offline example can trigger a live call.
    if service.live and mode != 'live':
        return error(403, '当前为真实模式，拒绝未明确指定模式的读取；请改用离线实例。')
    if not service.live and mode not in ('', 'offline'):
        return error(403, '请求模式与离线服务不符')
    try:
        name, params = parse_route(target)
        if not name:
            return error(404, '没有这个 v1 接口')
        unused = params.keys() - allowed[name]
        if unused:
            raise ValueError('此接口不支持参数：' + ', '.join(sorted(unused)))
        if name == 'timeline_search' and not any(params.get(k) for k in ('keyword', *FILTERS, 'bTypeId')):
            raise ValueError('请提供关键词或至少一个筛选条件')
    except ValueError as exc:
        return error(400, str(exc))
    return service.call(dict(endpoint=name, **params))


class Demo:
    """Replay only synthetic examples embedded in the supplied public OpenAPI contract."""
    live = False

    def __init__(self, doc):
        self.ops = {v['get']['operationId']: v['get'] for k, v in doc['paths'].items() if k.startswith(PREFIX)}
        self.allowed = {n: {PATH_KEYS.get(n, p['name']) if p['in'] == 'path' else p['name'] for p in op['parameters']}
                        for n, op in self.ops.items()}
        self.used = 0

    def call(self, params):
        name = params['endpoint']
        op = self.ops[name]
        for p in op['parameters']:
            k = PATH_KEYS.get(name, p['name']) if p['in'] == 'path' else p['name']
            if k not in params:
                if p['required']:
                    return error(400, '缺少参数：' + k)
                continue
            v, schema = params[k], p['schema']
            if p['in'] == 'path' and v != p['example']:
                return error(404, '模拟包没有这个标识，请使用列表示例中的值')
            if schema['type'] == 'integer':
                if not re.fullmatch(r'[0-9]{1,6}', v):
                    return error(400, k + ' 必须为非负整数')
                x = int(v)
                if not schema.get('minimum', 0) <= x <= schema.get('maximum', 999999) or x not in schema.get('enum', [x]):
                    return error(400, k + ' 超出范围')
            elif k in FILTERS:
                if not valid_filter(k, v):
                    return error(400, k + ' 筛选值不合法')
            elif (not schema.get('minLength', 0) <= len(v) <= schema.get('maxLength', 4096)
                  or not re.fullmatch(schema.get('pattern', '.*'), v)):
                return error(400, k + ' 格式不正确')
        self.used += 1
        example = op['responses']['200']['content']['application/json']['example']
        return 200, dict(example, quota={'used': self.used, 'budget': None, 'remaining': None})


def valid_filter(key, value):
    if key == 'attrName':
        return len(value) <= 30 and all(re.fullmatch('[1-9][0-9]?', k) and isinstance(v, list) and 1 <= len(v) <= 20
            and all(isinstance(t, str) and re.fullmatch(r'[^\x00-\x1f\x7f]{1,40}', t) for t in v) for k,v in value.items())
    if len(value) > 20:
        return False
    if key == 'brand':
        return all(type(x) in (str, int) and re.fullmatch('[0-9A-Za-z_,-]{1,40}', str(x)) for x in value)
    return all(type(x) is int and 0 <= x <= 999999 for x in value)


def demo_server(directory, port):
    files = {'/docs': ('swagger.html', 'text/html'), '/openapi.json': ('openapi.json', 'application/json'),
             '/guide': ('API_INTEGRATION.md', 'text/plain')}
    demo = Demo(json.loads((directory / 'openapi.json').read_text(encoding='utf8')))

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            uri = urlsplit(self.path).path
            if self.headers.get('Host') not in {f'{h}:{self.server.server_port}' for h in ('127.0.0.1','localhost')}:
                result = error(403, '仅允许本机访问')
            elif uri in ('/', '/docs/', *files):
                file, mime = files.get(uri, files['/docs'])
                self.send_bytes(200, (directory / file).read_bytes(), mime)
                return
            elif uri == '/api/status':
                result = 200, dict(mode='offline', live=False, demo=True, used=demo.used, stopped=None)
            else:
                result = dispatch(self.path, demo, demo.allowed, self.headers.get('X-GXHY-Mode', ''))
            self.send_bytes(result[0], json.dumps(result[1], ensure_ascii=False).encode(), 'application/json')

        def send_bytes(self, code, data, mime):
            self.send_response(code)
            self.send_header('Content-Type', mime+'; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(data)

    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='共享货源 · 纯离线示例服务')
    parser.add_argument('--port', type=int, default=8788)
    args = parser.parse_args()
    with demo_server(Path(__file__).resolve().parent, args.port) as server:
        print(f'离线示例：http://127.0.0.1:{server.server_port}/docs  Ctrl+C 退出', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
