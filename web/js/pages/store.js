/* 商家主页、商家评价列表、评价榜单（docs/web_frontend.md §4.9、§4.11）
 * store：store_info(uid) + store_products(uid, 分页)；售后记录 complaints；右侧四个按钮的顺序和点击行为照 activity_merchant_home.xml / MerchantHomeActivity。
 * reviews：appraise_preview(uid) 统计 + store_reviews(uid, type 0 全部 / 1 有图 / 2 好评)。
 * appraiseRank：appraise_list(type 0 最新 / 1 总榜)。
 * storeLabel：店铺分类页（MerchantHomeSearchTypeActivity）——每个分类一个页签，列表用 store_products(uid, label)（type 1 加 labels [分类 id]），
 *   每页 30 条、滚到底翻页、每个页签只加载一次；标题栏的搜索框在当前分类里搜（keyWord 加 labels）。入口照 MerchantHomeActivity：
 *   点分类片进分类页，点「全部分类」弹面板列出全部分类。关注、咨询只提示接口未接入，不调写接口。 */
import {
  call, getStatus, html, mount, $, $$, href, img, safeUrl, price, cnDate, merchantName,
  cover, isVideo, freeShip, stars, empty, errorBox, toast, pagedList, multiline, esc, oneLine, raw, skeletonCards,
} from '../core.js';
import { icon } from '../icons.js';

const live = () => !!getStatus()?.live;
const arr = v => (Array.isArray(v) ? v : []);
const DAY = 86400000;
const RANK_T = { 5: '销量', 9: '发货', 10: '退货' };
const medal = n => (n >= 1 && n <= 3 ? `n${n}` : '');
const pct = v => { const n = Number(v); return Number.isFinite(n) && n > 0 ? `${Math.round(n * 1000) / 10}%` : '—'; };
const score = v => { const n = Number(v); return Number.isFinite(n) && n > 0 ? String(Math.round(n * 10) / 10) : '—'; };
/** 单条评价的 0–10 分：0 也是有效分 */
const s10 = v => (v === null || v === undefined || v === '' || !Number.isFinite(Number(v)) ? '—' : String(Number(v)));
/** 取第一个非空值，都空返回 fallback */
const pick = (fallback, ...vs) => {
  for (const v of vs) if (v !== null && v !== undefined && String(v).trim() !== '') return String(v);
  return fallback;
};
/** 先用 Clipboard API；页面没焦点或没权限时退回 execCommand('copy') */
const copyText = s => (navigator.clipboard?.writeText ? navigator.clipboard.writeText(s) : Promise.reject(new Error('no clipboard')))
  .catch(() => legacyCopy(s));
function legacyCopy(s) {
  const t = document.createElement('textarea');
  t.value = s;
  t.setAttribute('readonly', '');
  t.style.cssText = 'position:fixed;top:0;left:-9999px;opacity:0';
  document.body.appendChild(t);
  t.select();
  let ok = false;
  try { ok = document.execCommand('copy'); } catch { ok = false; }
  t.remove();
  if (!ok) throw new Error('copy failed');
}

// ───────── 公共片段 ─────────
const head = title => html`<div class="pagehd">
  <button type="button" class="back" data-back aria-label="返回">${icon('back', 18)}</button><h1 class="clamp-1">${title}</h1></div>`;
const lines = (n = 2) => Array.from({ length: n }, (_, i) => html`<div class="sk sk-l ${i === n - 1 ? 'short' : ''}"></div>`);
const skelH = (n = 4) => Array.from({ length: n }, () =>
  html`<div class="hcard skeleton"><div class="card-img sk"></div><div class="hcard-main">${lines(3)}</div></div>`);
const skelPanels = (n = 3) => Array.from({ length: n }, () => html`<div class="panel skel-panel">${lines(3)}</div>`);
const skelRows = (n = 6) => Array.from({ length: n }, () =>
  html`<div class="row skeleton"><span class="avatar sk sk-av"></span><div class="row-main">${lines(2)}</div></div>`);

/** 底部弹层：第一次用时创建，离开页面时移除；点在内容区时交给 onContentClick（返回 true 表示处理过了） */
function makeSheet(ctx, label, onContentClick = () => false) {
  const mask = document.createElement('div');
  mask.className = 'mask';
  mask.setAttribute('role', 'dialog');
  mask.setAttribute('aria-modal', 'true');
  mask.setAttribute('aria-label', label);
  document.body.appendChild(mask);
  mask.addEventListener('click', e => {
    const t = e.target instanceof Element ? e.target : null;
    if (onContentClick(e)) { e.preventDefault(); return; }
    if (t === mask || t?.closest('[data-close]')) mask.classList.remove('show');
  });
  ctx.onCleanup(() => mask.remove());
  return {
    mask,
    show(content) {
      mount(mask, html`<div class="sheet">${content}</div>`);
      // 先按「没弹出」排一次版再加 show，过渡才会播；不用 requestAnimationFrame（窗口被别的窗口挡住时它很久才跑一次）
      mask.classList.remove('show');
      void mask.offsetWidth;
      mask.classList.add('show');
    },
  };
}

