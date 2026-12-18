"""Generate the caller-facing reference from the same registry as the HTTP adapter."""
import json
from urllib.parse import urlencode
import api_v1 as api

BASE = 'http://127.0.0.1:8788'
NOTES = {
    'timeline':'从这里开始。取 result 数组中同一条记录的 code、id、holder，分别用于详情、推荐和店铺。动态列表可能重复，按 id 去重。',
    'timeline_search':'传非空 keyword 或至少一项筛选条件。离线实例只演示关键词匹配，不模拟所有筛选效果。',
    'product_detail':'用货号 code 查详情，不要传 32 位 id。图片取 product.pics.picList；浏览量优先取 data.views。',
    'product_recommend':'按货源 id 查询推荐，不用货号。返回值本身是数组，不再套 result。',
    'recent_sales':'最近购买预览，最多 4 条。没有记录时 list 为空，不能传 page。',
    'goods_spec':'同一货号可能有多个规格。库存、价格分别取各规格字段，不用标题推断。',
    'voice_timeline':'提交文字而非音频。结果取 result.goodsDOS，不是 result 数组。',
    'store_products':'商家 uid 来自商家列表或货源 holder；可传 keyword 做店内搜索。离线分页仅作演示。',
    'store_info':'商家主体字段名为 archies；商家 uid 与商家记录 id 不是同一个值。',
    'merchants':'按分类浏览商家，typeId 取分类接口的 type[].typeId 并转成字符串。每页最多 80 条。',
    'viewed_products':'该商家的浏览记录。没有记录时返回空数组。',
    'merchant_search':'不传关键词查看默认列表。搜索结果中的 uid 可查店铺和评价。',
    'rank_merchants':'source 选择榜单类型；默认 8。分类和人群筛选为可选项。',
    'base_user_info':'用户基础名片，只展示昵称、头像、注册提示等基础字段。',
    'store_reviews':'按商家查询评价。type=0 全部、1 有图、2 好评。不要与评价排行的 type 混用。',
    'appraise_list':'跨店评价排行。type=0 最新，1 总榜。sellerUid 可查询商家。',
    'appraise_preview':'店铺评分摘要。好评率为比例，模拟数据 0.98 表示 98%。',
    'complaints':'当前会话的售后记录，不是任意商家的投诉查询。仅有空数组样本，非空条目结构未确认。',
    'order_notices':'订单通知。仅有空数组样本，非空条目结构未确认。',
    'system_notices':'取最新一条用 page=0、size=1；消息列表默认每页 30 条。',
    'sticky':'推广图片位，不是商品流。商品流请使用 products。',
    'now_city':'读取当前市场所在城市，示例只保留城市标识、名称与编码。',
    'all_types':'先取分类和人群，再选择筛选项。只使用已确认的标识类型，不要把显示名当作 ID。',
    'category_search':'首页分类快捷入口；search 可用作搜索关键词。',
    'hot_brands':'按类型 ID 分组。遍历对象的键，每个值都是品牌数组。',
    'merchants_by_type':'商家分类入口列表，不是单个商家的详情。',
    'hot_keywords':'热词数组。name 可直接用作关键词。', 'keyword_suggest':'输入部分关键词获取联想词；无命中返回空数组。',
    'ads_keyword':'首页搜索框轮播提示，返回字符串数组。', 'unread_count':'读取订单消息未读数，0 是正常结果。',
    'carousel':'首页轮播播报，不是商品列表。', 'follow_list':'按页签读取关注列表；提供关键词后使用全部页签。',
    'followed_merchants':'旧版关注列表，不支持翻页；新接入优先使用 following。',
}
SOURCE = {'keyword':'用户输入，亦可取热词 name 或联想词。', 'typeId':'取 categories 的 type[].typeId。',
          'crow':'取 categories 的 crowd[].id 并转为字符串。', 'crowdId':'人群，取 categories 的 crowd[].id。',
          'serviceId':'服务筛选的数字 ID，不可直接传 service[] 的非数字字符串。', 'bTypeId':'大分类数字 ID，见 categories 的 type[].typeId。',
          'sTypeId':'子分类数字 ID，须与所选大分类匹配。', 'brand':'品牌，见 categories 的 brand[].id。',
          'attrName':'属性序号对应选项文本，如 {"1":["黑色"]}，序号 1–99。'}
