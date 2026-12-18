/* 搜索页、结果页、商家搜索（docs/web_frontend.md §4.3、§4.10）
 * search：商家搜索方式 / 搜索历史（本地，只存关键词）/ 搜索热词（hot_keywords）/ 输入联想（keyword_suggest）；
 *         panel=filter 时多一块筛选（all_types、hot_brands）。除关键词外的筛选参数没验证（§8），一律按名称搜索。
 * results：timeline_search（打字的关键词；App 的 VoiceResultActivity 对打字的关键词走的也是这个接口带 keyWord。2026-12-18 改：
 *         之前发的是语音接口 voice_timeline，识别不了的词会让服务停下），顶部 superShow 最多 3 张、attr 胶囊、横向卡片（item_product_common_dynamic）。
 * merchantSearch：merchant_search，ktype 1 搜商家名/简介、2 搜微信找商家，两套历史分开存。 */
import {
  call, html, mount, $, href, go, img, cover, isVideo, freeShip, price, merchantName, contactLine,
  errorBox, toast, pagedList, history as getHistory, pushHistory, clearHistory, multiline, oneLine,
} from '../core.js';
import { icon } from '../icons.js';
import { productCard } from './find.js';

const word40 = s => String(s ?? '').trim().slice(0, 40);

// ───────── 公共片段 ─────────
function searchHead({ id, value = '', placeholder = '输入关键字', camera = false }) {
  return html`<div class="pagehd">
    <button type="button" class="back" data-back aria-label="返回">${icon('back', 18)}</button>
    <form class="searchbar" id="${id}" role="search" autocomplete="off">
      <span class="ic">${icon('search', 18)}</span>
      <input type="search" name="keyword" maxlength="40" value="${value}" placeholder="${placeholder}" aria-label="${placeholder}">
      ${camera ? html`<button type="button" class="ic" data-toast="以图搜需要在 App 里使用" aria-label="拍照搜图">${icon('camera', 18)}</button>` : ''}
      <button type="submit" class="go">搜索</button>
    </form>
  </div>`;
}

const kwLink = (word, to = 'results', extra = {}) =>
  html`<a class="kw" href="${href(to, { ...extra, keyword: word })}" data-kw="${word}" title="${word}">${word}</a>`;

const kwSkeleton = n => Array.from({ length: n }, () => html`<span class="kw sk" aria-hidden="true"></span>`);

/** 点关键词链接时记进对应的搜索历史 */
function trackHistory(view, kind) {
  view.addEventListener('click', e => {
    const a = e.target instanceof Element ? e.target.closest('a[data-kw]') : null;
    if (a) pushHistory(a.dataset.kw, kind);
  });
}

function historyBlock(el, kind, to, extra = {}) {
  const paint = () => {
    const list = getHistory(kind);
    el.hidden = !list.length;
    mount(el, list.length ? html`<div class="section-hd"><span>搜索历史</span>
      <button type="button" class="link-btn" data-clear>${icon('trash', 15)}<span>清空</span></button></div>
      <div class="kw-grid c2">${list.map(w => kwLink(w, to, extra))}</div>` : '');
  };
  el.addEventListener('click', e => {
    if (e.target instanceof Element && e.target.closest('[data-clear]')) { clearHistory(kind); paint(); }
  });
  paint();
}

const skeletonH = (n = 6) => Array.from({ length: n }, () =>
  html`<div class="hcard skeleton"><div class="card-img sk"></div><div class="hcard-main"><div class="sk sk-l"></div><div class="sk sk-l"></div><div class="sk sk-l short"></div></div></div>`);

const skeletonRows = (n = 6) => Array.from({ length: n }, () =>
  html`<div class="row skeleton"><span class="avatar sk sk-av"></span><div class="row-main"><div class="sk sk-l"></div><div class="sk sk-l short"></div></div></div>`);

