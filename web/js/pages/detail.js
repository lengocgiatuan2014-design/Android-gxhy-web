/* 商品详情（docs/web_frontend.md §4.8）
 * 主数据 product_detail(pid=货号)；商家卡直接用回包里的 archies，不再单独调 store_info（App 这里会另发一条店铺信息，内容商家卡里都有）。
 * 最近购买 recent_sales(goods=货号)、推荐 product_recommend(pid=货源 32 位 id)：App 是拿到详情后立刻自动加载，网页照做（2026-12-16 用户要求）；
 * 规格 goods_spec(goods=货号) 是点了才加载，和 App 一样：点「加货车」「立即购买」或规格那一行都会先弹出规格弹层，
 * 弹层里的「加进货车」「立即购买」才要求登录。未接入的操作统一提示接口未接入，不调写接口（§7.5）。 */
import {
  call, html, mount, $, $$, href, img, safeUrl, price, ago, fullTime, cnDate, maskName,
  merchantName, cover, isVideo, freeShip, stars, empty, errorBox, toast, multiline, textLines,
} from '../core.js';
import { icon } from '../icons.js';
import { productCard } from './find.js';

const arr = v => (Array.isArray(v) ? v : []);
const pct = v => { const n = Number(v); return Number.isFinite(n) && n > 0 ? `${Math.round(n * 1000) / 10}%` : '—'; };
const score = v => { const n = Number(v); return Number.isFinite(n) && n > 0 ? String(Math.round(n * 10) / 10) : '—'; };
/** 购买记录里的时间，照 CommonUtils.getFormatTime：30 天内是「1分钟内 / N分钟前 / N小时前 / N天前」，
 *  更早是「yyyy年MM月dd日」，和今年同一年就只显示「MM月dd日」 */
function buyTime(t) {
  if (t === null || t === undefined || t === '') return '';
  if (!/^\d{10,}$/.test(String(t))) return String(t);
  const n = Number(t);
  const diff = Date.now() - n;
  const MIN = 60000, HOUR = 3600000, DAY = 86400000;
  if (diff < 30 * DAY) {
    if (diff < MIN) return '1分钟内';
    if (diff < HOUR) return `${Math.floor(diff / MIN)}分钟前`;
    if (diff < DAY) return `${Math.floor(diff / HOUR)}小时前`;
    return `${Math.floor(diff / DAY)}天前`;
  }
  const d = new Date(n);
  const md = `${d.getMonth() + 1}月${d.getDate()}日`;
  return d.getFullYear() === new Date().getFullYear() ? md : `${d.getFullYear()}年${md}`;
}
/** 一条购买记录（item_buy_list_layout）：20dp 头像、打码的买家名（52dp 宽）、规格、时间 */
const saleRow = s => html`<div class="sales-row">${img(s.icon, '', 'avatar')}<span class="clamp-1">${maskName(s.nick_name)}</span><span class="clamp-1">${s.specInfo || ''}</span><span class="sales-time">${buyTime(s.createTime)}</span></div>`;
const lines = (n = 2) => Array.from({ length: n }, (_, i) => html`<div class="sk sk-l ${i === n - 1 ? 'short' : ''}"></div>`);

// ───────── 片段 ─────────
const head = () => html`<div class="pagehd detail-hd">
  <button type="button" class="back" data-back aria-label="返回">${icon('back', 18)}</button>
  <h1>商品详情</h1>
  <span class="hd-right">
    <button type="button" class="back" id="dShare" aria-label="复制链接">${icon('share', 18)}</button>
    <button type="button" class="back" data-toast="举报、纠错等操作需要在 App 里使用" aria-label="更多">${icon('more', 18)}</button>
  </span>
</div>`;

