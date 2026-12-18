# web/ — 共享货源 App 的 Web 界面放这里

页面只跟本地接口服务说话（`/api/...`），**不要直接连 App 的后端**。界面由 Claude 或其他人来写；接口这一侧已经备好。

## 启动（在项目根目录 `projects/gongxianghuoyuan_3_4_8/`）

```bash
python -I -X utf8 scripts/web_server.py            # 离线模式，http://127.0.0.1:8787，托管本目录
```

离线模式用的是假数据，一条请求都不会发到外面。做界面全程用它；**真发要用户本人批准**，做界面用不到。

## 目录里有什么

| 路径 | 说明 |
|---|---|
| `index.html`、`css/`、`js/`…… | 页面文件（入口 `index.html`），由你来写。没有 `index.html` 时访问根路径会看到一行提示 |
| `fixtures/data.json` | 离线假数据（`scripts/web_fixtures.py` 生成的，不要手改） |
| `../docs/web_frontend.md` | **先读这个**：怎么调接口、每个接口的参数和返回、App 每个页面用哪些字段、样式和文案 |

接口最小示例：

```js
const out = await (await fetch('/api/call', {
  method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ endpoint: 'timeline' }),
})).json();
if (out.ok) render(out.data.result);   // 否则看 out.error
```


## 真实服务文档（自用）

- [真实调用指南](../docs/API_LIVE.md) · [真实 OpenAPI](../docs/openapi-live.json)。当前本机入口 `http://127.0.0.1:8787/docs`。页面按 `/api/status` 选择文档，真实模式还会检查 `/api/catalog`，识别失败时不展示其他模式的文档。
- 真实模式按 33 项业务分别展示，只读，不发业务请求。导入工具请使用 `/openapi-live.json`；静态 `/openapi.json` 为离线开发版。当前真实进程的页面用 `POST /api/call`，不是 33 条独立 GET。
- 历史标记由 `scripts/live_reference.py` 保存已核对的操作名，不读取账号或回包。新增操作时先核实证据，再更新分组和标记。

## 商品详情刷新与返回

- 新点击商品时按货号查详情，成功后自动查最近购买及推荐。推荐只用详情里的 `product.id`；缺少 ID 不发推荐，空列表或失败隐藏整个推荐区。点击封面查看大图，点击推荐卡片正文进入详情。
- 规格在本次访问第一次打开弹层时加载，失败可手动重试。同次访问再开弹层不重复取数。新进入商品时重新加载。商家卡沿用详情中的 `archies`，不多发店铺请求。
- 返回/前进只复用对应历史记录在内存中的数据和位置，最多保留最近 20 次详情访问；关闭标签、整页重载或记录被淘汰后需重取。浏览器历史中只写入随机键，不存响应正文。
- 新后端对 `product_detail`、`recent_sales`、`product_recommend`、`goods_spec` 不读写 TTL 缓存。其余接口仍遵循 `--cache`。旧 Python 进程需要重启才生效。新开详情通常消耗 3 次读取，首次打开规格再加 1 次，首次建立会话另计。
- 本地离线验证：`python -B -I -X utf8 scripts/web_server.py selftest` 和 `node scripts/check_detail.cjs`。后者需本机 Chrome 和 `downloads/gxhy_openapi_tools` 下的 `playwright-core`，全部请求由测试拦截，不访问真实服务。

## 开发者接入与离线调试

- [快速接入指南](../docs/API_INTEGRATION.md) · [可分享的离线开发包](../docs/gxhy-developer.zip) · [OpenAPI](../docs/openapi.json)
- 在项目目录运行 `python -I -X utf8 scripts/web_server.py --port 8788`，打开 `http://127.0.0.1:8788/docs`。独立 `GET /api/v1/...` 和原来的 `POST /api/call` 共用业务逻辑；旧进程不会热加载新路由。Swagger 仅在本机离线实例开放 GET 调试。
- 重新生成：`python -B -I -X utf8 scripts/generate_openapi.py --html`。回归：`python -B -I -X utf8 scripts/check_openapi.py`。构建依赖在仓库 `downloads/gxhy_openapi_tools/`，接收者只需 Python 标准库。
- 分享时仅发送 `gxhy-developer.zip`。它只提供 33 个独立 GET 操作的模拟示例与状态检查；不含项目内部资料、旧调用入口或上游传输代码。