// ───────── 搜索页（activity_findhotkeyword） ─────────
export async function search(view, query, ctx) {
  const ph = word40(query.ph);
  const withFilter = query.panel === 'filter';
  mount(view, html`${searchHead({ id: 'sForm', placeholder: ph || '输入关键字', camera: true })}
    <section class="section suggest" id="sSuggest" hidden></section>
    <div id="sBody">
      ${withFilter ? html`<section class="section" id="sFilter"></section>` : ''}
      <section class="section">
        <div class="section-hd"><span>商家搜索方式</span></div>
        <div class="mode-btns">
          <a class="mode-btn" href="${href('msearch', { ktype: 1 })}">${icon('user', 18)}<span>搜商家名/简介</span></a>
          <a class="mode-btn" href="${href('msearch', { ktype: 2 })}">${icon('chat', 18)}<span>搜微信找商家</span></a>
        </div>
      </section>
      <section class="section" id="sHist" hidden></section>
      <section class="section">
        <div class="section-hd"><span>搜索热词</span>${withFilter ? '' : html`<a class="link-btn" href="${href('search', { panel: 'filter', ph })}">${icon('filter', 15)}<span>筛选</span></a>`}</div>
        <div class="kw-grid c3" id="sHot">${kwSkeleton(9)}</div>
      </section>
    </div>`);

  const form = $('#sForm', view);
  const input = form.elements.keyword;
  trackHistory(view, 'goods');
  historyBlock($('#sHist', view), 'goods', 'results');

  form.addEventListener('submit', e => {
    e.preventDefault();
    const w = word40(input.value) || ph;
    if (!w) { toast('请输入关键字'); input.focus(); return; }
    pushHistory(w);
    go('results', { keyword: w });
  });
  // 路由渲染完会把焦点放到正文，这里排到它后面再聚焦输入框
  setTimeout(() => { if (ctx.alive() && !withFilter) input.focus(); }, 0);

  call('hot_keywords').then(list => {
    if (!ctx.alive()) return;
    const words = (Array.isArray(list) ? list : []).map(x => x && x.name).filter(Boolean).slice(0, 18);
    mount($('#sHot', view), words.length ? words.map(w => kwLink(w)) : html`<p class="muted">暂无热词</p>`);
  }).catch(err => { if (ctx.alive()) mount($('#sHot', view), errorBox(err)); });

  setupSuggest(view, input, ctx);
  if (withFilter) await filterPanel($('#sFilter', view), ctx, () => word40(input.value) || ph);
}

// 输入联想：防抖 350ms，只认最后一次输入的回包。App 是每改一次输入就请求一次联想词（FindHotKeyWordActivity），
// 网页照 App 联想，只是加了防抖少发几条（2026-12-16 用户要求：和 App 一样，不再按模式区分）
function setupSuggest(view, input, ctx) {
  const sug = $('#sSuggest', view);
  const body = $('#sBody', view);
  let timer = 0;
  let token = 0;
  const hide = () => { sug.hidden = true; body.hidden = false; mount(sug, ''); };
  input.addEventListener('input', () => {
    clearTimeout(timer);
    const w = word40(input.value);
    const my = ++token;
    if (!w) { hide(); return; }
    timer = setTimeout(async () => {
      let list;
      try { list = await call('keyword_suggest', { keyword: w }); } catch { return; }
      if (!ctx.alive() || my !== token) return;
      const words = (Array.isArray(list) ? list : []).filter(s => typeof s === 'string' && s.trim()).slice(0, 18);
      if (!words.length) { hide(); return; }
      mount(sug, html`<div class="section-hd"><span>猜你想搜</span></div><div class="kw-grid c3">${words.map(s => kwLink(s.trim()))}</div>`);
      sug.hidden = false;
      body.hidden = true;
    }, 350);
  });
  ctx.onCleanup(() => clearTimeout(timer));
}

// ───────── 筛选（fragment_search_choice） ─────────
const TIERS = [[0, 100], [100, 300], [300, 500], [500, 0]];