/** 图集：mediaType===1 时换成视频播放器（videoList[0]，封面用第一张图） */
function gallery(p) {
  const pics = arr(p.pics?.picList).map(safeUrl).filter(Boolean);
  if (isVideo(p)) {
    const v = safeUrl(p.pics?.videoList?.[0]);
    if (v) return html`<div class="gallery"><video controls playsinline preload="metadata" src="${v}" poster="${pics[0] || ''}"></video></div>`;
  }
  if (!pics.length) return html`<div class="gallery"><div class="gallery-track"><span class="img-broken"></span></div></div>`;
  const many = pics.length > 1;
  return html`<div class="gallery">
    <div class="gallery-main">
      <div class="gallery-track" id="dTrack">${pics.map((u, i) => img(u, `第 ${i + 1} 张`))}</div>
      ${many ? html`<span class="gallery-count" id="dCnt">1/${pics.length}</span>` : ''}
    </div>
    ${many ? html`<div class="gallery-thumbs" id="dThumbs">${pics.map((u, i) =>
      html`<button type="button" class="${i === 0 ? 'on' : ''}" data-i="${i}" aria-label="看第 ${i + 1} 张">${img(u, '')}</button>`)}</div>` : ''}
  </div>`;
}

/** 商家卡（layout_user_card）：店招背景、头像、名字、onlineTime、标签；点了进商家主页 */
function storeCard(a, p, uid) {
  const tags = arr(a.storeTag).map(t => t && t.name).filter(Boolean).slice(0, 4);
  const bg = safeUrl(a.archivesBack);
  return html`<a class="store-card" href="${href('store', { uid })}">
    ${bg ? html`<img class="store-bg" src="${bg}" alt="" loading="lazy">` : ''}
    ${img(a.iconUrl, '', 'avatar')}
    <div class="row-main">
      <div class="row-name clamp-1">${merchantName(a) || '商家'}</div>
      ${p.onlineTime ? html`<div class="store-online">${p.onlineTime}</div>` : ''}
      ${tags.length ? html`<div class="tags">${tags.map(t => html`<span class="tag">${t}</span>`)}</div>` : ''}
    </div>
    ${icon('right', 18)}
  </a>`;
}

/** 评价预览一条：星级、日期、内容、商品小图与实付价 */
function reviewMini(r, uid) {
  const g = arr(r.orderGoodsVO)[0];
  const pp = price(g?.payPrice);
  return html`<a class="review-mini" href="${href('reviews', { uid })}">
    <div class="review-top">${stars(r.overallScore)}<span class="muted">${cnDate(r.createdTime)}</span></div>
    ${r.description ? html`<p class="clamp-2">${multiline(r.description, 2)}</p>` : ''}
    ${g ? html`<div class="review-goods">${img(g.goodsImage, '', 'rg-img')}<span class="clamp-1 muted">${g.goodsName || ''}</span>${pp ? html`<span class="price">${pp}</span>` : ''}</div>` : ''}
  </a>`;
}

/** 次要区块：先放骨架屏，自动加载；失败了在区块里显示原因 */
function section(body, load, ctx, skeleton = lines(2)) {
  mount(body, skeleton);
  load().catch(err => { if (ctx.alive()) mount(body, errorBox(err)); });
}

