/* 共享货源 Web — 入口：顶部导航、运行状态徽标、hash 路由。
 * 页面模块放在 js/pages/<mod>.js，导出 async (view, query, ctx) => void。
 * ctx.alive()：用户已经跳走后为 false，异步请求回来先判断它再渲染；
 * ctx.onCleanup(fn)：离开页面时执行（取消监听、停掉无限滚动等）；ctx.reload()：重渲染当前页。 */
import { loadStatus, onStatus, getStatus, call, current, href, html, mount, $, $$, toast, API_NOT_CONNECTED, errorBox } from './core.js';
import { icon } from './icons.js';

// 顶部页签顺序照 App：商户 / 找货 / 榜单 / 关注 / 消息（§4.1）
const TABS = [['shop', '商户'], ['find', '找货'], ['rank', '榜单'], ['follow', '关注'], ['chat', '消息']];

// 路由名 → 页面模块、导出函数、所属页签、标题
const ROUTES = {
  find:     { mod: 'find',   tab: 'find',   title: '找货' },
  shop:     { mod: 'shop',   tab: 'shop',   title: '商户' },
  rank:     { mod: 'rank',   tab: 'rank',   title: '榜单' },
  follow:   { mod: 'follow', tab: 'follow', title: '关注' },
  chat:     { mod: 'misc',   fn: 'chat',    tab: 'chat', title: '消息' },
  notices:  { mod: 'misc',   fn: 'notices', tab: 'chat', title: '系统消息' },
  order_notices: { mod: 'misc', fn: 'orderNotices', tab: 'chat', title: '订单通知' },
  me:       { mod: 'misc',   fn: 'me',      title: '我的' },
  search:   { mod: 'search', fn: 'search',  title: '搜索' },
  results:  { mod: 'search', fn: 'results', title: '搜索结果' },
  msearch:  { mod: 'search', fn: 'merchantSearch', title: '商家搜索' },
  detail:   { mod: 'detail', title: '商品详情' },
  store:    { mod: 'store',  fn: 'store',   title: '商家主页' },
  store_label: { mod: 'store', fn: 'storeLabel', title: '店铺分类' },
  reviews:  { mod: 'store',  fn: 'reviews', title: '商家评价' },
  appraise: { mod: 'store',  fn: 'appraiseRank', title: '评价榜单' },
};

const topbar = $('#topbar');
let view = $('#view');
let activeTab = '';
let unread = 0;

// ───────── 顶部导航 ─────────
function renderTopbar() {
  mount(topbar, html`<div class="wrap">
    <a class="brand" href="${href('find')}" aria-label="共享货源 · 找货"><span class="brand-mark">共</span><span class="brand-name">共享货源</span></a>
    <nav class="tabs" aria-label="主导航">${TABS.map(([k, t]) => html`<a class="tab ${k === activeTab ? 'on' : ''}" href="${href(k)}" aria-current="${k === activeTab ? 'page' : 'false'}">${t}${
      k === 'chat' && unread > 0 ? html`<span class="dot" aria-label="${unread} 条未读">${unread > 99 ? '99+' : unread}</span>` : ''
    }</a>`)}</nav>
    <span class="mode-pill" id="modePill" role="status"><span class="txt"></span></span>
    <a class="me-btn" href="${href('me')}" aria-label="我的">${icon('user')}</a>
  </div>`);
  paintMode(getStatus());
  $('.tab.on', topbar)?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
}

// 右上角运行状态：离线 / 实时数据剩余 / 已停（§2.1 建议）
function paintMode(s) {
  const el = $('#modePill');
  if (!el) return;
  let cls = 'mode-pill', text = '连接中…', title = '';
  if (s?.mode === 'unreachable') {
    cls += ' stopped'; text = '服务未连接'; title = '连不上本地服务，请在项目根目录运行 scripts/web_server.py';
  } else if (s?.stopped) {
    cls += ' stopped'; text = '已停止'; title = `服务已按停止条件停下：${s.stopped}。重启服务之后才会恢复。`;
  } else if (s?.live) {
    cls += ' live';
    const remaining = Number(s.remaining);
    text = Number.isFinite(remaining) && remaining > 0 ? `实时数据 · 剩余 ${remaining} 条` : '实时数据 · 暂无剩余';
    title = `本次已发 ${s.used ?? 0} 条；当天 ${s.day_used ?? '—'} / ${s.day_cap ?? '—'}`;
  } else if (s) {
    cls += ' offline'; text = '离线 · 假数据';
    title = '离线模式：数据来自 web/fixtures/data.json（合成数据），不向外发请求';
  }
  el.className = cls;
  el.title = title;
  el.setAttribute('aria-label', title || text);
  $('.txt', el).textContent = text;
}

const notFound = text => html`<div class="state"><div class="state-art" aria-hidden="true"></div><p>${text}</p>
  <a class="btn btn-ghost btn-sm" href="${href('find')}">回到找货</a></div>`;

// ───────── 路由 ─────────
const scrollPos = new Map();   // 只在内存里，返回上一页时恢复滚动位置
let seq = 0;
let cleanups = [];
let lastKey = '';
let freshNav = false;          // 点链接进来的新页面滚到顶；浏览器后退则恢复

