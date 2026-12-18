/* 关注（docs/web_frontend.md §4.6）
 * 底部三个子页签：我的关注（normal 1）/ 即将到期（3）/ 异常商家（2）；上方「搜索我关注的商家」（带 keyword 时服务端按 normal 0 发）。
 * 数据 follow_list：「我的关注」不带关键词（normal 1）2026-12-15 18:26 电脑发通了（tier 1）；别的页签、带关键词的形态没发过
 * （tier 2），真发模式没开 --allow-unverified 时会 403。游客账号也有关注的商家（实测 1 个），列表为空才显示「暂无数据」。
 * 取消关注、拉黑、提醒Ta 都是写操作：统一提示接口未接入，网页版不调写接口。 */
import { call, getStatus, html, mount, $, href, go, img, merchantName, pagedList, isGuest, API_NOT_CONNECTED, pushHistory, contactLine, oneLine } from '../core.js';
import { icon } from '../icons.js';

const TABS = [[1, '我的关注', 'heart'], [3, '即将到期', 'clock'], [2, '异常商家', 'bell']];
const DAY = 86400000;
const ABNORMAL = { 2: '处罚中', 3: '已冻结' };
const tabHref = (k, keyword = '') => href('follow', { normal: k === 1 ? '' : k, keyword });

/** item_mine_follow：50 圆头像、名字、一行简介（remark，空则 description）；异常 / 到期页多一列状态和按钮 */
function followRow(m, normal) {
  const intro = oneLine(m.remark || m.description);
  let side = '';
  if (normal === 2) {
    const st = ABNORMAL[Number(m.mouthState)] || '已到期';
    side = html`<div class="row-acts"><span class="tag state">${st}</span>
      <span class="act-btn" role="button" data-login="取消关注">取消关注</span>
      <span class="act-btn" role="button" data-login="拉黑">拉黑</span></div>`;
  } else if (normal === 3) {
    const exp = Number(m.expireTime);
    const d = exp > 0 ? Math.ceil((exp - Date.now()) / DAY) : NaN;
    const txt = Number.isFinite(d) ? (d > 0 ? `${d} 天后到期` : '已到期') : '';
    side = html`<div class="row-acts">${txt ? html`<span class="due ${d >= 30 ? 'far' : 'near'}">${txt}</span>` : ''}
      <span class="act-btn" role="button" data-login="提醒Ta">提醒Ta</span></div>`;
  }
  return html`<a class="row" href="${href('store', { uid: m.uid })}">
    ${img(m.iconUrl, '', 'avatar')}
    <div class="row-main">
      <div class="row-name clamp-1">${merchantName(m) || '商家'}</div>
      ${intro ? html`<div class="muted clamp-1">${intro}</div>` : ''}
      ${contactLine(m)}
    </div>
    ${side || icon('right', 16)}
  </a>`;
}

const skelRows = (n = 6) => Array.from({ length: n }, () =>
  html`<div class="row skeleton"><span class="avatar sk sk-av"></span><div class="row-main"><div class="sk sk-l"></div><div class="sk sk-l short"></div></div></div>`);

export async function render(view, query, ctx) {
  const normal = [1, 2, 3].includes(Number(query.normal)) ? Number(query.normal) : 1;
  const keyword = String(query.keyword || '').trim().slice(0, 40);
  const st = getStatus();
  const gated = st?.live && !st?.allow_unverified && (normal !== 1 || keyword !== '');
  const title = keyword ? `「${keyword}」` : TABS.find(([k]) => k === normal)[1];

  mount(view, html`
    <form class="searchbar" id="foSearch" role="search" autocomplete="off">
      <span class="ic">${icon('search', 18)}</span>
      <input type="search" name="keyword" maxlength="40" value="${keyword}" placeholder="搜索我关注的商家" aria-label="搜索我关注的商家">
      <button type="submit" class="go">搜索</button>
    </form>
    ${isGuest() ? html`<p class="muted filter-note guest-note">关注、取消关注：${API_NOT_CONNECTED}</p>` : ''}
    ${gated ? html`<p class="muted filter-note">这个列表电脑还没发过（只有「我的关注」不带关键词的发通过）；真发模式下要在启动时加 --allow-unverified 才会放行。</p>` : ''}
    <div class="section-hd"><span>${title}</span><small id="foCount"></small></div>
    <div class="rows" id="foList"></div>
    <div class="sentinel" id="foMore" hidden></div>
    <nav class="followbar" aria-label="关注分类"><div class="wrap">${TABS.map(([k, t, ic]) => {
      const on = !keyword && k === normal;
      return html`<a class="fb-tab ${on ? 'on' : ''}" href="${tabHref(k)}" aria-current="${on ? 'page' : 'false'}">${icon(ic, 20)}<span>${t}</span><i class="fb-dot" data-dot="${k}" hidden></i></a>`;
    })}</div></nav>`);

  const form = $('#foSearch', view);
  form.addEventListener('submit', e => {
    e.preventDefault();
    const w = String(form.elements.keyword.value || '').trim().slice(0, 40);
    if (w) pushHistory(w, 'follow');
    if (w === keyword) ctx.reload(); else go('follow', { normal: normal === 1 ? '' : normal, keyword: w });
  });

  // 子页签红点：照 App（FocusFragmentV2 打开时各查一次「即将到期」「异常商家」有没有数据）；
  // 同一页内走内存去重，切过去不会重发。2026-12-16 起真发模式也照 App 查
  for (const k of [3, 2]) {
    call('follow_list', { normal: k, page: 0 }).then(list => {
      if (ctx.alive() && Array.isArray(list) && list.length) $(`[data-dot="${k}"]`, view).hidden = false;
    }).catch(() => { /* 红点可有可无 */ });
  }

  const lister = pagedList({
    list: $('#foList', view), sentinel: $('#foMore', view), ctx,
    skeleton: skelRows(6), keyOf: m => m.uid, render: m => followRow(m, keyword ? 0 : normal),
    emptyText: '暂无数据',
    onCount: n => { $('#foCount', view).textContent = n ? `已加载 ${n} 个` : ''; },
    fetchPage: page => call('follow_list', keyword ? { keyword, page } : { normal, page }),
  });
  await lister.start();
}