// ───────── 页面 ─────────
export async function render(view, query, ctx) {
  const code = String(query.code || '').trim();
  if (!code) { mount(view, html`${head()}${empty('缺少货号，打不开这个商品')}`); return; }

  mount(view, html`${head()}<div class="detail">
    <div class="gallery sk" style="aspect-ratio:1/1"></div>
    <div class="detail-side"><div class="panel">${lines(4)}</div><div class="panel">${lines(2)}</div></div>
  </div>`);

  // 新点击对应独立缓存；只有浏览器返回这一条历史记录时才复用。
  const { visit } = ctx;
  const read = (endpoint, params) => call(endpoint, params, { cache: visit.cache });
  let d;
  try { d = await read('product_detail', { pid: code }); } catch (err) {
    if (ctx.alive()) mount(view, html`${head()}${errorBox(err, 'route')}`);
    return;
  }
  if (!ctx.alive()) return;
  const p = d?.product;
  if (!p) { mount(view, html`${head()}${empty('商品不存在或已下架')}`); return; }

  const a = d.archies || {};
  const uid = p.holder || p.parentId || a.uid || '';
  // 推荐请求的 pid 只认详情接口返回的 product.id：App 进这一页只带货号（initData 的 product_code），拿到详情后在回调里
  // getRecommend(mMerchantProduct.getId())。原来写成 query.id || p.id，链接里的 id 和详情对不上时就会拿别的货源去查推荐（2026-12-16 改）
  const pid = String(p.id || '').trim();
  const pr = price(p.price);
  const canBuy = !!pr && Number(p.isOpenCloudPayment) === 1;
  // serviceName 和 termName 常常是同一个词（如「7天包换」），去重后再用「·」连起来
  const assure = [...new Set([
    ...arr(a.storeTag).filter(t => t && Number(t.t) === 1).map(t => t.name),
    freeShip(p) ? '包邮' : '', p.serviceName, p.termName,
  ].map(s => String(s ?? '').trim()).filter(Boolean))];
  const attrs = arr(p.attrV2)
    .flatMap(o => (o && typeof o === 'object' ? Object.entries(o) : []))
    .filter(([k, v]) => k && v !== null && v !== '' && typeof v !== 'object');
  const st = d.storeAppraiseStatistics;
  const rv = arr(d.storeAppraise)[0];
  const upd = p.createdTime ? `${ago(p.createdTime)}更新` : '';
  const brief = textLines(p.description)[0] || '';
  document.title = `${(brief.length > 20 ? `${brief.slice(0, 20)}…` : brief) || '商品详情'} · 共享货源`;

  mount(view, html`${head()}<div class="detail">
    <div class="detail-media">${gallery(p)}</div>
    <div class="detail-side">
      <section class="panel detail-info">
        <div class="detail-price">
          ${pr ? html`<span class="price lg">${pr}</span>` : html`<span class="muted">价格请咨询商家</span>`}
          ${upd ? html`<button type="button" class="updated" id="dTime" data-a="${upd}" data-b="${fullTime(p.createdTime)}" title="点一下切换完整时间">${upd}</button>` : ''}
        </div>
        <div class="desc-text fold" id="dDesc">${freeShip(p) ? html`<span class="free-ship">包邮</span>` : ''}${multiline(p.description)}</div>
        <button type="button" class="link-btn fold-btn" id="dFold" hidden><span>展开</span>${icon('down', 14)}</button>
        ${assure.length ? html`<div class="assure">${icon('shield', 15)}<span>${assure.join(' · ')}</span></div>` : ''}
        <button type="button" class="spec-entry" id="dSpec"><span class="muted">规格</span><span>查看可选规格</span>${icon('right', 16)}</button>
      </section>
      ${uid || a.nickName ? storeCard(a, p, uid) : ''}
      ${attrs.length ? html`<section class="panel"><dl class="attrs">${attrs.map(([k, v]) => html`<div><dt>${k}</dt><dd>${v}</dd></div>`)}</dl></section>` : ''}
      <section class="panel" id="dSales" hidden><div class="section-hd"><span>最近购买</span></div><div class="sec-body"></div></section>
      ${st || rv ? html`<section class="panel">
        <div class="section-hd"><span>店铺评分</span>${uid ? html`<a class="link-btn" href="${href('reviews', { uid })}"><span>全部评价</span>${icon('right', 14)}</a>` : ''}</div>
        ${st ? html`<div class="scores">
          <div><b>${pct(st.overallScoreRate)}</b><span>好评率</span></div>
          <div><b>${score(st.qualityScoreAvg)}</b><span>货物质量</span></div>
          <div><b>${score(st.serviceScoreAvg)}</b><span>服务态度</span></div>
          <div><b>${score(st.shipScoreAvg)}</b><span>发货速度</span></div></div>` : ''}
        ${rv ? reviewMini(rv, uid) : ''}
      </section>` : ''}
    </div>
    ${pid ? html`<section class="full" id="dRec" hidden><div class="section-hd"><span>推荐</span></div><div class="feed sec-body"></div></section>` : ''}
    <p class="code-bar full">货号 ${p.code || code}</p>
  </div>
  <div class="actionbar"><div class="wrap">
    ${uid ? html`<a class="ab-ic" href="${href('store', { uid })}">${icon('grid', 20)}<span>店铺</span></a>` : ''}
    <button type="button" class="ab-ic" data-login="收藏">${icon('heart', 20)}<span>${Number(d.hasCollect) === 1 ? '已收藏' : '收藏'}</span></button>
    ${canBuy
      ? html`<button type="button" class="ab-ic" data-login="咨询">${icon('chat', 20)}<span>咨询</span></button>
        <button type="button" class="btn btn-ghost" id="dAddCart">加货车</button>
        <button type="button" class="btn" id="dBuy">立即购买</button>`
      : html`<button type="button" class="btn btn-ghost" data-login="如何交易">如何交易</button>
        <button type="button" class="btn" data-login="联系商家">联系商家</button>`}
  </div></div>`);

  wireGallery(view, ctx);
  wireInfo(view, ctx);
  const sheet = specSheet(p, code, ctx, read);
  view.addEventListener('click', e => {
    const t = e.target instanceof Element ? e.target : null;
    if (!t) return;
    // 和 App 一样：「加货车」「立即购买」先弹规格（BuyDialogUtils.showBuyDialog，打开时不查登录），
    // 弹层里的「加进货车」「立即购买」才提示接口未接入
    if (t.closest('#dSpec, #dAddCart, #dBuy')) { sheet.open(); return; }
    if (t.closest('#dShare')) {
      navigator.clipboard?.writeText(location.href).then(() => toast('已复制链接'), () => toast('复制失败，请手动复制地址栏'));
    }
  });

  // 最近购买：照 ShoppingDetailsActivity.getBuyList()——这一块默认不显示，拿到记录才显示；没有记录 App 就让它一直藏着
  //（2026-12-16 用户截图里网页显示了「最近购买(0) 暂无购买记录」，App 没有这种状态）。请求出错时这里改为显示原因：
  // 额度用完、服务停下时要看得到。App 的标题行还有一个箭头，点了进「购买记录」整页（BuyListActivity，每页 30 条），
  // 网页没有这一页：那个分页形态电脑没发过
  const sales = $('#dSales', view);
  section($('.sec-body', sales), async () => {
    let r;
    try { r = await read('recent_sales', { goods: p.code || code }); }
    catch (err) { if (ctx.alive()) sales.hidden = false; throw err; }
    if (!ctx.alive()) return;
    const list = arr(r?.list);
    if (!list.length) return;
    sales.hidden = false;
    $('.section-hd span', sales).textContent = `最近购买(${Number(r?.total) || list.length})`;
    mount($('.sec-body', sales), html`<div class="sales">${list.map(saleRow)}</div>`);
  }, ctx);

  const rec = $('#dRec', view);
  if (rec) {
    // 只渲染可打开的货号，保留服务端顺序、数量和当前商品。空列表和失败不占位。
    read('product_recommend', { pid }).then(data => {
      if (!ctx.alive()) return;
      const items = arr(data).filter(x => x?.code);
      if (!items.length) return;
      mount($('.sec-body', rec), items.map(productCard));
      rec.hidden = false;
      wirePreview(rec, '.card-img img', ctx);
    }, () => { /* App 隐藏推荐区域；全局状态栏仍会提示服务停止。 */ });
  }
}

