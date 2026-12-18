/* 消息、系统消息、订单通知、我的（docs/web_frontend.md §4.7）
 * chat：照 App 的 MessageFragment。最上面是「官方通知」「订单通知」两行（item_conv_list_head），各取一次数据：
 *       官方通知 system_notices 取最新一条（列表为空时整行不显示，App 同）；订单通知用 unread_count（count > 0 带红点，createTime > 0 才显示时间）。
 *       再往下在 App 里是按「全部 / 咨询 / 求购」筛选的环信会话列表——那是 App 的本地数据，网页读不到，这里只放一行说明。
 *       官方通知那行的红点只在 App 收到推送时才亮（MyJPushReceiver），网页没有推送，不显示。
 * notices：系统消息列表（SystemNotificationActivity），每页 30 条，点一条打开它的链接（App 里是 WebViewActivity）。
 * orderNotices：订单通知列表（OrderNotificationActivity）；游客态多半是空的，有数据时的行样式照 OrderNotificationAdapter，没用真实数据看过。
 * me：账号信息、订单四宫格、功能中心尚未接入；
 *     服务不把游客账号的昵称、账号名给页面。网页版另加一块运行状态和几个只读入口。 */
import { call, getStatus, loadStatus, html, mount, $, href, API_NOT_CONNECTED, toast, listTime, pagedList, safeUrl, img, multiline } from '../core.js';
import { icon } from '../icons.js';

const head = title => html`<div class="pagehd">
  <button type="button" class="back" data-back aria-label="返回">${icon('back', 18)}</button><h1 class="clamp-1">${title}</h1></div>`;

// ───────── 消息 ─────────
// item_conv_list_head 的两行：82 高、左右各留 15、圆角底图 bg_rank_list、50 的圆图标、13 的标题、12 的灰色副标题、右侧 11 的时间和红点
const noticeRow = (id, ic, title, sub, to) => html`<a class="notice-row" id="${id}" href="${to}" hidden>
    <img class="notice-ic" src="${ic}" alt="">
    <span class="notice-main"><span class="notice-title">${title}</span><span class="notice-sub clamp-1">${sub}</span></span>
    <span class="notice-side"><span class="notice-time"></span><i class="notice-dot" hidden></i></span>
  </a>`;

export async function chat(view, query, ctx) {
  mount(view, html`
    ${noticeRow('chNotice', '/img/icon_message_gxhy.png', '官方通知', '', href('notices'))}
    ${noticeRow('chOrder', '/img/icon_message_older.png', '订单通知', '发货/退货和物流异常通知', href('order_notices'))}
    <section class="panel chat-note">
      <p>会话列表</p><span class="muted">${API_NOT_CONNECTED}</span>
    </section>`);

  // MessageFragment.requestMsg：pageIndex 0、pageSize 1、type 0；取回来是空列表就把整行藏起来
  call('system_notices', { size: 1 }).then(list => {
    if (!ctx.alive() || !Array.isArray(list) || !list.length) return;
    const row = $('#chNotice', view);
    $('.notice-sub', row).textContent = list[0].title || '';
    $('.notice-time', row).textContent = listTime(list[0].createTime);
    row.hidden = false;
  }).catch(err => {
    if (!ctx.alive()) return;
    const row = $('#chNotice', view);
    // 本地服务是加这个接口之前起的进程时，它回的是「不认识的接口」——照实说；别的错误原样显示
    $('.notice-sub', row).textContent = /不认识的接口/.test(err.message) ? '本地服务重启后可用' : `通知暂时拿不到：${err.message}`;
    row.hidden = false;
  });
  // MessageFragment.getMarketUnReadOrderMsgCount：createTime > 0 才显示时间，count > 0 才显示红点
  call('unread_count').then(d => {
    if (!ctx.alive()) return;
    const row = $('#chOrder', view);
    $('.notice-time', row).textContent = listTime(d?.createTime);
    $('.notice-dot', row).hidden = !(Number(d?.count) > 0);
    row.hidden = false;
  }).catch(() => { if (ctx.alive()) $('#chOrder', view).hidden = false; });
}