/** 「全部分类」的底部面板（MerchantHomeDialog.showMerchantTypeDialog + dialog_merchant_type）：标题、4 列的分类块（图片上叠白字）、「取消」。
 *  点了哪个分类就关面板并把它交给 onPick（商家主页：进分类页停在那一栏；分类页：切到那个页签）。 */
function makeTypeSheet(ctx, onPick) {
  const sheet = makeSheet(ctx, '全部分类', e => {
    const b = e.target instanceof Element ? e.target.closest('[data-pick]') : null;
    if (!b) return false;
    e.preventDefault();
    sheet.mask.classList.remove('show');
    onPick(b.dataset.pick);
    return true;
  });
  return {
    show(labels) {
      sheet.show(html`<div class="type-sheet">
        <h2 class="type-title">全部分类</h2>
        <div class="type-grid">${labels.map(l => html`<button type="button" class="type-tile" data-pick="${esc(l.label_id)}">
          ${safeUrl(l.label_url) ? img(l.label_url, '') : html`<span class="img-broken type-none">${icon('image', 22)}</span>`}
          <span class="type-name clamp-1">${l.label_name}</span></button>`)}</div>
        <button type="button" class="type-cancel" data-close>取消</button>
      </div>`);
    },
  };
}

/** 评价里的商品小卡：有货号就能点进详情 */
function goodsMini(g) {
  const pp = price(g.payPrice);
  const inner = html`${img(g.goodsImage, '', 'rg-img')}<span class="clamp-1 muted">${g.goodsName || ''}</span>${pp ? html`<span class="price">${pp}</span>` : ''}`;
  return g.goodsCode
    ? html`<a class="review-goods" href="${href('detail', { code: g.goodsCode })}">${inner}</a>`
    : html`<div class="review-goods">${inner}</div>`;
}

const picGrid = pics => html`<div class="pic-grid">${pics.slice(0, 3).map((p, i) =>
  html`<span class="pic">${img(p, '评价图')}${i === 2 && pics.length > 3 ? html`<em>+${pics.length - 3}</em>` : ''}</span>`)}</div>`;

// 评价内容先显示 4 行，超出才出「展开」
function markFolds(root) {
  requestAnimationFrame(() => $$('.rev-desc:not([data-chk])', root).forEach(d => {
    d.dataset.chk = '1';
    const b = d.nextElementSibling;
    if (b && b.matches('[data-fold]')) b.hidden = d.scrollHeight <= d.clientHeight + 2;
  }));
}
function foldClick(e) {
  const b = e.target instanceof Element ? e.target.closest('[data-fold]') : null;
  if (!b) return;
  e.preventDefault();
  const d = b.previousElementSibling;
  const open = !d.classList.toggle('fold');
  b.textContent = open ? '收起' : '展开';
}

// ───────── 商家主页（activity_merchant_home） ─────────
/** 店铺货源（item_merchant_shop_product）：「推荐」display==1、视频角标、两行描述、serviceName、日期、价格、购物车（能买）、收藏（hasCollect==1） */
function shopItem(p) {
  const pr = price(p.price);
  const canBuy = !!pr && Number(p.isOpenCloudPayment) === 1;
  const desc = p.description || '';
  return html`<a class="hcard" href="${href('detail', { code: p.code })}">
    <div class="card-img">
      ${img(cover(p), desc.slice(0, 30))}
      ${Number(p.display) === 1 ? html`<span class="badge-hot badge-rec">推荐</span>` : ''}
      ${isVideo(p) ? html`<span class="badge-video" aria-label="视频">${icon('play', 14)}</span>` : ''}
    </div>
    <div class="hcard-main">
      <div class="card-desc clamp-2">${freeShip(p) ? html`<span class="free-ship">包邮</span>` : ''}${multiline(p.description, 2)}</div>
      ${p.serviceName ? html`<div class="muted clamp-1">${p.serviceName}</div>` : ''}
      <div class="muted">${cnDate(p.createdTime)}</div>
      <div class="hcard-foot">
        ${pr ? html`<span class="price">${pr}</span>` : html`<span></span>`}
        <span class="hcard-ics">
          ${Number(p.hasCollect) === 1 ? html`<span class="ic-on" aria-label="已收藏">${icon('heart', 16)}</span>` : ''}
          ${canBuy ? html`<span class="dl-btn" role="button" data-login="加货车" aria-label="加货车">${icon('cart', 16)}</span>` : ''}
        </span>
      </div>
    </div>
  </a>`;
}

