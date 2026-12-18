/* 共享货源 Web — 公共模块：接口、状态、格式化、HTML、路由、小组件。
 * 约定见 docs/web_frontend.md：只调本地服务 /api/call，不直接连 App 后端；
 * 接口返回只放内存，不写 localStorage（§7.4）。搜索历史只存用户自己输入的词。 */

// ───────────────────────── 接口 ─────────────────────────
export class ApiError extends Error {
  constructor(message, code = 0, stopped = false) {
    super(message);
    this.code = code;
    this.stopped = !!stopped;
  }
}

let status = null;
const statusListeners = new Set();
const memo = new Map();          // 同一次打开页面内的请求去重
let liveQueue = Promise.resolve(); // 真发模式串行排队（§7.3）

async function rawCall(endpoint, params) {
  let res;
  try {
    res = await fetch('/api/call', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ endpoint, ...params }),
    });
  } catch {
    throw new ApiError('连不上本地服务，请确认 scripts/web_server.py 正在运行');
  }
  let out;
  try { out = await res.json(); } catch { throw new ApiError(`本地服务返回了非 JSON（HTTP ${res.status}）`, res.status); }
  if (out.quota) updateStatus({ used: out.quota.used, remaining: out.quota.remaining, day_used: out.quota.day_used });
  if (!out.ok) {
    if (out.stopped) updateStatus({ stopped: out.error || 'stopped' });
    throw new ApiError(out.error || `HTTP ${res.status}`, res.status, out.stopped);
  }
  return out.data;
}

/** 调一个接口，返回后端回包里的 data。cache 可限定在一次页面访问内；fresh=true 强制刷新。 */
export function call(endpoint, params = {}, { fresh = false, cache = memo } = {}) {
  const key = endpoint + '|' + JSON.stringify(params);
  if (!fresh && cache.has(key)) return cache.get(key);
  const run = () => rawCall(endpoint, params);
  const p = status?.live ? (liveQueue = liveQueue.then(run, run)) : run();
  cache.set(key, p);
  p.catch(() => { if (cache.get(key) === p) cache.delete(key); });
  return p;
}

export async function loadStatus() {
  try {
    const res = await fetch('/api/status');
    status = await res.json();
  } catch {
    status = { mode: 'unreachable', live: false, profile: { binding: false } };
  }
  statusListeners.forEach(f => f(status));
  return status;
}

function updateStatus(patch) {
  if (!status) return;
  status = { ...status, ...patch };
  statusListeners.forEach(f => f(status));
}

export const getStatus = () => status;
export function onStatus(fn) { statusListeners.add(fn); if (status) fn(status); }
export const API_NOT_CONNECTED = '接口未接入';
export const isGuest = () => !status?.profile?.binding;

// ───────────────────────── 格式化（§6） ─────────────────────────
/** App 的 doubleToString：无千分位、去掉末尾 0；空或 ≤0 返回 ''。 */
export function price(p) {
  if (p === null || p === undefined || p === '') return '';
  const n = Number(p);
  return Number.isFinite(n) && n > 0 ? n.toString() : '';
}

export const views = v => (Number(v) > 0 ? `${Number(v)}人看过` : '');