async function filterPanel(el, ctx, getWord) {
  mount(el, html`<div class="section-hd"><span>筛选</span></div>
    <p class="muted filter-note">除关键词外的筛选参数还没验证：品牌、类型、人群都按名称搜索，价格只在已加载的结果里筛。</p>
    <div class="panel filter-panel" id="sFp"><div class="sk sk-l"></div><div class="sk sk-l"></div><div class="sk sk-l short"></div></div>`);
  const box = $('#sFp', el);
  let types, brands;
  try {
    [types, brands] = await Promise.all([call('all_types'), call('hot_brands').catch(() => ({}))]);
  } catch (err) {
    if (ctx.alive()) mount(box, errorBox(err));
    return;
  }
  if (!ctx.alive()) return;

  const typeList = (Array.isArray(types?.type) ? types.type : []).filter(t => t && t.typeName);
  const crowd = (Array.isArray(types?.crowd) ? types.crowd : []).filter(c => c && c.name);
  const brandMap = brands && typeof brands === 'object' && !Array.isArray(brands) ? brands : {};
  let cur = String(typeList.find(t => Array.isArray(brandMap[t.typeId]))?.typeId ?? typeList[0]?.typeId ?? '');
  let lo = '';
  let hi = '';
  const readPrice = () => { lo = word40($('#fpLo', box)?.value); hi = word40($('#fpHi', box)?.value); };

  const paint = () => {
    const curType = typeList.find(t => String(t.typeId) === cur);
    const bl = (Array.isArray(brandMap[cur]) ? brandMap[cur] : []).filter(b => b && b.name).slice(0, 16);
    mount(box, html`
      <section class="section"><div class="section-hd"><span>热门品牌</span><small>${curType ? curType.typeName : ''}</small></div>
        ${bl.length
          ? html`<div class="kw-grid c4">${bl.map(b => html`<a class="brand-cell" href="${href('results', { keyword: b.name })}" data-kw="${b.name}">${img(b.icon, '', 'avatar')}<span class="clamp-1">${b.name}</span></a>`)}</div>`
          : html`<p class="muted">这个类型暂无品牌</p>`}
      </section>
      <section class="section"><div class="section-hd"><span>价格区间</span></div>
        <div class="price-range">
          <input id="fpLo" type="number" min="0" inputmode="decimal" placeholder="最低价" value="${lo}" aria-label="最低价">
          <span class="muted">—</span>
          <input id="fpHi" type="number" min="0" inputmode="decimal" placeholder="最高价" value="${hi}" aria-label="最高价">
        </div>
        <div class="kw-grid c4">${TIERS.map(([a, b]) => html`<button type="button" class="kw ${(a ? String(a) : '') === lo && (b ? String(b) : '') === hi ? 'on' : ''}" data-tier="${a}-${b}">${b ? `${a}-${b}` : `${a}以上`}</button>`)}</div>
      </section>
      <section class="section"><div class="section-hd"><span>商品类型</span></div>
        <div class="kw-grid c4">${typeList.map(t => html`<button type="button" class="kw ${String(t.typeId) === cur ? 'on' : ''}" data-type="${t.typeId}">${t.typeName}</button>`)}</div>
      </section>
      ${crowd.length ? html`<section class="section"><div class="section-hd"><span>人群</span></div><div class="kw-grid c3">${crowd.map(c => kwLink(c.name))}</div></section>` : ''}
      <div class="filter-actions">
        <button type="button" class="btn" id="fpGo">搜描述</button>
        <button type="button" class="btn btn-ghost" data-toast="「搜橱窗」的参数还没验证，网页版暂未接入">搜橱窗</button>
      </div>`);
  };

  box.addEventListener('click', e => {
    const t = e.target instanceof Element ? e.target : null;
    if (!t) return;
    const ty = t.closest('[data-type]');
    if (ty) { readPrice(); cur = ty.dataset.type; paint(); return; }
    const tier = t.closest('[data-tier]');
    if (tier) {
      const [a, b] = tier.dataset.tier.split('-');
      lo = a === '0' ? '' : a;
      hi = b === '0' ? '' : b;
      paint();
      return;
    }
    if (t.closest('#fpGo')) {
      readPrice();
      let a = Number(lo) > 0 ? Number(lo) : 0;
      let b = Number(hi) > 0 ? Number(hi) : 0;
      if (a && b && a > b) [a, b] = [b, a];
      const curType = typeList.find(x => String(x.typeId) === cur);
      const w = getWord() || curType?.typeName || '';
      if (!w) { toast('请先输入关键字或选一个商品类型'); return; }
      pushHistory(w);
      go('results', { keyword: w, min: a || '', max: b || '' });
    }
  });
  paint();
}