export async function store(view, query, ctx) {
  const uid = String(query.uid || '').trim();
  if (!uid) { mount(view, html`${head('商家主页')}${empty('缺少商家 uid，打不开这个店铺')}`); return; }
  mount(view, html`${head('商家主页')}<div class="store-hero sk" style="min-height:220px"></div><div class="hlist">${skelH(4)}</div>`);

  let info;
  try { info = await call('store_info', { uid }); } catch (err) {
    if (ctx.alive()) mount(view, html`${head('商家主页')}${errorBox(err, 'route')}`);
    return;
  }
  if (!ctx.alive()) return;
  if (!info || typeof info !== 'object') { mount(view, html`${head('商家主页')}${empty('商家不存在')}`); return; }

  const a = info.archies || {};
  const u = info.user || {};
  const followed = Number(info.isAttention ?? a.isAttention) > 0;
  const name = (followed && a.marketAttentionRemark) ? a.marketAttentionRemark : pick('商家', u.nickName, a.nickName);
  const desc = pick('', u.description, a.remark, a.describeInfo);
  const place = [a.marketName, a.floor, a.houseNumber].filter(Boolean).join(' · ');
  const tags = arr(a.storeTag).map(t => t && t.name).filter(Boolean);
  // 文档只列了 t=5/9/10，假数据里还有 t=6「回复」：表里没有的类型用数据自带的 name
  const ranks = arr(a.rankTag)
    .filter(t => t && Number(t.num) > 0 && (RANK_T[Number(t.t)] || t.name))
    .map(t => ({ num: Number(t.num), label: RANK_T[Number(t.t)] || String(t.name) }));
  const labels = arr(info.userLabel).filter(l => l && l.label_id && l.label_name);      // 没有 label_id 的进不了分类页，不显示
  const illegal = Number(info.illegalNumV2) || 0;
  const good = Number(a.goodappraise) || 0;
  const exp = Number(a.expireTime);
  const expSoon = exp > Date.now() && exp - Date.now() < 31 * DAY;
  const bg = safeUrl(a.archivesBack);
  // ── 联系方式：有什么显示什么（微信号、手机、QQ），每一条都能直接复制 ──
  const cs = [
    ['微信', pick('', info.wxNumber, a.wxNumber, u.wxNumber, a.weChatNo, u.weChatNo, a.wsWx, a.wsWxNumber)],
    ['手机', pick('', a.phone, u.phone, a.mobilePhone, u.mobilePhone, a.cityPhone)],
    ['QQ', pick('', a.qqNumber, u.qqNumber)],
  ].filter(([, v]) => v);
  const TABS = [['all', '全部'], ['video', '视频'], ['album', '图集'], ['after', `售后记录(${illegal})`]];
  document.title = `${name} · 共享货源`;

  mount(view, html`<div class="store-page">${head(name)}
    <section class="store-hero">
      ${bg ? html`<img class="store-bg" src="${bg}" alt="" loading="lazy">` : ''}
      <div class="store-top">
        ${img(u.iconUrl || a.iconUrl, '', 'avatar')}
        <div class="row-main">
          <div class="store-name clamp-1">${name}</div>
          ${place ? html`<div class="store-online">${place}</div>` : ''}
        </div>
        <button type="button" class="follow-btn ${followed ? 'on' : ''}" data-login="关注商家">${followed ? '已关注' : '关注'}</button>
      </div>
      ${desc ? html`<p class="store-desc clamp-2">${multiline(desc, 2)}</p>` : ''}
      ${tags.length ? html`<div class="tags">${tags.slice(0, 6).map(t => html`<span class="tag">${t}</span>`)}</div>` : ''}
      ${cs.length ? html`<div class="contact-list">${cs.map(([k, v]) => html`<div class="contact"><span class="contact-k">${k}</span><span class="contact-v clamp-1">${v}</span><button type="button" class="contact-copy" data-copy="${v}" data-copy-k="${k}" title="复制${k}">${icon('copy', 13)}<span>复制</span></button></div>`)}</div>` : ''}
      ${ranks.length ? html`<div class="rank-badges">${ranks.map(t => html`<span class="rank-badge ${medal(t.num)}">${icon('crown', 12)}${t.label}第 ${t.num} 名</span>`)}</div>` : ''}
      <div class="stats">
        <div><b>${pick('—', a.shipFastView, a.shipFast)}</b>发货速度</div>
        <div><b>${pick('—', a.replyFastView, a.replyFast)}</b>回复速度</div>
        <div><b>${pick('—', a.returnRateView, a.returnRate)}</b>月退货率</div>
        <a href="${href('reviews', { uid })}"><b>查看</b>${good > 0 ? `店铺评分(${good})` : '店铺评分'}</a>
      </div>
      ${expSoon ? html`<div class="expire-tip">该商家 ${cnDate(exp)} 之后可能会退出平台推广</div>` : ''}
    </section>
    <nav class="subtabs" id="stTabs" role="tablist" aria-label="货源分类">
      ${TABS.map(([k, t]) => html`<button type="button" class="subtab ${k === 'all' ? 'on' : ''}" role="tab" aria-selected="${k === 'all'}" data-tab="${k}">${t}</button>`)}
    </nav>
    <div id="stGoods">
      ${labels.length ? html`<div class="labels">
        <button type="button" class="chip on" data-alltypes>全部分类</button>
        ${labels.map(l => html`<a class="chip label-chip" href="${href('store_label', { uid, label: l.label_id })}">${safeUrl(l.label_url) ? img(l.label_url, '') : ''}<span>${l.label_name}</span></a>`)}
      </div>` : ''}
      <div class="section-hd"><span>店铺货源</span><small id="stCount"></small></div>
      <div class="hlist" id="stList"></div>
      <div class="sentinel" id="stMore" hidden></div>
    </div>
    <div id="stAfter" hidden></div>
  </div>
  <div class="store-bar" role="group" aria-label="商家操作">
    <button type="button" data-login="在线咨询">${icon('consult', 20)}<span>在线咨询</span></button>
    <button type="button" data-login="批量分享">${icon('forward', 20)}<span>批量分享</span></button>
    <button type="button" class="store-copy" id="stWx">${icon('wechat', 22)}<span>复制微信</span></button>
    <button type="button" class="store-card-btn" id="stCard">${img(u.iconUrl || a.iconUrl, '', 'avatar')}<span>商家名片</span></button>
  </div>`);

  // ── 货源列表：视频 / 图集只是在已加载的货源里按 mediaType 分 ──
  let tab = 'all';
  const keep = p => (tab === 'video' ? isVideo(p) : tab === 'album' ? !isVideo(p) : true);
  const goodsWrap = $('#stGoods', view);
  const after = $('#stAfter', view);
  const lister = pagedList({
    list: $('#stList', view), sentinel: $('#stMore', view), ctx,
    skeleton: skelH(4), keyOf: p => p.id, keep, render: shopItem, emptyText: '暂无货源',
    onCount: n => { $('#stCount', view).textContent = n ? `已加载 ${n} 条` : ''; },
    fetchPage: page => call('store_products', { uid, page, size: 30 }),
  });

  // ── 售后记录：complaints（游客态是空的） ──
  let afterLoaded = false;
  async function loadAfter() {
    if (afterLoaded) return;
    afterLoaded = true;
    mount(after, skelPanels(2));
    try {
      const list = arr(await call('complaints')).filter(Boolean);
      if (!ctx.alive()) return;
      mount(after, list.length
        ? html`<div class="rev-list">${list.map(c => html`<article class="panel rev-item">
            <div class="rev-hd"><span class="rev-name clamp-1">${pick('售后记录', c.title, c.typeName)}</span><span class="muted">${cnDate(c.createdTime)}</span></div>
            <p class="desc-text">${multiline(pick('', c.description, c.content))}</p></article>`)}</div>`
        : empty('暂无售后记录'));
    } catch (err) {
      afterLoaded = false;
      if (ctx.alive()) mount(after, errorBox(err));
    }
  }

  async function switchTab(k) {
    if (k === tab) return;
    tab = k;
    $$('#stTabs [data-tab]', view).forEach(b => {
      const on = b.dataset.tab === k;
      b.classList.toggle('on', on);
      b.setAttribute('aria-selected', String(on));
    });
    if (k === 'after') { goodsWrap.hidden = true; after.hidden = false; loadAfter(); return; }
    goodsWrap.hidden = false;
    after.hidden = true;
    await lister.start();     // 已经拿过的页走内存去重，不会重复发
  }

  // ── 复制联系方式：头部每一条后面的「复制」、侧栏「复制微信」和「商家名片」共用。真发模式没加 --show-contact 时服务给的是打码后的值，不复制 ──
  const wx = cs.find(([k]) => k === '微信')?.[1] || '';
  const NO_CONTACT = '该商家的消息响应率未达标，暂时屏蔽外部联系方式，请在平台内咨询商家';
  /** 复制到剪贴板，成功后提示 okMsg（不给就提示「已复制… 值」） */
  function copyValue(v, label, okMsg) {
    if (!v) { toast(`商家没有留${label}`); return; }
    if (live() && !getStatus()?.show_contact) { toast('真发模式下联系方式已打码，不能复制（启动服务时加 --show-contact 才原样给）'); return; }
    copyText(v).then(() => toast(okMsg || `已复制${label} ${v}`, okMsg ? 3600 : 2200), () => toast('复制失败，请长按号码手动复制'));
  }
  // ── 侧栏两个按钮的闸门，照 MerchantHomeActivity.copyWx() / showShopCarte() → copy() / showCarte()：
  //    closeConcat≠0 屏蔽；没留微信提示；punishCloseConcat==1 让人在平台内咨询。放行返回 true。
  //    App 放行后还会自动关注这家店（没关注过时）并上报一次点击，都是写接口，网页不发；
  //    黑名单提示（black==1）只对登录用户有意义，游客态没有 ──
  function contactGate() {
    if ((Number(info.closeConcat) || 0) !== 0) { toast('该商家因违反平台售后服务规则，当前处于屏蔽状态，暂时无法联系，请谨慎交易', 3600); return false; }
    if (!wx || wx === '无') { toast('商家暂未设置微信'); return false; }
    if (Number(info.punishCloseConcat) === 1) { toast(NO_CONTACT, 3600); return false; }
    return true;
  }
  const COPY_LABEL = { 微信: '微信号', 手机: '手机号', QQ: 'QQ' };
  /** 页面和名片弹层里的「复制」共用；处理了返回 true */
  function copyClick(e) {
    const b = e.target instanceof Element ? e.target.closest('[data-copy]') : null;
    if (!b) return false;
    e.preventDefault();
    if (b.dataset.copyK === '微信' && Number(info.punishCloseConcat) === 1) { toast(NO_CONTACT, 3600); return true; }
    copyValue(b.dataset.copy, COPY_LABEL[b.dataset.copyK] || b.dataset.copyK);
    return true;
  }
  view.addEventListener('click', copyClick);

  // ── 侧栏「复制微信」：MerchantHomeActivity.copyWx() → copy()，复制 user.wxNumber ──
  // 侧栏「商家名片」：MerchantHomeActivity.showShopCarte() → showCarte()。闸门过了以后，App 的主分支是带着商家的
  // 二维码（archies.qrCode）、昵称（archies.nickName）、头像、简介（user.description）、手机、微信、QQ 跳到微信小程序的
  // 名片页（AppletsUtils.turnToAppletsToNewContact → pages/packageA/pages/code/index）；只有城市配置里没有小程序 id
  // （sourceQcSmallId 为空）才退回去复制微信号、提示「打开微信」。首启抓到的配置里小程序 id 是有值的。
  // 网页打不开小程序，就把这张名片直接显示出来；资料都在 store_info 里，不发请求 ──
  let card = null;
  function openCard() {
    if (!contactGate()) return;
    card ??= makeSheet(ctx, '商家名片', copyClick);
    const qr = safeUrl(a.qrCode);
    card.show(html`<div class="card-sheet">
      <button type="button" class="back sheet-x" data-close aria-label="关闭">${icon('close', 18)}</button>
      <div class="card-hd">${img(u.iconUrl || a.iconUrl, '', 'avatar')}
        <div class="card-hd-main"><div class="card-name clamp-1">${pick(name, a.nickName)}</div>${desc ? html`<div class="card-desc clamp-2">${multiline(desc, 2)}</div>` : ''}</div></div>
      ${qr ? html`<div class="card-qr">${img(qr, '商家二维码')}</div>` : html`<div class="card-qr none">该商家没有二维码</div>`}
      ${cs.length ? html`<div class="card-contacts">${cs.map(([k, v]) => html`<div class="contact"><span class="contact-k">${k}</span><span class="contact-v">${v}</span><button type="button" class="contact-copy" data-copy="${v}" data-copy-k="${k}" title="复制${k}">${icon('copy', 13)}<span>复制</span></button></div>`)}</div>` : ''}
      <p class="muted card-tip">App 里点「商家名片」会跳到微信小程序显示这张名片，网页版直接显示。二维码可以右键或长按保存，再用微信扫一扫。</p>
    </div>`);
  }

  // ── 店铺分类（MerchantHomeActivity.lambda$initView$5）：点分类片进分类页；点第一格「全部分类」弹面板列出全部分类，选一个也进分类页 ──
  const types = makeTypeSheet(ctx, id => { location.hash = href('store_label', { uid, label: id }); });

  view.addEventListener('click', e => {
    const t = e.target instanceof Element ? e.target : null;
    if (!t) return;
    const tb = t.closest('[data-tab]');
    if (tb) { switchTab(tb.dataset.tab); return; }
    if (t.closest('[data-alltypes]')) { types.show(labels); return; }
    if (t.closest('#stWx')) {
      if (contactGate()) copyValue(wx, '微信号', '微信号复制成功，请打开微信添加好友，加好友时请备注来自共享货源');
      return;
    }
    if (t.closest('#stCard')) openCard();
  });

  await lister.start();
}