const pad = n => String(n).padStart(2, '0');
export function fullTime(ms) {
  if (!ms) return '';
  const d = new Date(Number(ms));
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
export function cnDate(ms) {
  if (!ms) return '';
  const d = new Date(Number(ms));
  return `${d.getFullYear()}年${pad(d.getMonth() + 1)}月${pad(d.getDate())}日`;
}
/** 秒数 → 「N 天前」…（carousel.timeDiff 规则，§5.5） */
export function agoBySeconds(sec) {
  const s = Math.max(0, Number(sec) || 0);
  if (s >= 86400) return `${Math.floor(s / 86400)} 天前`;
  if (s >= 3600) return `${Math.floor(s / 3600)} 小时前`;
  if (s >= 60) return `${Math.floor(s / 60)} 分钟前`;
  return '1 分钟内';
}
export const ago = ms => (ms ? agoBySeconds((Date.now() - Number(ms)) / 1000) : '');

/** App 的 CommonUtils.getListShowTime：今天 → HH:mm；昨天 →「昨天」；今年 → M月d日；更早 → yyyy年M月d日。
 *  10 位以内的时间戳按秒算（App 的 convertToMilli）。消息页「官方通知」「订单通知」和系统消息列表用。 */
export function listTime(ms) {
  if (!ms) return '';
  const n = Number(ms);
  const t = n <= 9999999999 ? n * 1000 : n;
  const d = new Date(t), today = new Date();
  const midnight = x => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const days = Math.round((midnight(today) - midnight(d)) / 86400000);
  if (days === 0) return `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  if (days === 1) return '昨天';
  return d.getFullYear() === today.getFullYear() ? `${d.getMonth() + 1}月${d.getDate()}日` : `${d.getFullYear()}年${d.getMonth() + 1}月${d.getDate()}日`;
}

/** 商家显示名：已关注且有备注用备注，否则昵称（§4.4）。只看 isAttention——attention 是关注数，不代表当前用户关注了 */
export function merchantName(m) {
  if (!m) return '';
  const followed = Number(m.isAttention) > 0;
  return followed && m.marketAttentionRemark ? m.marketAttentionRemark : (m.nickName || '');
}

/** 商家的联系方式：有什么给什么。返回 [[标签, 值], …]，没留的项不出现。 */
export function contacts(m) {
  const first = (...vs) => vs.find(v => v !== null && v !== undefined && String(v).trim() !== '');
  return [
    ['微信', first(m?.wxNumber, m?.weChatNo, m?.wsWx, m?.wsWxNumber)],
    ['手机', first(m?.phone, m?.mobilePhone)],
    ['QQ', first(m?.qqNumber)],
  ].filter(([, v]) => v !== undefined).map(([k, v]) => [k, String(v).trim()]);
}

/** 商家行里的联系方式一行（微信号、手机号）；什么都没留就不占位 */
export const contactLine = m => {
  const c = contacts(m).filter(([k]) => k !== 'QQ');
  return c.length ? html`<div class="muted clamp-1 contact-line">${c.map(([k, v]) => `${k} ${v}`).join(' · ')}</div>` : '';
};

/** 买家名打码（BuyListAdapter.desensitize）：空 →「*」；一个字 →「字*」；否则首字 + * + 末字 */
export function maskName(name) {
  const s = [...String(name || '')];
  if (!s.length) return '*';
  return s[0] + '*' + (s.length > 1 ? s[s.length - 1] : '');
}

/** 货源封面：picList[0]，没有用 videoThumb[0] */
export const cover = p => p?.pics?.picList?.[0] || p?.pics?.videoThumb?.[0] || '';
export const isVideo = p => Number(p?.mediaType) === 1;
export const freeShip = p => String(p?.freeShip) === '1';

/** 只放行 http(s) 和站内路径，防止接口数据把奇怪的协议塞进 src/href */
export function safeUrl(u) {
  if (!u) return '';
  const s = String(u).trim();
  if (s.startsWith('/') && !s.startsWith('//')) return s;
  return /^https?:\/\//i.test(s) ? s : '';
}

// ───────────────────────── HTML ─────────────────────────
const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
export const esc = v => (v === null || v === undefined ? '' : String(v).replace(/[&<>"']/g, c => ESC[c]));

class Raw { constructor(s) { this.s = s; } toString() { return this.s; } }
export const raw = s => new Raw(String(s));

function flat(v) {
  if (v === null || v === undefined || v === false) return '';
  if (v instanceof Raw) return v.s;
  if (Array.isArray(v)) return v.map(flat).join('');
  return esc(v);
}

/** 标签模板：插值默认转义；数组会拼接；用 raw() 或嵌套 html`` 放可信片段 */
export function html(strings, ...vals) {
  let out = strings[0];
  for (let i = 0; i < vals.length; i++) out += flat(vals[i]) + strings[i + 1];
  return new Raw(out);
}

export function mount(el, content) { el.innerHTML = flat(content); return el; }
export function append(el, content) { el.insertAdjacentHTML('beforeend', flat(content)); return el; }

/** 把文本拆成行：真实的换行符和字面的「\\n」「\\r\\n」都算换行。有些描述发布时被多转义了一层，存成了字面的反斜杠加 n
 *  （App 自己在店铺管理列表、访客页等处也是这么替换的）。每行去掉首尾空白，空行不要。 */
export function textLines(v) {
  return String(v ?? '').replace(/\\r\\n|\\n|\\r/g, '\n').split(/\r\n|\n|\r/).map(s => s.trim()).filter(Boolean);
}
/** 多行文本：各行之间换行（App 的 TextView 遇到换行符就换行）。max 限定最多取前几行，0 表示全部 */
export const multiline = (v, max = 0) => {
  const ls = textLines(v);
  return raw((max ? ls.slice(0, max) : ls).map(esc).join('<br>'));
};
/** 单行文本：换行换成空格，给只显示一行的位置用 */
export const oneLine = v => textLines(v).join(' ');
export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

/** 图片：懒加载 + 失败时换成淡色底 */
export function img(src, alt = '', cls = '') {
  const u = safeUrl(src);
  return u
    ? html`<img class="${cls}" src="${u}" alt="${alt}" loading="lazy" decoding="async" onerror="this.classList.add('img-broken');this.removeAttribute('src')">`
    : html`<span class="${cls} img-broken" role="img" aria-label="${alt}"></span>`;
}

// ───────────────────────── 路由（hash） ─────────────────────────
/** 当前路由：#/detail?code=xxx → { name:'detail', query:{code:'xxx'} } */
export function current() {
  const h = location.hash.replace(/^#\/?/, '') || 'find';
  const [path, qs = ''] = h.split('?');
  return { name: path.split('/')[0] || 'find', query: Object.fromEntries(new URLSearchParams(qs)) };
}
export function href(name, query = {}) {
  const q = new URLSearchParams(Object.entries(query).filter(([, v]) => v !== undefined && v !== null && v !== ''));
  const qs = q.toString();
  return `#/${name}${qs ? '?' + qs : ''}`;
}
export const go = (name, query) => { location.hash = href(name, query); };

// ───────────────────────── 小组件 ─────────────────────────
let toastTimer = 0;
export function toast(msg, ms = 2200) {
  let el = $('#toast');
  if (!el) { el = document.createElement('div'); el.id = 'toast'; el.setAttribute('role', 'status'); document.body.appendChild(el); }
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), ms);
}