// 仅在内存保留最近的详情访问；history.state 只放随机键，不写入商品数据。
const detailVisits = new Map();
let activeDetail = null;
function detailVisit(key) {
  let id = history.state?.gxhyDetail;
  let visit = detailVisits.get(id);
  if (freshNav || visit?.key !== key) {
    id = crypto.getRandomValues(new Uint32Array(3)).join('-');
    history.replaceState({ ...history.state, gxhyDetail: id }, '');
    visit = { key, cache: new Map(), y: 0 };
  }
  detailVisits.delete(id);
  detailVisits.set(id, visit);
  if (detailVisits.size > 20) detailVisits.delete(detailVisits.keys().next().value);
  return visit;
}

async function route() {
  if (activeDetail) activeDetail.y = window.scrollY;
  else if (lastKey) scrollPos.set(lastKey, window.scrollY);
  const key = location.hash || '#/find';
  const { name, query } = current();
  activeDetail = name === 'detail' ? detailVisit(key) : null;
  const restore = activeDetail ? activeDetail.y : (freshNav ? 0 : scrollPos.get(key) || 0);
  const wasFresh = freshNav;
  lastKey = key;
  freshNav = false;

  const my = ++seq;
  cleanups.splice(0).forEach(f => { try { f(); } catch { /* 清理失败不影响下一页 */ } });
  $$('.mask.show').forEach(m => m.remove());
  // 每页换一个新的 #view：页面挂在 view 上的事件监听随旧节点一起丢掉，不会跨页累积
  const fresh = view.cloneNode(false);
  view.replaceWith(fresh);
  view = fresh;

  const r = ROUTES[name];
  activeTab = r?.tab || '';
  document.body.className = `route-${r ? name : 'missing'}`;
  document.title = `${r ? r.title : '页面不存在'} · 共享货源`;
  renderTopbar();
  window.scrollTo(0, 0);

  if (!r) { mount(view, notFound('没有这个页面')); return; }
  mount(view, html`<div class="route-loading" aria-busy="true"><div class="sk"></div><div class="sk"></div><div class="sk short"></div></div>`);

  let mod;
  const modUrl = `./pages/${r.mod}.js`;
  try {
    mod = await import(modUrl);
  } catch (err) {
    if (my !== seq) return;
    // 只有文件不存在才当成「还在制作中」；语法错误、导入名不匹配（比如改了 core.js 但页面没刷新）要显示出来
    let missing = false;
    try { missing = (await fetch(new URL(modUrl, import.meta.url), { method: 'HEAD' })).status === 404; } catch { /* 连不上就按出错处理 */ }
    if (my !== seq) return;
    if (missing) { mount(view, notFound(`「${r.title}」页还在制作中`)); return; }
    console.error(`[route] 加载 ${modUrl} 失败`, err);
    mount(view, html`<div class="state state-error"><p>「${r.title}」页加载失败：${err?.message || err}</p>
      <p class="state-sub">如果刚改过脚本，请刷新整个页面（浏览器会缓存已加载的模块）。</p>
      <button class="btn btn-ghost" onclick="location.reload()">刷新页面</button></div>`);
    return;
  }
  if (my !== seq) return;
  const fn = mod[r.fn || 'render'];
  if (typeof fn !== 'function') { mount(view, notFound(`「${r.title}」页还在制作中`)); return; }

  const ctx = { query, visit: activeDetail, alive: () => my === seq, onCleanup: f => cleanups.push(f), reload: route };
  try {
    await fn(view, query, ctx);
  } catch (err) {
    if (ctx.alive()) mount(view, errorBox(err, 'route'));
    return;
  }
  if (!ctx.alive()) return;
  if (restore) requestAnimationFrame(() => { if (ctx.alive()) window.scrollTo(0, restore); });
  if (wasFresh) view.focus({ preventScroll: true });
}

// ───────── 全局事件 ─────────
document.addEventListener('click', e => {
  const t = e.target instanceof Element ? e.target : null;
  if (!t) return;
  // 有些操作嵌在商家链接内，先拦截，避免触发跳转或改变返回位置。
  if (t.closest('[data-login]')) {
    e.preventDefault();
    toast(API_NOT_CONNECTED);
    return;
  }
  const link = t.closest('a[href^="#/"]');
  if (link && !e.defaultPrevented && !e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey && !e.button && !link.target) {
    if (link.hash !== location.hash) freshNav = true;
    else if (activeDetail) {
      // 推荐里可能出现当前商品；同一 hash 不会触发 hashchange。
      e.preventDefault();
      freshNav = true;
      route();
      return;
    }
  }

  const tip = t.closest('[data-toast]');
  if (tip) { e.preventDefault(); toast(tip.dataset.toast); return; }
  if (t.closest('[data-retry="route"]')) { e.preventDefault(); route(); return; }
  const back = t.closest('[data-back]');
  if (back) {
    e.preventDefault();
    if (history.length > 1) history.back(); else location.hash = href('find');
  }
});

document.addEventListener('keydown', e => {
  if (e.key !== 'Escape') return;
  const m = $$('.mask.show').pop();
  if (m) { m.classList.remove('show'); m.dispatchEvent(new CustomEvent('close')); }
});

// ───────── 启动 ─────────
history.scrollRestoration = 'manual';
window.addEventListener('hashchange', route);
onStatus(paintMode);
renderTopbar();
await loadStatus();   // 先拿到运行模式，call() 才知道要不要排队
route();
call('unread_count')
  .then(d => { unread = Number(d?.count) || 0; if (unread) renderTopbar(); })
  .catch(() => { /* 红点拿不到不影响页面 */ });