// ───────── 店铺分类页（MerchantHomeSearchTypeActivity + MerchantHomeSearchFragment + MerchantSearchViewModel） ─────────
const SEARCH_HINT = '搜索本店商品';        // strings.xml 的 search_product
/** 「列表」图标（App 的 iconList）：图标库里没有合适的，自己画一个 */
const listIcon = (size = 22) => raw(`<svg class="ic ic-list" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><rect x="3" y="4" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><path d="M13 6.5h8M13 9.5h5M13 16.5h8M13 19.5h5"/></svg>`);

/** 图文显示的一格（item_picture_shop_list，3 列）：封面、张数、视频角标；点图片进详情 */
function picTile(p) {
  const alt = esc(oneLine(p.description || '').slice(0, 30));
  const n = arr(p.pics?.picList).length;
  return html`<a class="ptile" href="${href('detail', { code: p.code })}" aria-label="${alt || '查看货源'}">${img(cover(p), alt)}${
    n ? html`<span class="ptile-num">${n}</span>` : ''}${isVideo(p) ? html`<span class="badge-video" aria-hidden="true">${icon('play', 14)}</span>` : ''}</a>`;
}

export async function storeLabel(view, query, ctx) {
  const uid = String(query.uid || '').trim();
  if (!uid) { mount(view, html`${head('店铺分类')}${empty('缺少商家 uid，打不开这个店铺')}`); return; }
  mount(view, html`${head('店铺分类')}<div class="hlist">${skelH(4)}</div>`);

  // App 进这一页会再取一次 store_info（MerchantSearchViewModel.getStoreInfo），页签就是它返回的 userLabel
  let info;
  try { info = await call('store_info', { uid }); } catch (err) {
    if (ctx.alive()) mount(view, html`${head('店铺分类')}${errorBox(err, 'route')}`);
    return;
  }
  if (!ctx.alive()) return;
  const labels = arr(info?.userLabel).filter(l => l && l.label_id && l.label_name);
  const name = pick('商家', info?.user?.nickName, info?.archies?.nickName);
  if (!labels.length) { mount(view, html`${head(name)}${empty('这家店没有分类')}`); return; }
  document.title = `${name} · 共享货源`;

  // selectLabel 对不上任何分类时停在第一个页签（initFragment 里 selectIndex 的初值是 0）
  let cur = labels.some(l => l.label_id === String(query.label || '')) ? String(query.label) : labels[0].label_id;
  let mode = 'list';                      // showPicCollect 初值 false 是列表；右下角的按钮在列表和图文之间切，按钮上画的是点了会变成的那种
  const render = p => (mode === 'list' ? shopItem(p) : picTile(p));
  const types = makeTypeSheet(ctx, select);
  const tabs = new Map();                 // 分类 id → { id, wrap, items, lister, keyword }。每个页签只在第一次显示时加载（MerchantHomeSearchFragment.isLoadData）
  let busy = false, queued = null;        // 同一个列表不能并发重来（pagedList.start 没有并发保护）：在途时只记下最后一次请求，做完再跑

  mount(view, html`${head(name)}
    <form class="searchbar lab-search" id="slSearch" role="search" autocomplete="off">
      <span class="ic">${icon('search', 18)}</span>
      <input id="slKw" type="search" maxlength="40" placeholder="${SEARCH_HINT}" aria-label="${SEARCH_HINT}">
      <span class="sep" aria-hidden="true"></span><button type="submit" class="go">搜索</button>
    </form>
    <div class="lab-bar">
      <nav class="lab-tabs" role="tablist" aria-label="店铺分类">${labels.map(l => html`<button type="button" class="lab-tab ${l.label_id === cur ? 'on' : ''}" role="tab" aria-selected="${l.label_id === cur}" data-label="${esc(l.label_id)}">${esc(l.label_name)}</button>`)}</nav>
      <button type="button" class="lab-more" id="slMore" aria-label="全部分类" title="全部分类">${icon('down', 20)}</button>
    </div>
    <div id="slBody">${labels.map(l => html`<section class="lab-pane" data-label="${esc(l.label_id)}"${l.label_id === cur ? '' : ' hidden'}>
      <div class="hlist lab-list"></div><div class="sentinel" hidden></div></section>`)}</div>
    <button type="button" class="lab-toggle" id="slToggle" aria-label="切换成图文显示">${icon('image', 22)}<span>图文</span></button>`);
  $$('.lab-pane', view).forEach(w => tabs.set(w.dataset.label, { id: w.dataset.label, wrap: w, items: [], lister: null, keyword: '' }));

  /** 第一次显示某个页签时建它的列表（MerchantHomeSearchFragment.loadData：isLoadData 为真就不再取第一页） */
  function ensure(t) {
    if (t.lister) return;
    t.lister = pagedList({
      list: $('.lab-list', t.wrap), sentinel: $('.sentinel', t.wrap), ctx,
      skeleton: mode === 'list' ? skelH(4) : skeletonCards(9), keyOf: p => p.id, render, emptyText: '这个分类下还没有货源',
      fetchPage: async page => {          // MerchantSearchViewModel.requestProduct：每页 30 条；带关键词时另带 keyWord
        const list = await call('store_products', { uid, label: t.id, page, size: 30, ...(t.keyword ? { keyword: t.keyword } : {}) });
        if (page === 0) t.items = [];
        const got = arr(list);
        t.items.push(...got);
        return got;
      },
    });
  }
  async function load(t) {
    if (busy) { queued = t; return; }
    busy = true;
    try {
      const ok = await t.lister.start();
      const p = $('.state-empty p', t.wrap);
      if (ctx.alive() && !ok && p && t.keyword) p.textContent = `没有搜到「${t.keyword}」相关的货源`;
    } finally {
      busy = false;
      if (queued && ctx.alive()) { const next = queued; queued = null; load(next); }
    }
  }
  function select(id) {                   // 点页签、面板里选分类都走这里（App：setCurrentItem(i, false) → 那一页 loadData()）
    const t = tabs.get(id);
    if (!t) return;
    cur = id;
    $$('.lab-tab', view).forEach(b => { const on = b.dataset.label === id; b.classList.toggle('on', on); b.setAttribute('aria-selected', String(on)); });
    tabs.forEach(x => { x.wrap.hidden = x !== t; });
    history.replaceState(history.state, '', href('store_label', { uid, label: id }));   // 地址跟着页签走；replaceState 不触发路由
    $('.lab-tab.on', view)?.scrollIntoView({ block: 'nearest', inline: 'center' });
    if (!t.lister) { ensure(t); load(t); }
  }
  function toggle() {
    mode = mode === 'list' ? 'pics' : 'list';
    const to = mode === 'list' ? 'pics' : 'list';
    const b = $('#slToggle', view);
    mount(b, html`${to === 'pics' ? icon('image', 22) : listIcon(22)}<span>${to === 'pics' ? '图文' : '列表'}</span>`);
    b.setAttribute('aria-label', `切换成${to === 'pics' ? '图文' : '列表'}显示`);
    tabs.forEach(t => {
      $('.lab-list', t.wrap).classList.toggle('pgrid', mode === 'pics');
      $('.lab-list', t.wrap).classList.toggle('hlist', mode === 'list');
      if (t.items.length) mount($('.lab-list', t.wrap), t.items.map(render));
    });
  }

  $('#slSearch', view).addEventListener('submit', e => {
    e.preventDefault();
    const t = tabs.get(cur);
    t.keyword = $('#slKw', view).value.trim();
    load(t);                              // App：sortLoad(...) → requestProduct(false)：当前页签按关键词重新取第一页，翻页继续带着关键词
  });
  view.addEventListener('click', e => {
    const t = e.target instanceof Element ? e.target : null;
    if (!t) return;
    const tab = t.closest('.lab-tab');
    if (tab) { select(tab.dataset.label); return; }
    if (t.closest('#slMore')) types.show(labels);     // ivAllType：面板里选一个就切到那个页签
    else if (t.closest('#slToggle')) toggle();
  });

  select(cur);                            // 进页面 300 毫秒后加载选中的那一栏（lambda$initFragment$5）
}