// ───────── 系统消息 ─────────
// item_system_notification：居中的时间、180 高的封面、白底里的标题（16 粗）和描述（14，行距 1.2，不截断）
const noticeCard = n => {
  const body = html`<div class="nc-time">${listTime(n.createTime)}</div>
    ${img(n.imgurl, '', 'nc-cover')}
    <div class="nc-body"><div class="nc-title clamp-1">${n.title || ''}</div><div class="nc-desc">${multiline(n.desc)}</div></div>`;
  const u = safeUrl(n.url);
  return u ? html`<a class="notice-card" href="${u}" target="_blank" rel="noopener noreferrer">${body}</a>` : html`<div class="notice-card">${body}</div>`;
};
const skelNotices = (n = 3) => Array.from({ length: n }, () => html`<div class="notice-card skeleton">
  <div class="sk sk-l" style="width:24%;margin:24px auto 14px"></div><div class="sk nc-cover"></div>
  <div class="nc-body"><div class="sk sk-l"></div><div class="sk sk-l short"></div></div></div>`);

export async function notices(view, query, ctx) {
  const st = getStatus();
  // 真机上只抓到过「每页 1 条」那一种形态；列表页的「每页 30 条」和翻页只有源码依据（tier 2）
  const gated = st?.live && !st?.allow_unverified;
  mount(view, html`${head('系统消息')}
    ${gated ? html`<p class="muted filter-note">这个列表每页 30 条的形态电脑还没发过；真发模式下要在启动本地服务时加 --allow-unverified 才会放行。</p>` : ''}
    <div class="notice-list" id="ntList"></div>
    <div class="sentinel" id="ntMore" hidden></div>`);
  await pagedList({
    list: $('#ntList', view), sentinel: $('#ntMore', view), ctx, skeleton: skelNotices(3),
    keyOf: n => n.id, render: noticeCard, emptyText: '暂无数据',
    fetchPage: page => call('system_notices', { page }),
  }).start();
}

// ───────── 订单通知 ─────────
// OrderNotificationAdapter.getSubTitle：其余值不显示标题
const ORDER_SUB = { 0: '订单已发货', 4: '商家拒绝退款', 6: '商家同意退款，请您退货', 18: '物流异常通知' };
const orderRow = n => {
  const info = n.info || n.ext || {};
  return html`<div class="order-notice">
    <div class="row-main"><div class="on-title">${ORDER_SUB[n.subClass] || ''}</div><div class="on-time">${listTime(n.createTime)}</div>
      <div class="on-info">${info.info || ''}</div><div class="on-desc clamp-2">${info.desc || ''}</div></div>
    ${info.goodsImage ? img(info.goodsImage, '', 'on-img') : ''}
  </div>`;
};

export async function orderNotices(view, query, ctx) {
  const st = getStatus();
  const gated = st?.live && !st?.allow_unverified;
  mount(view, html`${head('订单通知')}
    ${gated ? html`<p class="muted filter-note">这个列表电脑还没发过（只有源码依据）；真发模式下要在启动本地服务时加 --allow-unverified 才会放行。</p>` : ''}
    <div class="notice-list" id="onList"></div>
    <div class="sentinel" id="onMore" hidden></div>`);
  await pagedList({
    list: $('#onList', view), sentinel: $('#onMore', view), ctx,
    skeleton: Array.from({ length: 3 }, () => html`<div class="order-notice skeleton"><div class="row-main"><div class="sk sk-l"></div><div class="sk sk-l short"></div></div></div>`),
    keyOf: n => n.id, render: orderRow, emptyText: '暂无数据',
    fetchPage: page => call('order_notices', { page }),
  }).start();
}

// ───────── 我的 ─────────
const ORDERS = [['待付款', 'cart'], ['待发货', 'clock'], ['待收货', 'down'], ['已完成', 'shield']];
const FUNCS = [
  ['收藏中心', 'heart'], ['转发记录', 'share'], ['浏览记录', 'clock'], ['我的投诉', 'bell'],
  ['账号安全', 'shield'], ['商品纠错', 'filter'], ['访客系统', 'user'], ['微信二维码', 'grid'],
  ['投诉降权通知', 'bell'], ['我的评价', 'chat'], ['邀请得奖', 'crown'], ['设置', 'more'],
];

