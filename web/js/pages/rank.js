/* 榜单（docs/web_frontend.md §4.5）
 * 顶部「搜索商家」条 → 分类条（同商户页，选中后带 typeId）→ 六个子页签 → 一列名次行（layout_user_card_rank）。
 * 数据 rank_merchants(source, page, typeId?)：「担保排行」不带分类（source 8）2026-12-15 18:26 电脑发通了（tier 1）；
 * 别的榜单、带分类 / 人群的形态没发过（tier 2），真发模式没开 --allow-unverified 时服务会 403。 */
import { call, getStatus, html, mount, $, href, img, merchantName, pagedList, contactLine } from '../core.js';
import { icon } from '../icons.js';
import { typeItems, typeStrip, stripSkeleton } from './shop.js';

// 子页签顺序照 App：担保排行 / 回复速度 / 发货速度 / 退货款率 / 本月销量 / 入驻时长
const TABS = [[8, '担保排行'], [10, '回复速度'], [9, '发货速度'], [11, '退货款率'], [5, '本月销量'], [7, '入驻时长']];
const VIEW = { 9: ['发货速度', 'shipFastView', 'shipFast'], 10: ['回复速度', 'replyFastView', 'replyFast'], 11: ['退货款率', 'returnRateView', 'returnRate'] };
const arr = v => (Array.isArray(v) ? v : []);
const filled = v => v !== null && v !== undefined && String(v).trim() !== '';

/** 名次行下面那一行，随榜单变 */
function metric(m, source) {
  if (source === 5) return filled(m.mouthSale) ? `月销 ${m.mouthSale}` : '';
  // 入驻时长：App 适配器传的是 deadline。2026-12-15 真实数据实测：30 个商家的 deadline 都有值、量级是几十（月），durationNum 全是 0。
  // 万一拿到的是毫秒时间戳（大于 10 万），按时间戳换算成月
  const raw = [m.deadline, m.durationNum].map(Number).find(x => x > 0) || 0;
  const months = raw > 100000 ? Math.max(0, Math.round((Date.now() - raw) / (30.44 * 86400000))) : raw;
  if (source === 7) return months ? `入驻 ${months} 个月` : '';
  // 担保排行：先看 guarantee 标志；t=1 的标签名上面那排已经显示，这里不再重复
  if (source === 8) return Number(m.guarantee) > 0 ? '担保商家' : '';
  const v = VIEW[source];
  if (!v) return '';
  const val = filled(m[v[1]]) ? m[v[1]] : filled(m[v[2]]) ? m[v[2]] : '';
  return val === '' ? '' : `${v[0]} ${val}`;
}

/** 前三名金银铜皇冠，其余「04」起；标签颜色按 t：0 会员、1 担保、3 年份，其余灰 */
function rankRow(m, n, source) {
  const tags = arr(m.storeTag).filter(t => t && t.name).slice(0, 4);
  const line = metric(m, source);
  const tcls = t => ([0, 1, 3].includes(Number(t.t)) ? `t${Number(t.t)}` : '');
  return html`<a class="row" href="${href('store', { uid: m.uid })}">
    <span class="rank-no ${n <= 3 ? `n${n} crown` : ''}" aria-label="第 ${n} 名">${n <= 3 ? icon('crown', 20) : String(n).padStart(2, '0')}</span>
    ${img(m.iconUrl, '', 'avatar')}
    <div class="row-main">
      <div class="row-name clamp-1">${merchantName(m) || '商家'}</div>
      ${tags.length ? html`<div class="tags">${tags.map(t => html`<span class="tag ${tcls(t)}">${t.name}</span>`)}</div>` : ''}
      ${contactLine(m)}
      ${line ? html`<div class="muted clamp-1 rank-metric">${line}</div>` : ''}
    </div>
    ${icon('right', 16)}
  </a>`;
}

const skelRows = (n = 8) => Array.from({ length: n }, () =>
  html`<div class="row skeleton"><span class="rank-no"></span><span class="avatar sk sk-av"></span><div class="row-main"><div class="sk sk-l"></div><div class="sk sk-l short"></div></div></div>`);

export async function render(view, query, ctx) {
  const source = TABS.some(([k]) => k === Number(query.source)) ? Number(query.source) : 8;
  const typeId = String(query.type ?? '').trim();
  const link = (s, t) => href('rank', { source: s === 8 ? '' : s, type: t });
  const st = getStatus();
  // 只有「担保排行」不带分类的形态电脑发过；别的榜单、带分类的是 tier 2
  const gated = st?.live && !st?.allow_unverified && !(source === 8 && typeId === '');

  mount(view, html`
    <a class="searchbar searchbar-link" href="${href('msearch', { ktype: 1 })}">${icon('search', 18)}<span>搜索商家</span></a>
    <nav class="typestrip" id="rkTypes" aria-label="商家分类">${stripSkeleton()}</nav>
    <nav class="subtabs" role="tablist" aria-label="榜单">${TABS.map(([k, t]) =>
      html`<a class="subtab ${k === source ? 'on' : ''}" role="tab" aria-selected="${k === source}" href="${link(k, typeId)}">${t}</a>`)}</nav>
    ${gated ? html`<p class="muted filter-note">这个榜单电脑还没发过（只有「担保排行」不带分类的发通过）；真发模式下要在启动时加 --allow-unverified 才会放行。</p>` : ''}
    <div class="rows" id="rkList"></div>
    <div class="sentinel" id="rkMore" hidden></div>`);
  $('.subtab.on', view)?.scrollIntoView({ block: 'nearest', inline: 'center' });

  const strip = $('#rkTypes', view);
  call('all_types').then(t => {
    if (!ctx.alive()) return;
    const items = typeItems(t);
    if (!items.length) { strip.hidden = true; return; }
    mount(strip, typeStrip(items, typeId, id => link(source, id)));
    $('.ts.on', strip)?.scrollIntoView({ block: 'nearest', inline: 'center' });
  }).catch(() => { if (ctx.alive()) strip.hidden = true; });

  // 本地服务要求 typeId 是字符串（字母、数字、下划线、逗号、横线），按原样传；不合规的直接忽略
  const tid = /^[\w,-]{1,40}$/.test(typeId) ? typeId : '';
  let n = 0;
  const lister = pagedList({
    list: $('#rkList', view), sentinel: $('#rkMore', view), ctx,
    skeleton: skelRows(8), keyOf: m => m.uid, render: m => rankRow(m, ++n, source),
    emptyText: '暂无上榜商家',
    fetchPage: page => call('rank_merchants', tid !== '' ? { source, page, typeId: tid } : { source, page }),
  });
  await lister.start();
}