// ───────── 商家评价列表（StoreEvaluateListActivity） ─────────
const REV_TYPES = [[0, '全部'], [1, '有图'], [2, '好评']];

function reviewItem(r) {
  const u = r.userVO || {};
  let pics = arr(r.pictureUrlList).map(safeUrl).filter(Boolean);
  if (!pics.length && r.pictureUrl) pics = String(r.pictureUrl).split(',').map(safeUrl).filter(Boolean);
  const goods = arr(r.orderGoodsVO).filter(Boolean);
  const reply = arr(r.appraiseReplyVO).find(Boolean);
  const replyPics = arr(reply?.pictureUrlList).map(safeUrl).filter(Boolean);
  return html`<article class="panel rev-item">
    <div class="rev-hd">${img(u.iconUrl, '', 'avatar')}<span class="rev-name clamp-1">${u.nickName || '匿名买家'}</span><span class="muted">${cnDate(r.createdTime)}</span></div>
    <div class="rev-score">${stars(r.overallScore)}<span class="muted">货物质量 ${s10(r.qualityScore)} · 服务态度 ${s10(r.serviceScore)} · 发货速度 ${s10(r.shipScore)}</span></div>
    ${r.description ? html`<p class="desc-text fold rev-desc">${multiline(r.description)}</p><button type="button" class="link-btn fold-btn" data-fold hidden>展开</button>` : ''}
    ${pics.length ? picGrid(pics) : ''}
    ${goods.length === 1 ? goodsMini(goods[0]) : goods.length > 1 ? html`<div class="goods-row">${goods.map(goodsMini)}</div>` : ''}
    ${reply && (reply.description || replyPics.length) ? html`<div class="rev-reply"><b>商家回复：</b>${multiline(reply.description)}${replyPics.length ? picGrid(replyPics) : ''}</div>` : ''}
  </article>`;
}