/** 游客态拦截：App 里 isBinding() 把关的入口统一走这里，不调写接口（§7.5） */
export function requireLogin() {
  if (!isGuest()) return true;
  toast(API_NOT_CONNECTED);
  return false;
}

export const empty = (text = '暂无数据') =>
  html`<div class="state state-empty"><div class="state-art" aria-hidden="true"></div><p>${text}</p></div>`;

export function errorBox(err, retryId = '') {
  const msg = err instanceof Error ? err.message : String(err);
  const stopped = err?.stopped ? html`<p class="state-sub">服务已按停止条件停下，重启服务之后才会恢复。</p>` : '';
  return html`<div class="state state-error"><p>加载失败：${msg}</p>${stopped}${retryId ? html`<button class="btn btn-ghost" data-retry="${retryId}">重试</button>` : ''}</div>`;
}

/** 骨架卡片 */
export const skeletonCards = (n = 6) =>
  Array.from({ length: n }, () => html`<div class="card skeleton"><div class="sk-img"></div><div class="sk-line"></div><div class="sk-line short"></div></div>`);

/**
 * 无限滚动。loadMore() 返回 true 表示还有更多。
 * 每次加载完重新 observe，哨兵仍在视口内时会立即再触发。返回停止函数。
 */
export function infinite(sentinel, loadMore, margin = 600) {
  let busy = false, done = false;
  const io = new IntersectionObserver(async entries => {
    if (!entries.some(e => e.isIntersecting) || busy || done) return;
    busy = true;
    let hasMore = false;
    try { hasMore = await loadMore(); } catch { /* 请求失败时停止观察 */ }
    if (done) return; // 等待期间已离开页面或切换分类
    busy = false;
    done = !hasMore;
    if (done) {
      io.disconnect();
      if (!sentinel.hasChildNodes()) sentinel.classList.add('done');
    }
    else { io.unobserve(sentinel); io.observe(sentinel); }
  }, { rootMargin: `${margin}px 0px` });
  io.observe(sentinel);
  return () => { done = true; io.disconnect(); };
}