// ───────── 交互 ─────────
// 主图看同一商品的图集，推荐图浏览这一组封面；点推荐文字仍进入商品详情。
function wirePreview(root, selector, ctx) {
  const images = $$(selector, root);
  if (!images.length) return;
  let dialog;
  function show(image) {
    const pictures = images.filter(el => el.hasAttribute('src'));
    let pos = pictures.indexOf(image);
    if (pos < 0) return;
    dialog = document.createElement('dialog');
    dialog.className = 'photo-viewer';
    dialog.setAttribute('aria-label', '查看大图');
    mount(dialog, html`<div class="photo-stage"><img alt=""></div>
      <div class="photo-tools">
        <button type="button" data-step="-1" aria-label="上一张">${icon('back')}</button>
        <span aria-live="polite"></span>
        <button type="button" data-step="1" aria-label="下一张">${icon('right')}</button>
        <button type="button" data-zoom>放大</button>
        <button type="button" data-close aria-label="关闭大图">${icon('close')}</button>
      </div>`);
    document.body.appendChild(dialog);
    const stage = $('.photo-stage', dialog), photo = $('img', stage), zoom = $('[data-zoom]', dialog);
    const setZoom = on => {
      stage.classList.toggle('zoom', on);
      zoom.textContent = on ? '还原' : '放大';
      stage.scrollTo((stage.scrollWidth - stage.clientWidth) / 2, (stage.scrollHeight - stage.clientHeight) / 2);
    };
    function step(delta) {
      pos = (pos + delta + pictures.length) % pictures.length;
      photo.src = pictures[pos].src;
      photo.alt = pictures[pos].alt || `第 ${pos + 1} 张`;
      $('.photo-tools span', dialog).textContent = `${pos + 1} / ${pictures.length}`;
      setZoom(false);
    }
    for (const btn of $$('[data-step]', dialog)) {
      btn.hidden = pictures.length === 1;
      btn.onclick = () => step(Number(btn.dataset.step));
    }
    photo.onclick = zoom.onclick = () => setZoom(!stage.classList.contains('zoom'));
    $('[data-close]', dialog).onclick = () => dialog.close();
    dialog.onkeydown = e => {
      if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
        e.preventDefault();
        step(e.key === 'ArrowLeft' ? -1 : 1);
      }
    };
    dialog.onclose = e => e.currentTarget.remove();
    dialog.showModal();
    step(0);
  }
  for (const image of images) {
    image.tabIndex = 0;
    image.setAttribute('role', 'button');
    image.setAttribute('aria-label', `查看大图 ${image.alt}`);
    image.addEventListener('click', e => {
      if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || !image.hasAttribute('src')) return;
      e.preventDefault();
      show(image);
    });
    image.addEventListener('keydown', e => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); show(image); }
    });
  }
  ctx.onCleanup(() => dialog?.remove());
}