export async function reviews(view, query, ctx) {
  const uid = String(query.uid || '').trim();
  if (!uid) { mount(view, html`${head('商家评价')}${empty('缺少商家 uid')}`); return; }
  const type = [1, 2].includes(Number(query.type)) ? Number(query.type) : 0;
  const chips = s => REV_TYPES.map(([k, t]) => {
    const n = !s ? null : k === 1 ? s.pictureNum : k === 2 ? s.overallScoreNum : null;
    const num = n === null || n === undefined || n === '' ? '' : ` ${Math.round(Number(n)) || 0}`;
    return html`<a class="chip ${k === type ? 'on' : ''}" href="${href('reviews', { uid, type: k || '' })}" aria-current="${k === type ? 'page' : 'false'}">${t}${num}</a>`;
  });

  mount(view, html`${head('商家评价')}
    <section class="panel rev-stats" id="rvStats">${lines(2)}</section>
    <div class="chips rev-chips" id="rvChips">${chips(null)}</div>
    <div class="rev-list" id="rvList"></div>
    <div class="sentinel" id="rvMore" hidden></div>`);

  call('appraise_preview', { uid }).then(s => {
    if (!ctx.alive()) return;
    const box = $('#rvStats', view);
    if (!s || typeof s !== 'object') { box.hidden = true; return; }
    mount(box, html`<div class="scores">
        <div><b>${pct(s.overallScoreRate)}</b><span>好评率</span></div>
        <div><b>${score(s.qualityScoreAvg)}</b><span>货物质量</span></div>
        <div><b>${score(s.serviceScoreAvg)}</b><span>服务态度</span></div>
        <div><b>${score(s.shipScoreAvg)}</b><span>发货速度</span></div>
      </div>${Number(s.allNum) > 0 ? html`<p class="muted rev-total">共 ${Number(s.allNum)} 条评价</p>` : ''}`);
    mount($('#rvChips', view), chips(s));
  }).catch(err => { if (ctx.alive()) mount($('#rvStats', view), errorBox(err)); });

  const list = $('#rvList', view);
  list.addEventListener('click', foldClick);
  const lister = pagedList({
    list, sentinel: $('#rvMore', view), ctx,
    skeleton: skelPanels(3), keyOf: r => r.id, render: reviewItem,
    emptyText: type === 1 ? '暂无有图评价' : type === 2 ? '暂无好评' : '暂无评价',
    onCount: () => markFolds(list),
    fetchPage: page => call('store_reviews', { uid, type, page }),
  });
  await lister.start();
}