LABELS = dict(id='记录标识', uid='商家或用户标识', code='货号', title='标题', price='显示价格（元），为空或非正时不展示',
    holder='发布商家 uid',parentId='发布者关联标识，可空',sellerUid='被评价商家 uid',description='正文或说明',pictureNum='图片数量',
    result='主要结果',superShow='顶部推荐位',attr='筛选项',goodsDOS='货源列表',searchKey='搜索词列表',name='名称',score='热度分值（字符串）',
    archies='商家资料',product='商品主体',storeAppraise='评价预览',views='浏览量',userLabel='商家标签',image='推广图地址',
    count='未读条数',iconUrl='头像地址',nickName='显示昵称',goodsSpec='规格列表',goodsCode='所属货号',specName='规格名称',
    specGoodsPrice='规格售价（元）',specGoodsStorage='规格库存',specSaleNum='规格销量',total='总记录数',monthSaleCount='月售数量',
    list='最近购买记录',nick_name='买家展示名',specInfo='成交规格',createTime='创建时间（毫秒时间戳）',overallScoreRate='好评比例',
    qualityScoreAvg='质量平均分',allNum='评价总数',categoryId='分类标识',categoryName='分类名称',desc='消息摘要',type='分类列表',
    crowd='适用人群',service='服务选项',term='售后期限',brand='品牌列表',pics='商品媒体',picList='图片地址数组，首张为封面',
    pictureCount='商品图片数',createdTime='创建时间（毫秒时间戳）',address='地区',marketName='市场名称',remark='商家简介',
    floor='楼层',houseNumber='档口号',pictureUrlList='评价图片地址',overallScore='综合评分',qualityScore='质量评分',serviceScore='服务评分',
    shipScore='发货评分',typeId='分类 ID',typeName='分类名称',parts='子分组',partsId='分组 ID',partsName='分组名称',
    label_name='标签名',label_id='标签标识',search='建议搜索词',productName='商品名',picUrl='图片地址',createMessage='注册时间提示',
    orderPrice='播报订单金额',shipScoreAvg='平均发货评分',serviceScoreAvg='平均服务评分',storeAppraiseStatistics='评分汇总',hasCollect='收藏标记',
    ok='操作是否成功',endpoint='业务操作名',cached='是否命中缓存',ms='数据处理耗时（毫秒）',http_ms='服务处理总耗时（毫秒）',
    decrypt='数据解析方式',quota='请求计数与额度',used='累计使用量',remaining='剩余额度，离线为空',budget='预算，离线为空',
    masked_contact='是否执行联系方式遮罩',contact_mode='联系方式显示策略，离线为空',data='业务结果',error='失败原因',stopped='是否已停止')


def describe(schemas):
    def walk(node):
        for key, prop in node.get('properties',{}).items():
            # Scalar schema templates are shared. Never label a sibling through an alias.
            prop = node['properties'][key] = dict(prop)
            if '$ref' not in prop and key in LABELS:
                prop.setdefault('description', LABELS[key])
            walk(prop)
        for key in ('items', 'additionalProperties'):
            if isinstance(node.get(key),dict):
                walk(node[key])
    for name, node in schemas.items():
        if name.startswith('Result') or name in ['Product','Merchant','Feed','Review','Quota','Spec','CallError']:
            walk(node)


def response_rows(schemas, shape, name):
    def walk(node, path):
        if '$ref' in node:
            node = schemas[node['$ref'].split('/')[-1]]
        kind = node.get('type', '未知') + (' 或 null' if node.get('nullable') else '')
        k = path.split('.')[-1]
        label = node.get('description') or LABELS.get(k, '')
        if path == 'data':
            label = {'keyword_suggest':'联想词列表','ads_keyword':'轮播提示词','hot_brands':'按类型 ID 分组的品牌'}.get(name, '业务结果')
        if k=='code' and name=='now_city': label='城市编码'
        if path.endswith('[]'): label='列表元素'
        if k=='{类型ID}': label='该类型下的品牌列表'
        if k=='uid' and name=='carousel': label='播报关联用户标识'
        yield f'| `{path}` | {kind} | {label} |'
        if node.get('items'):
            yield from walk(node['items'], path+'[]')
        if isinstance(node.get('additionalProperties'),dict):
            yield from walk(node['additionalProperties'], path+'.{类型ID}')
        for key, child in node.get('properties',{}).items():
            yield from walk(child, path+'.'+key)
    return '\n'.join(['| 返回字段 | 类型 | 中文说明 |','|---|---|---|',*walk(shape,'data')])


def samples(url):
    return {'cURL':f"curl --noproxy '*' -sS --max-time 10 -H 'X-GXHY-Mode: offline' '{url}'",
            'Python':f'''import json, http.client
from urllib.parse import urlsplit
u = urlsplit('{url}')
c = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
try:
    c.request('GET', u.path + ('?' + u.query if u.query else ''),
              headers={{'X-GXHY-Mode': 'offline'}})
    r = c.getresponse()
    out = json.loads(r.read())
    if r.status != 200 or not out.get('ok'):
        raise RuntimeError(out.get('error', r.status))
    print(out['data'])
finally:
    c.close()''',
            'JavaScript':f'''(async () => {{
  const r = await fetch('{url}', {{
    headers: {{'X-GXHY-Mode': 'offline'}}, signal: AbortSignal.timeout(10000)
  }});
  const out = await r.json();
  if (!r.ok || !out.ok) throw new Error(out.error || r.status);
  console.log(out.data);
}})();'''}