function statusBlock(s) {
  if (!s) return html`<p class="muted">状态未知</p>`;
  const modeText = s.mode === 'unreachable' ? '服务未连接' : s.live ? '实时数据' : '离线数据';
  const rows = [['运行模式', modeText],
    [s.live ? '本次已发' : '本次调用', s.live ? `${s.used ?? 0} 条` : `${s.used ?? 0} 次（没有发送）`]];
  if (s.live) {
    rows.push(['本次预算', s.budget ?? '—'], ['剩余', s.remaining ?? '—'], ['当天', `${s.day_used ?? '—'} / ${s.day_cap ?? '—'}`]);
    rows.push(['未验证接口', s.allow_unverified ? '已放行' : '拒绝'], ['联系方式', s.show_contact ? '原样' : '打码']);
  }
  if (s.stopped) rows.push(['已停止', String(s.stopped)]);
  rows.push(['账号', s.profile?.binding ? '已绑定' : API_NOT_CONNECTED]);
  return html`<dl class="kv">${rows.map(([k, v]) => html`<dt>${k}</dt><dd class="${k === '已停止' ? 'warn' : ''}">${v}</dd>`)}</dl>
    ${s.note ? html`<p class="muted kv-note">${s.note}</p>` : ''}`;
}

export async function me(view, query, ctx) {
  mount(view, html`
    <button type="button" class="panel me-head" data-login="账号信息">
      <span class="me-av">${icon('user', 34)}</span>
      <span class="row-main">
        <span class="me-name">${API_NOT_CONNECTED}</span>
      </span>
      ${icon('right', 18)}
    </button>

    <section class="panel section">
      <div class="section-hd"><span>我的订单</span><button type="button" class="link-btn" data-login="查看订单"><span>全部</span>${icon('right', 14)}</button></div>
      <div class="icon-grid">${ORDERS.map(([t, ic]) => html`<button type="button" class="ig" data-login="${t}">${icon(ic, 24)}<span>${t}</span></button>`)}</div>
    </section>

    <section class="panel section">
      <div class="section-hd"><span>功能中心</span></div>
      <div class="icon-grid c6">${FUNCS.map(([t, ic]) => html`<button type="button" class="ig" data-login="${t}">${icon(ic, 22)}<span>${t}</span></button>`)}</div>
    </section>

    <section class="panel section">
      <div class="section-hd"><span>网页版入口</span></div>
      <div class="icon-grid c6">
        <a class="ig" href="${href('appraise')}">${icon('crown', 22)}<span>评价榜单</span></a>
        <a class="ig" href="${href('msearch', { ktype: 1 })}">${icon('search', 22)}<span>商家搜索</span></a>
        <a class="ig" href="${href('rank')}">${icon('sort', 22)}<span>商家榜单</span></a>
        <a class="ig" href="${href('search')}">${icon('grid', 22)}<span>搜货源</span></a>
      </div>
    </section>

    <section class="panel section">
      <div class="section-hd"><span>运行状态</span><button type="button" class="link-btn" id="meRefresh"><span>刷新</span></button></div>
      <div id="meStatus">${statusBlock(getStatus())}</div>
    </section>

    <button type="button" class="kefu" id="meKefu" aria-label="客服" title="客服">${icon('chat', 22)}</button>`);

  $('#meRefresh', view).addEventListener('click', async () => {
    const s = await loadStatus();
    if (ctx.alive()) { mount($('#meStatus', view), statusBlock(s)); toast('已刷新'); }
  });

  // 客服：now_city 的城市名；联系方式不在网页上展示
  $('#meKefu', view).addEventListener('click', async () => {
    try {
      const c = await call('now_city');
      if (!ctx.alive()) return;
      toast(`当前城市：${c?.name || '未知'}。客服请在 App 里联系`, 3200);
    } catch (err) {
      if (ctx.alive()) toast(`客服信息拿不到：${err.message}`);
    }
  });
}