// ───────── 评价榜单（EvaluateRankActivity） ─────────
/** 「最新」：评价人头像、被评商家名 + 在线状态、商家标签、星级、时间、两行内容、商品小卡 */
function newestItem(r) {
  const u = r.userVO || {};
  const m = r.archivesMouthsVO || {};
  const sid = r.sellerUid || m.uid;
  const mname = merchantName(m) || '商家';
  const tags = arr(m.storeTag).map(t => t && t.name).filter(Boolean).slice(0, 3);
  const g = arr(r.orderGoodsVO).find(Boolean);
  return html`<article class="panel rev-item">
    <div class="rev-hd">${img(u.iconUrl, '', 'avatar ar-av')}
      <div class="row-main">
        <div class="ar-line">${sid ? html`<a class="rev-name clamp-1" href="${href('store', { uid: sid })}">${mname}</a>` : html`<span class="rev-name clamp-1">${mname}</span>`}${u.onlineTime ? html`<span class="online">${u.onlineTime}</span>` : ''}</div>
        ${tags.length ? html`<div class="tags">${tags.map(t => html`<span class="tag">${t}</span>`)}</div>` : ''}
      </div>
    </div>
    <div class="rev-score">${stars(r.overallScore)}<span class="muted">${cnDate(r.createdTime)}</span></div>
    ${r.description ? html`<p class="clamp-2 rev-text">${multiline(r.description, 2)}</p>` : ''}
    ${g ? goodsMini(g) : ''}
  </article>`;
}