function wireGallery(view, ctx) {
  const track = $('#dTrack', view);
  if (!track) return;
  wirePreview(track, 'img', ctx);
  const n = track.children.length;
  const { visit } = ctx;
  if (visit.photo) track.scrollLeft = visit.photo * track.clientWidth;
  const cnt = $('#dCnt', view);
  const thumbs = $$('#dThumbs button', view);
  let raf = 0;
  track.addEventListener('scroll', () => {
    cancelAnimationFrame(raf);
    raf = requestAnimationFrame(() => {
      const i = Math.min(n - 1, Math.round(track.scrollLeft / Math.max(1, track.clientWidth)));
      visit.photo = i;
      if (cnt) cnt.textContent = `${i + 1}/${n}`;
      thumbs.forEach((b, k) => b.classList.toggle('on', k === i));
    });
  }, { passive: true });
  ctx.onCleanup(() => cancelAnimationFrame(raf));
  $('#dThumbs', view)?.addEventListener('click', e => {
    const b = e.target instanceof Element ? e.target.closest('[data-i]') : null;
    if (b) track.scrollTo({ left: Number(b.dataset.i) * track.clientWidth, behavior: 'smooth' });
  });
}

function wireInfo(view, ctx) {
  const time = $('#dTime', view);
  time?.addEventListener('click', () => {
    time.textContent = time.textContent === time.dataset.a ? time.dataset.b : time.dataset.a;
  });
  const desc = $('#dDesc', view);
  const fold = $('#dFold', view);
  const { visit } = ctx;
  const update = () => {
    const open = !!visit.expanded;
    desc.classList.toggle('fold', !open);
    fold.hidden = !open && desc.scrollHeight <= desc.clientHeight + 2;
    $('span', fold).textContent = open ? '收起' : '展开';
    fold.classList.toggle('open', open);
    fold.setAttribute('aria-expanded', String(open));
  };
  update();
  const observer = new ResizeObserver(update);
  observer.observe(desc);
  ctx.onCleanup(() => observer.disconnect());
  fold.addEventListener('click', () => { visit.expanded = !visit.expanded; update(); });
}

