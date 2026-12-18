/* 找货（默认页，docs/web_frontend.md §4.2）
 * 搜索行（ads_keyword 轮播提示词）→ 推广位（sticky）→ 分类图标（category_search 9 个 + 更多）
 * → 两列货源流（timeline，按 id 去重，一页没有新条目就停，§7.1）→ 求购浮钮 → 底部语音条。
 * category_search / ads_keyword 2026-12-15 18:24 电脑发通了（tier 1）；万一被服务拒了（403），这里都静默降级。 */
import {
  call, getStatus, html, mount, append, $, href, go, img, cover, isVideo, freeShip, price, views,
  skeletonCards, errorBox, empty, infinite, toast, pushHistory, multiline,
} from '../core.js';
import { icon } from '../icons.js';

const PAGE_SIZE = 30;
const MAX_PAGES = 30;
const FALLBACK_HINT = '输入关键字';
const HINT_MS = 3000;
// App 自己拼的分类图标地址（§4.2-2）；离线模式用服务现生成的占位图
const ICON_HOST = 'https://vxt-product-picture-test.oss-cn-qingdao.aliyuncs.com/icon/market/category/';

// ───────── 货源卡片（item_product_dynamic，详情推荐、商家主页也复用） ─────────
/** 图：picList[0] / videoThumb[0]；视频角标 mediaType===1；两行 description（不是 title）；
 *  包邮前缀 freeShip=="1"；价格为空或 ≤0 时整行隐藏；views ≤0 显示空。 */
export function productCard(p) {
  const pr = price(p.price);
  const desc = p.description || '';
  return html`<a class="card" href="${href('detail', { code: p.code })}">
    <div class="card-img">
      ${img(cover(p), desc.slice(0, 30))}
      ${isVideo(p) ? html`<span class="badge-video" aria-label="视频">${icon('play', 14)}</span>` : ''}
    </div>
    <div class="card-body">
      <div class="card-desc clamp-2">${freeShip(p) ? html`<span class="free-ship">包邮</span>` : ''}${multiline(p.description, 2)}</div>
      ${pr ? html`<div class="card-foot"><span class="price">${pr}</span><span class="muted">${views(p.views)}</span></div>` : ''}
    </div>
  </a>`;
}

function catIconUrl(c) {
  const id = encodeURIComponent(c.categoryId ?? '');
  return getStatus()?.live ? `${ICON_HOST}${id}.png` : `/img/ph/icon/c${id}.svg`;
}

const catMore = () =>
  html`<a class="cat more" href="${href('search', { panel: 'filter' })}"><span class="cat-ic">${icon('grid', 22)}</span><span>更多</span></a>`;

const catSkeleton = () => Array.from({ length: 10 }, () =>
  html`<span class="cat" aria-hidden="true"><span class="cat-ic sk"></span><span class="sk sk-txt"></span></span>`);

// ───────── 页面 ─────────
export async function render(view, query, ctx) {
  mount(view, html`
    <form class="searchbar" id="fSearch" role="search" autocomplete="off">
      <span class="ic">${icon('search', 18)}</span>
      <input id="fKw" type="search" name="keyword" maxlength="40" placeholder="${FALLBACK_HINT}" aria-label="搜索货源">
      <button type="button" class="ic" data-toast="以图搜需要在 App 里使用" aria-label="拍照搜图">${icon('camera', 18)}</button>
      <span class="sep" aria-hidden="true"></span>
      <button type="submit" class="go">搜索</button>
    </form>
    <div class="banners" id="fBanners" hidden></div>
    <nav class="cats" id="fCats" aria-label="分类">${catSkeleton()}</nav>
    <div class="section-hd"><span>推荐货源</span><small id="fCount"></small></div>
    <div class="feed" id="fFeed">${skeletonCards(8)}</div>
    <div class="sentinel" id="fMore" hidden></div>
    <button type="button" class="fab-demand" data-login="发布求购"><b>Demand</b><span>发布求购</span></button>
    <div class="dock" role="toolbar" aria-label="快捷搜索">
      <button type="button" class="dock-img" data-toast="以图搜需要在 App 里使用">${icon('camera', 20)}<span>以图搜</span></button>
      <button type="button" class="dock-voice" id="fVoice">按住 说出商品</button>
      <a class="dock-sort" href="${href('search', { panel: 'filter' })}">${icon('filter', 20)}<span>筛选</span></a>
    </div>`);

  setupSearch(view, ctx);
  setupVoice(view);
  loadBanners(view, ctx);
  loadCats(view, ctx);
  await setupFeed(view, ctx);   // 等首屏货源回来，路由才能恢复滚动位置
}