// ───────── 结果页（VoiceResultActivity） ─────────
/** 横向卡片：109 图 + 视频角标（mediaType===1）+「推广」（hot===true）；头像 + 地区前 5 字、价格、两行 description、服务标签、下载按钮 */
export function resultCard(p) {
  const pr = price(p.price);
  const desc = p.description || '';
  // 货源流里 service 是字符串数组；商家对象里才是 {description} 对象。两种都认。
  const services = (Array.isArray(p.service) ? p.service : [])
    .map(s => (typeof s === 'string' ? s : s?.description)).filter(x => typeof x === 'string' && x.trim()).slice(0, 3);
  return html`<a class="hcard" href="${href('detail', { code: p.code })}">
    <div class="card-img">
      ${img(cover(p), desc.slice(0, 30))}
      ${p.hot === true ? html`<span class="badge-hot">推广</span>` : ''}
      ${isVideo(p) ? html`<span class="badge-video" aria-label="视频">${icon('play', 14)}</span>` : ''}
    </div>
    <div class="hcard-main">
      <div class="hcard-who">${img(p.userIcon, '', 'avatar')}<span class="clamp-1">${String(p.address || '').slice(0, 5)}</span></div>
      ${pr ? html`<span class="price">${pr}</span>` : ''}
      <div class="card-desc clamp-2">${freeShip(p) ? html`<span class="free-ship">包邮</span>` : ''}${multiline(p.description, 2)}</div>
      <div class="hcard-foot">
        ${services.length ? html`<div class="tags">${services.map(s => html`<span class="tag">${s}</span>`)}</div>` : html`<span></span>`}
        <span class="dl-btn" role="button" data-toast="下载图片需要在 App 里使用" aria-label="下载图片">${icon('down', 16)}</span>
      </div>
    </div>
  </a>`;
}

export async function results(view, query, ctx) {
  const keyword = word40(query.keyword);
  if (!keyword) { go('search'); return; }
  const min = Number(query.min) > 0 ? Number(query.min) : 0;
  const max = Number(query.max) > 0 ? Number(query.max) : 0;
  const ranged = min > 0 || max > 0;
  const rangeText = max ? `￥${min}–${max}` : `￥${min} 以上`;

  mount(view, html`${searchHead({ id: 'rForm', value: keyword })}
    <section class="section" id="rSuper" hidden></section>
    <div class="attr-row" id="rAttr" hidden></div>
    <div class="section-hd"><span id="rTitle">「${keyword}」的货源</span>
      <span class="hd-right"><small id="rCount"></small><a class="link-btn" href="${href('msearch', { ktype: 1, keyword })}">${icon('user', 15)}<span>搜商家</span></a></span></div>
    ${ranged ? html`<p class="muted filter-note">价格 ${rangeText}（只在已加载的结果里筛）· <a class="link" href="${href('results', { keyword })}">清除</a></p>` : ''}
    <div class="hlist" id="rList"></div>
    <div class="sentinel" id="rMore" hidden></div>`);

  const form = $('#rForm', view);
  form.addEventListener('submit', e => {
    e.preventDefault();
    const w = word40(form.elements.keyword.value);
    if (!w) { toast('请输入关键字'); return; }
    pushHistory(w);
    if (w === keyword && !ranged) ctx.reload(); else go('results', { keyword: w });
  });

  const inRange = p => {
    if (!ranged) return true;
    const n = Number(p.price);
    return n > 0 && (!min || n >= min) && (!max || n <= max);
  };
  let first = null;
  const lister = pagedList({
    list: $('#rList', view), sentinel: $('#rMore', view), ctx,
    skeleton: skeletonH(6), keyOf: p => p.id, keep: inRange, render: resultCard,
    emptyText: ranged ? '已加载的结果里没有这个价格区间的货源' : `没有找到「${keyword}」相关的货源`,
    onCount: n => { $('#rCount', view).textContent = n ? `已加载 ${n} 条` : ''; },
    // App 里打字的关键词走文字搜索（VoiceResultActivity.requestDynamic：没有语音识别结果就 textSearch，同一个 V6 接口带 keyWord）；
    // 语音接口 voice_timeline 只给语音识别出来的话用，识别不了会回「无法识别」（2026-12-18 之前网页把打字的关键词也发给它，搜「鞋子」时服务因此停下过）
    fetchPage: async page => {
      const d = await call('timeline_search', { keyword, page });
      if (page === 0) first = d;
      return Array.isArray(d?.result) ? d.result : [];
    },
  });
  await lister.start();
  if (!ctx.alive() || !first) return;

  const sk = first.result?.searchKey;
  if (typeof sk === 'string' && sk.trim()) $('#rTitle', view).textContent = `「${sk.trim()}」的货源`;

  const sup = (Array.isArray(first.superShow) ? first.superShow : []).filter(p => p && p.id).slice(0, 3);
  if (sup.length) {
    const el = $('#rSuper', view);
    mount(el, html`<div class="section-hd"><span>为你推荐</span></div><div class="super-grid">${sup.map(productCard)}</div>`);
    el.hidden = false;
  }
  const attrs = (Array.isArray(first.attr) ? first.attr : []).filter(a => a && a.name).slice(0, 12);
  if (attrs.length) {
    const el = $('#rAttr', view);
    mount(el, attrs.map(a => html`<button type="button" class="chip" data-toast="「${a.name}」筛选的参数还没验证，网页版暂未接入">${a.name}${icon('down', 14)}</button>`));
    el.hidden = false;
  }
}