/** 「总榜」：名次（前三名金银铜皇冠，其余 04 起）、商家、三项均分、好评率 */
function overallRow(r, n) {
  const m = r.archivesMouthsVO || {};
  const sid = r.sellerUid || m.uid;
  const inner = html`<span class="rank-no ${medal(n)} ${n <= 3 ? 'crown' : ''}" aria-label="第 ${n} 名">${n <= 3 ? icon('crown', 20) : String(n).padStart(2, '0')}</span>
    ${img(m.iconUrl, '', 'avatar')}
    <div class="row-main">
      <div class="row-name clamp-1">${merchantName(m) || '商家'}</div>
      <div class="muted clamp-1">货物质量 ${score(r.qualityScoreAvg)} · 服务态度 ${score(r.serviceScoreAvg)} · 发货速度 ${score(r.shipScoreAvg)}</div>
    </div>
    <div class="rank-rate"><b>${pct(r.overallScoreRate)}</b><span class="muted">好评率</span></div>`;
  return sid ? html`<a class="row" href="${href('store', { uid: sid })}">${inner}</a>` : html`<div class="row">${inner}</div>`;
}

export async function appraiseRank(view, query, ctx) {
  const type = String(query.type) === '1' ? 1 : 0;
  mount(view, html`${head('评价榜单')}
    <nav class="subtabs" role="tablist" aria-label="榜单">
      <a class="subtab ${type === 0 ? 'on' : ''}" role="tab" aria-selected="${type === 0}" href="${href('appraise')}">最新</a>
      <a class="subtab ${type === 1 ? 'on' : ''}" role="tab" aria-selected="${type === 1}" href="${href('appraise', { type: 1 })}">总榜</a>
    </nav>
    <div class="${type ? 'rows' : 'rev-list'}" id="arList"></div>
    <div class="sentinel" id="arMore" hidden></div>`);

  let n = 0;
  const lister = pagedList({
    list: $('#arList', view), sentinel: $('#arMore', view), ctx,
    skeleton: type ? skelRows(6) : skelPanels(3),
    keyOf: r => r.id ?? r.sellerUid ?? r.archivesMouthsVO?.uid,
    render: type ? r => overallRow(r, ++n) : newestItem,
    emptyText: '暂无评价',
    fetchPage: page => call('appraise_list', { type, page }),
  });
  await lister.start();
}