// 搜索行：输入了词就搜输入的，否则搜当前轮播的提示词；都没有时去搜索页
function setupSearch(view, ctx) {
  const kw = $('#fKw', view);
  let hints = [];
  let hi = 0;

  call('ads_keyword').then(list => {
    if (!ctx.alive()) return;
    hints = (Array.isArray(list) ? list : []).filter(s => typeof s === 'string' && s.trim()).map(s => s.trim());
    if (!hints.length) return;
    kw.placeholder = hints[0];
    if (hints.length < 2) return;
    const t = setInterval(() => {
      if (document.activeElement === kw || kw.value) return;   // 用户在输入时不换
      hi = (hi + 1) % hints.length;
      kw.classList.add('hint-swap');
      kw.placeholder = hints[hi];
      setTimeout(() => kw.classList.remove('hint-swap'), 260);
    }, HINT_MS);
    ctx.onCleanup(() => clearInterval(t));
  }).catch(() => { /* 提示词拿不到就用默认占位 */ });

  $('#fSearch', view).addEventListener('submit', e => {
    e.preventDefault();
    const word = kw.value.trim() || hints[hi] || '';
    if (!word) { go('search'); return; }
    pushHistory(word);
    go('results', { keyword: word });
  });
}

// 「按住 说出商品」：网页版不录音，松开后去搜索页
function setupVoice(view) {
  const voice = $('#fVoice', view);
  const IDLE = '按住 说出商品';
  const reset = () => { voice.classList.remove('hold'); voice.textContent = IDLE; };
  voice.addEventListener('pointerdown', e => {
    if (e.button !== 0) return;
    e.preventDefault();
    try { voice.setPointerCapture(e.pointerId); } catch { /* 不支持时照常 */ }
    voice.classList.add('hold');
    voice.textContent = '松开 去搜索';
  });
  voice.addEventListener('pointerup', () => {
    if (!voice.classList.contains('hold')) return;
    reset();
    toast('网页版不能录音，已为你打开搜索页');
    go('search');
  });
  voice.addEventListener('pointercancel', reset);
  voice.addEventListener('click', e => { if (e.detail === 0) go('search'); });   // 键盘回车 / 空格
}

// 推广位：sticky 是 10 张推广图（不是货源），有 uid 的点了进商家主页
function loadBanners(view, ctx) {
  call('sticky').then(list => {
    if (!ctx.alive()) return;
    const items = (Array.isArray(list) ? list : []).filter(b => b && b.image);
    if (!items.length) return;
    const el = $('#fBanners', view);
    mount(el, items.map(b => (b.uid
      ? html`<a href="${href('store', { uid: b.uid })}" aria-label="推广商家">${img(b.image, '推广图')}</a>`
      : html`<span class="banner">${img(b.image, '推广图')}</span>`)));
    el.hidden = false;
  }).catch(() => { /* 推广位可有可无 */ });
}

// 分类图标：category_search 前 9 个 + 固定「更多」；点分类 = 用分类名当关键词去结果页（§4.2-2）
function loadCats(view, ctx) {
  const el = $('#fCats', view);
  call('category_search').then(list => {
    if (!ctx.alive()) return;
    const cats = (Array.isArray(list) ? list : []).filter(c => c && c.categoryName).slice(0, 9);
    mount(el, [
      ...cats.map(c => html`<a class="cat" href="${href('results', { keyword: c.categoryName, from: 'cat' })}">
        <span class="cat-ic">${img(catIconUrl(c), '')}</span><span>${c.categoryName}</span></a>`),
      catMore(),
    ]);
  }).catch(() => { if (ctx.alive()) mount(el, catMore()); });
}

// 货源流：timeline 翻页不可靠，按 id 去重，一页没有新条目就停
async function setupFeed(view, ctx) {
  const feed = $('#fFeed', view);
  const more = $('#fMore', view);
  const count = $('#fCount', view);
  const seen = new Set();
  let page = 0;
  let stop = null;

  const take = data => {
    const list = Array.isArray(data?.result) ? data.result : [];
    const out = [];
    for (const p of list) {
      if (!p || !p.id || seen.has(p.id)) continue;
      seen.add(p.id);
      out.push(p);
    }
    return out;
  };
  const paintCount = () => { count.textContent = seen.size ? `已加载 ${seen.size} 条` : ''; };

  async function loadMore() {
    if (!ctx.alive() || page + 1 >= MAX_PAGES) return false;
    let d;
    try {
      d = await call('timeline', { page: page + 1, size: PAGE_SIZE });
    } catch (err) {
      if (ctx.alive()) toast(`加载更多失败：${err.message}`);
      return false;
    }
    if (!ctx.alive()) return false;
    page += 1;
    const extra = take(d);
    if (extra.length) { append(feed, extra.map(productCard)); paintCount(); }
    return extra.length > 0;
  }

  async function first() {
    stop?.();
    seen.clear();
    page = 0;
    more.hidden = true;
    more.classList.remove('done');
    mount(more, '');
    paintCount();
    mount(feed, skeletonCards(8));

    let data;
    try {
      data = await call('timeline', { page: 0, size: PAGE_SIZE });
    } catch (err) {
      if (ctx.alive()) mount(feed, errorBox(err, 'feed'));
      return;
    }
    if (!ctx.alive()) return;
    const items = take(data);
    if (!items.length) { mount(feed, empty('暂无货源')); return; }
    mount(feed, items.map(productCard));
    paintCount();
    more.hidden = false;
    // 滚到底自动翻页，和 App 的上拉加载一样（2026-12-16 用户要求：不再放「加载更多」按钮）
    stop = infinite(more, loadMore);
  }

  feed.addEventListener('click', e => {
    if (e.target instanceof Element && e.target.closest('[data-retry="feed"]')) { e.preventDefault(); first(); }
  });
  ctx.onCleanup(() => stop?.());
  await first();
}