// ───────────────────────── 搜索历史（只存关键词） ─────────────────────────
const HKEY = kind => `gxhy.history.${kind}`;
export function history(kind = 'goods') {
  try { return JSON.parse(localStorage.getItem(HKEY(kind)) || '[]').filter(x => typeof x === 'string'); } catch { return []; }
}
export function pushHistory(word, kind = 'goods') {
  const w = String(word || '').trim().slice(0, 40);
  if (!w) return;
  const list = [w, ...history(kind).filter(x => x !== w)].slice(0, 20);
  try { localStorage.setItem(HKEY(kind), JSON.stringify(list)); } catch { /* 隐私模式忽略 */ }
}
export function clearHistory(kind = 'goods') { try { localStorage.removeItem(HKEY(kind)); } catch { /* */ } }

/**
 * 分页列表：按 keyOf 去重，一页没有新条目就停（§7.1）；滚到底自动加载下一页，和 App 的上拉加载一样（2026-12-16 用户要求）。
 * keep 只决定显示哪些（例如价格区间），不影响「还有没有更多」的判断。返回 { start, count }。
 */
export function pagedList({
  list, sentinel, fetchPage, keyOf, render, ctx,
  emptyText = '暂无数据', skeleton = skeletonCards(6), keep = () => true, onCount = () => {}, maxPages = 30, prefetchPx, retryMore = false,
}) {
  const seen = new Set();
  let page = 0, shown = 0, stop = null;

  const take = arr => {
    const fresh = [];
    for (const x of Array.isArray(arr) ? arr : []) {
      const k = x ? keyOf(x) : null;
      if (k === undefined || k === null || k === '' || seen.has(k)) continue;
      seen.add(k);
      fresh.push(x);
    }
    return fresh;
  };
  const show = (items, replace) => {
    const vis = items.filter(keep);
    shown += vis.length;
    if (replace) mount(list, vis.length ? vis.map(render) : empty(emptyText));
    else if (vis.length) {
      if (list.querySelector('.state')) mount(list, '');
      append(list, vis.map(render));
    }
    onCount(shown);
  };

  async function more() {
    if (!ctx.alive() || page + 1 >= maxPages) return false;
    let arr;
    if (retryMore) sentinel.textContent = '正在加载…';
    try { arr = await fetchPage(page + 1); } catch (err) {
      if (!ctx.alive()) return false;
      if (!retryMore) toast(`加载更多失败：${err.message}`);
      else {
        mount(sentinel, html`<span>加载失败：${err.message}</span>${err.stopped ? '' : html`<button type="button" class="btn btn-ghost btn-sm">重试</button>`}`);
        $('button', sentinel)?.addEventListener('click', () => {
          if (!ctx.alive()) return;
          mount(sentinel, '');
          stop = infinite(sentinel, more, prefetchPx);
        }, { once: true });
      }
      return false;
    }
    if (!ctx.alive()) return false;
    if (retryMore) mount(sentinel, '');
    page += 1;
    const fresh = take(arr);
    show(fresh, false);
    return fresh.length > 0;
  }

  async function start() {
    stop?.();
    stop = null;
    seen.clear();
    page = 0;
    shown = 0;
    onCount(0);
    sentinel.hidden = true;
    sentinel.classList.remove('done');
    mount(sentinel, '');
    mount(list, skeleton);
    let arr;
    try { arr = await fetchPage(0); } catch (err) {
      if (ctx.alive()) {
        mount(list, errorBox(err, 'list'));
        $('[data-retry="list"]', list)?.addEventListener('click', e => { e.preventDefault(); start(); }, { once: true });
      }
      return false;
    }
    if (!ctx.alive()) return false;
    const fresh = take(arr);
    if (!fresh.length) { mount(list, empty(emptyText)); return false; }
    show(fresh, true);
    sentinel.hidden = false;
    stop = infinite(sentinel, more, prefetchPx);
    return true;
  }

  ctx.onCleanup(() => stop?.());
  return { start, count: () => shown };
}

/** 星级 1–5 */
export function stars(n) {
  const k = Math.max(0, Math.min(5, Math.round(Number(n) || 0)));
  return html`<span class="stars" aria-label="${k} 星">${'★'.repeat(k)}<i>${'★'.repeat(5 - k)}</i></span>`;
}