def parameters(name, body):
    result = []
    path_key = api.path_key(name)
    for k, prop in body['properties'].items():
        if k == 'endpoint': continue
        is_path = k in ('pid','goods','uid')
        key = path_key if is_path else k
        desc = prop.get('description','')
        if k in SOURCE: desc = SOURCE[k]
        example = body['example'].get(k)
        schema = {a:b for a,b in prop.items() if a!='description'}
        if k in api.FILTERS:
            schema = {'type':'string'}
            desc += ' 传 JSON 对象（至多 30 键）。' if k=='attrName' else ' 传 JSON 数组，1–20 项。'
        entry = dict(name=key, **{'in':'path' if is_path else 'query'}, required=k in body['required'],
                     schema=schema, description=desc)
        if example is not None: entry['example']=example
        result.append(entry)
    return sorted(result, key=lambda x:x['in']!='path')


def example_url(path, params):
    query={}
    for p in params:
        if 'example' not in p: continue
        if p['in']=='path': path=path.replace('{'+p['name']+'}',p['example'])
        else: query[p['name']]=p['example']
    return BASE+path+('?' + urlencode(query) if query else '')


def add_v1(doc, groups):
    schemas = doc['components']['schemas']
    describe(schemas)
    old = doc['paths']
    call = old['/api/call']['post']
    examples = call['responses']['200']['content']['application/json']['examples']
    call['tags'] = ['兼容入口']
    paths={}
    for group,names in groups.items():
        for name in names:
            path = api.PREFIX+api.ROUTES[name]
            request_ref = schemas['CallRequest']['discriminator']['mapping'][name]
            result_ref = schemas['CallSuccess']['discriminator']['mapping'][name]
            body = schemas[request_ref.split('/')[-1]]
            shape = schemas[result_ref.split('/')[-1]]['properties']['data']
            params=parameters(name, body)
            codes=samples(example_url(path,params))
            desc = NOTES[name]+'\n\n'+response_rows(schemas,shape,name)+'\n\n**调用示例** · 默认离线端口 8788，JavaScript 使用 Node.js 18+。'
            for lang,code in codes.items():
                desc += f'\n\n**{lang}**\n\n```{dict(cURL="bash",Python="python",JavaScript="javascript")[lang]}\n{code}\n```'
            payload={'schema':{'$ref':result_ref},'example':examples[name]['value']}
            responses={'200':dict(description='业务成功，读取 data。示例为模拟数据。',content={'application/json':payload})}
            for status,reason in [('400','检查参数类型、范围、重复键和筛选 JSON。'),('403','确认使用本机离线实例，不要重试真实服务。'),('404','检查路径、版本及标识，模拟包只含示例记录。'),('409','检查状态，服务已停止或额度不足时不要自动重试。'),('500','保留操作名和状态码，交给维护者排查。')]:
                responses[status]=dict(description=reason,content={'application/json':{'schema':{'$ref':'#/components/schemas/CallError'},'example':{'ok':False,'error':reason}}})
            paths[path]={'get':dict(tags=[group],operationId=name,summary=body['title'],description=desc,
                parameters=params,responses=responses,**{'x-codeSamples':[dict(lang=k,source=v) for k,v in codes.items()]})}
    assert len(paths)==len(api.ROUTES)==len(examples) and set(NOTES)==set(examples)
    doc['paths']={**paths,**old}
    doc['tags']=[dict(name=k) for k in [*groups,'服务','兼容入口']]
    doc['servers']=[{'url':BASE,'description':'本机离线开发服务；更换端口时请同步修改客户端地址'}]
    doc['info'].update(version='1.1.0',description='**33 个独立 GET 操作** · 首次接入：先查 `/api/status`，确认 `mode=offline`，再试 `GET /api/v1/products?size=1`。\n\n'
        '取 `data.result[0].code` 查详情和规格，取 `id` 查推荐，取 `holder` 查店铺。查看每项的字段表和三种语言示例。\n\n'
        '只监听本机，无需令牌，不开放跨域。示例均为模拟数据，字段表列出约定字段，其他扩展字段不保证存在。旧版 POST 入口保留。')
    return doc


def demo_contract(doc):
    # The portable server deliberately has no app adapter, credentials or upstream transport.
    paths = {k:v for k,v in doc['paths'].items() if k.startswith(api.PREFIX)}
    props = dict(mode={'type':'string','enum':['offline']},live={'type':'boolean','enum':[False]},demo={'type':'boolean'},used={'type':'integer'},stopped={'type':'string','nullable':True})
    paths['/api/status']={'get':dict(operationId='getStatus',tags=['服务'],summary='查看离线状态',responses={'200':dict(description='demo=true 表示固定示例。',content={'application/json':{'schema':dict(type='object',properties=props)}})})}
    schemas={k:v for k,v in doc['components']['schemas'].items() if k.startswith('Result') or k in ('Product','Review','Merchant','Feed','Spec','CallError','Quota')}
    info=dict(doc['info'],description=doc['info']['description'].replace('旧版 POST 入口保留。','此包只提供固定示例；参数校验不代表分页、筛选或排序实际生效。'))
    return dict(doc,paths=paths,info=info,tags=doc['tags'][:-1],components={'schemas':schemas})