// ───────── 商家搜索（activity_store_list） ─────────
const MOUTH_STATE = { 1: '已到期', 2: '处罚中', 3: '已冻结' };

/** 商家行（item_shoprecommend）：名字、标签、简介、联系方式一行（有什么显示什么）。关注态用 isAttention——商家对象里 attention 是关注数（§5.2）。 */
export function merchantRow(m) {
  const tags = (Array.isArray(m.storeTag) ? m.storeTag : []).map(t => t && t.name).filter(Boolean);
  const followed = Number(m.isAttention) > 0;
  const state = MOUTH_STATE[Number(m.mouthState)];
  return html`<a class="row" href="${href('store', { uid: m.uid })}">
    ${img(m.iconUrl, '', 'avatar')}
    <div class="row-main">
      <div class="row-name clamp-1">${merchantName(m)}${state ? html` <span class="tag state">${state}</span>` : ''}</div>
      ${tags.length ? html`<div class="muted clamp-1">${tags.join(' | ')}</div>` : ''}
      ${m.remark ? html`<div class="muted clamp-1">${oneLine(m.remark)}</div>` : ''}
      ${contactLine(m)}
    </div>
    <span class="follow-btn ${followed ? 'on' : ''}" role="button" data-login="关注商家">${followed ? '已关注' : '关注'}</span>
  </a>`;
}

export async function merchantSearch(view, query, ctx) {
  const ktype = String(query.ktype) === '2' ? 2 : 1;
  const keyword = word40(query.keyword);
  const kind = `merchant${ktype}`;
  const ph = ktype === 2 ? '搜索微信找商家' : '搜索商家名/简介';
  mount(view, html`${searchHead({ id: 'mForm', value: keyword, placeholder: ph, camera: true })}
    <div class="chips" role="tablist" aria-label="搜索方式">
      <a class="chip ${ktype === 1 ? 'on' : ''}" role="tab" aria-selected="${ktype === 1}" href="${href('msearch', { ktype: 1, keyword })}">搜商家名/简介</a>
      <a class="chip ${ktype === 2 ? 'on' : ''}" role="tab" aria-selected="${ktype === 2}" href="${href('msearch', { ktype: 2, keyword })}">搜微信找商家</a>
    </div>
    <section class="section" id="mHist" hidden></section>
    <p class="muted filter-note" id="mHint" hidden>输入商家名或关键词后再搜索（和 App 一样，不带关键词不搜索）。</p>
    <div class="section-hd" id="mHd" hidden><span>「${keyword}」的商家</span><small id="mCount"></small></div>
    <div class="rows" id="mList" hidden></div>
    <div class="sentinel" id="mMore" hidden></div>`);

  trackHistory(view, kind);
  historyBlock($('#mHist', view), kind, 'msearch', { ktype });
  const form = $('#mForm', view);
  form.addEventListener('submit', e => {
    e.preventDefault();
    const w = word40(form.elements.keyword.value);
    if (w) pushHistory(w, kind);
    if (w === keyword) ctx.reload(); else go('msearch', { ktype, keyword: w });
  });

  // 和 App 一样（StoreListActivity）：不带关键词不搜索，只显示搜索历史
  if (!keyword) { $('#mHint', view).hidden = false; return; }

  $('#mHd', view).hidden = false;
  $('#mList', view).hidden = false;
  const lister = pagedList({
    list: $('#mList', view), sentinel: $('#mMore', view), ctx,
    skeleton: skeletonRows(6), keyOf: m => m.uid, render: merchantRow,
    emptyText: `没有找到「${keyword}」相关的商家`,
    onCount: n => { $('#mCount', view).textContent = n ? `已加载 ${n} 个` : ''; },
    fetchPage: page => call('merchant_search', { keyword, ktype, page }),
  });
  await lister.start();
}
