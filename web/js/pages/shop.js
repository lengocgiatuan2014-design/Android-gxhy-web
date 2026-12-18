/* 商户（docs/web_frontend.md §4.4）
 * 分类和页号一起传给 merchants，每页最多 80 个商家，按 uid 跨页去重。
 * typeItems / typeStrip / stripSkeleton 也给榜单页用。 */
import { call, html, mount, $, href, go, img, merchantName, contactLine, pagedList, pushHistory } from '../core.js';
import { icon } from '../icons.js';

const arr = v => (Array.isArray(v) ? v : []);

// ───────── 分类条（商户、榜单共用） ─────────
/** all_types → [{id, name, icon, sel}]：appType（形态不固定，数组或单个对象都接）+ type[]，按名字去重 */
export function typeItems(t) {
  const out = [];
  // 分类条第一格固定是「全部」；appType 在实际数据里就是名为「全部」、typeId 为空的对象，跳过避免重复
  const names = new Set(['全部']);
  const add = (id, name, ic, sel) => {
    const n = String(name ?? '').trim();
    if (!n || names.has(n)) return;
    names.add(n);
    out.push({ id: id ?? '', name: n, icon: ic, sel });
  };
  const app = t?.appType;
  for (const x of Array.isArray(app) ? app : app && typeof app === 'object' ? [app] : []) {
    if (x) add(x.typeId ?? x.id, x.typeName || x.name, x.typeIconV5 || x.typeIcon || x.icon, x.typeIconV5Sel);
  }
  for (const x of arr(t?.type)) {
    if (x) add(x.typeId, x.typeName, x.typeIconV5 || x.typeIcon, x.typeIconV5Sel);
  }
  return out;
}

/** linkOf(id) 给了就渲染成链接（商户、榜单），否则是按钮 */
export function typeStrip(items, cur = '', linkOf = null) {
  const curS = String(cur ?? '');
  const cell = (id, name, ic, on) => {
    const inner = html`<span class="ts-ic">${ic}</span><span class="clamp-1">${name}</span>`;
    return linkOf
      ? html`<a class="ts ${on ? 'on' : ''}" href="${linkOf(id)}" aria-current="${on ? 'true' : 'false'}">${inner}</a>`
      : html`<button type="button" class="ts ${on ? 'on' : ''}" data-type="${id}" aria-pressed="${on}">${inner}</button>`;
  };
  return [
    cell('', '全部', icon('grid', 20), curS === ''),
    ...items.map(x => {
      const on = curS !== '' && String(x.id) === curS;
      return cell(x.id, x.name, img(on && x.sel ? x.sel : x.icon, ''), on);
    }),
  ];
}

export const stripSkeleton = (n = 8) => Array.from({ length: n }, () =>
  html`<span class="ts" aria-hidden="true"><span class="ts-ic sk"></span><span class="sk sk-l ts-sk"></span></span>`);

// ───────── 商家格子（item_hot_rank） ─────────
/** 59 圆头像 + 会员/冠名角标（newMembersType，0 = 没有；值与图的对应没整理，统一画一个角标）+ 名字 + 联系方式一行（有什么显示什么）。
 *  不显示简介、楼层、关注数。 */
export function merchantCell(m) {
  const badge = Number(m.newMembersType) > 0;
  return html`<a class="mcell" href="${href('store', { uid: m.uid })}">
    <span class="mcell-av">${img(m.iconUrl, '', 'avatar')}${badge ? html`<span class="mbadge" title="会员 / 冠名标识（具体等级未核实）">${icon('crown', 10)}</span>` : ''}</span>
    <span class="clamp-1">${merchantName(m) || '商家'}</span>
    ${contactLine(m)}
  </a>`;
}

const gridSkeleton = (n = 16) => Array.from({ length: n }, () =>
  html`<span class="mcell" aria-hidden="true"><span class="avatar sk sk-av59"></span><span class="sk sk-l"></span></span>`);

// ───────── 页面 ─────────
export async function render(view, query, ctx) {
  const typeId = /^[\w,-]{1,40}$/.test(query.type || '') ? query.type : '';
  mount(view, html`
    <form class="searchbar" id="shSearch" role="search" autocomplete="off">
      <span class="ic">${icon('search', 18)}</span>
      <input type="search" name="keyword" maxlength="40" placeholder="搜索商家名/简介" aria-label="搜索商家">
      <button type="button" class="ic" data-toast="以图搜需要在 App 里使用" aria-label="拍照搜图">${icon('camera', 18)}</button>
      <span class="sep" aria-hidden="true"></span>
      <button type="submit" class="go">搜索</button>
    </form>
    <nav class="typestrip" id="shTypes" aria-label="商家分类">${stripSkeleton()}</nav>
    <div class="section-hd"><span id="shTitle">${typeId ? '分类商家' : '全部商家'}</span><small id="shCount"></small></div>
    <div class="mgrid" id="shGrid"></div>
    <div class="sentinel" id="shMore" role="status" hidden></div>`);

  const form = $('#shSearch', view);
  form.addEventListener('submit', e => {
    e.preventDefault();
    const w = String(form.elements.keyword.value || '').trim().slice(0, 40);
    if (w) pushHistory(w, 'merchant1');
    go('msearch', { ktype: 1, keyword: w });
  });

  const strip = $('#shTypes', view);
  call('all_types').then(t => {
    if (!ctx.alive()) return;
    const items = typeItems(t);
    if (!items.length) { strip.hidden = true; return; }
    mount(strip, typeStrip(items, typeId, id => href('shop', { type: id })));
    const selected = items.find(x => String(x.id) === typeId);
    if (selected) $('#shTitle', view).textContent = `${selected.name}商家`;
    $('.ts.on', strip)?.scrollIntoView({ block: 'nearest', inline: 'center' });
  }).catch(() => { if (ctx.alive()) strip.hidden = true; });

  const count = $('#shCount', view);
  await pagedList({
    list: $('#shGrid', view), sentinel: $('#shMore', view), ctx,
    keyOf: m => m.uid, render: merchantCell, skeleton: gridSkeleton(), emptyText: '暂无商家',
    fetchPage: page => call('merchants', typeId ? { page, typeId } : { page }),
    onCount: n => { count.textContent = n ? `已加载 ${n} 个` : ''; },
    prefetchPx: 100, retryMore: true,
  }).start();
}