/** 规格弹窗（只读）：封面、价格、「已选 + 规格名」/「无规格」、数量、规格 chip（只显示 specName） */
function specSheet(p, code, ctx, read) {
  let mask = null;
  let state = 'idle';          // idle | loading | ok | error
  let spec = [];
  let pic = '';
  let errMsg = '';
  let sel = 0;
  let qty = 1;

  const paint = () => {
    const pr = price(p.price);
    const chosen = state === 'error' ? '未能获取规格' : state !== 'ok' ? '规格加载中…'
      : spec.length ? `已选 ${spec[sel].specName}` : '无规格';
    mount(mask, html`<div class="sheet">
      <div class="spec-head">
        ${img(pic || cover(p), '', 'spec-cover')}
        <div class="row-main">${pr ? html`<span class="price lg">${pr}</span>` : ''}<span class="muted">${chosen}</span></div>
        <button type="button" class="back" data-close aria-label="关闭">${icon('close', 18)}</button>
      </div>
      ${state === 'error' ? html`<p class="muted" role="alert">规格加载失败：${errMsg}</p>
        <button type="button" class="btn btn-ghost" data-retry-spec>重试</button>` : ''}
      ${spec.length ? html`<div class="section-hd"><span>规格</span></div>
        <div class="spec-grid">${spec.map((s, i) => html`<button type="button" class="kw ${i === sel ? 'on' : ''}" data-sel="${i}">${s.specName}</button>`)}</div>` : ''}
      ${state === 'ok' ? html`<div class="spec-qty"><span>数量</span>
        <span class="stepper"><button type="button" data-q="-1" aria-label="减少">−</button><span>${qty}</span><button type="button" data-q="1" aria-label="增加">+</button></span></div>
      <div class="filter-actions">
        <button type="button" class="btn btn-ghost" data-login="加进货车">加进货车</button>
        <button type="button" class="btn" data-login="立即购买">立即购买</button>
      </div>` : ''}
    </div>`);
  };

  const close = () => mask?.classList.remove('show');

  async function load() {
    state = 'loading';
    paint();
    try {
      const d = await read('goods_spec', { goods: p.code || code });
      spec = arr(d?.goodsSpec).filter(s => s && s.specName);
      pic = safeUrl(d?.picUrl);
      state = 'ok';
    } catch (err) {
      state = 'error';
      errMsg = err.message;
    }
    if (ctx.alive() && mask) paint();
  }

  function open() {
    if (!mask) {
      mask = document.createElement('div');
      mask.className = 'mask';
      mask.setAttribute('role', 'dialog');
      mask.setAttribute('aria-modal', 'true');
      mask.setAttribute('aria-label', '选择规格');
      document.body.appendChild(mask);
      mask.addEventListener('click', e => {
        const t = e.target instanceof Element ? e.target : null;
        if (!t) return;
        if (t === mask || t.closest('[data-close]')) { close(); return; }
        if (t.closest('[data-retry-spec]') && state === 'error') { load(); return; }
        const s = t.closest('[data-sel]');
        if (s) { sel = Number(s.dataset.sel) || 0; paint(); return; }
        const q = t.closest('[data-q]');
        if (q) { qty = Math.max(1, Math.min(99, qty + Number(q.dataset.q))); paint(); }
      });
      ctx.onCleanup(() => { mask?.remove(); mask = null; });
    }
    paint();
    requestAnimationFrame(() => mask?.classList.add('show'));
    if (state === 'idle' || state === 'error') load();
  }

  return { open, close };
}
