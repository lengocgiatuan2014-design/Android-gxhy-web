/* 线性图标（24×24，描边 currentColor）。icon(name, size) 返回可直接插进 html`` 的片段。 */
import { raw } from './core.js';

const P = {
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  camera: '<path d="M4 8h3l2-3h6l2 3h3v11H4z"/><circle cx="12" cy="13" r="3.5"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6"/>',
  back: '<path d="M15 5l-7 7 7 7"/>',
  heart: '<path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z"/>',
  play: '<path d="M9 6.5v11l9-5.5z" fill="currentColor" stroke="none"/>',
  sort: '<path d="M7 4v16M3 16l4 4 4-4M17 20V4M13 8l4-4 4 4"/>',
  share: '<path d="M12 3v13M7 8l5-5 5 5M5 14v6h14v-6"/>',
  more: '<circle cx="5" cy="12" r="1.4" fill="currentColor"/><circle cx="12" cy="12" r="1.4" fill="currentColor"/><circle cx="19" cy="12" r="1.4" fill="currentColor"/>',
  mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>',
  cart: '<path d="M3 4h2l2.4 11h10.2L20 8H6.2"/><circle cx="9" cy="19" r="1.5"/><circle cx="17" cy="19" r="1.5"/>',
  chat: '<path d="M4 5h16v11H9l-5 4z"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  right: '<path d="m9 6 6 6-6 6"/>',
  close: '<path d="M6 6l12 12M18 6 6 18"/>',
  filter: '<path d="M4 5h16l-6 8v6l-4-2v-4z"/>',
  copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V4H4v12h4"/>',
  card: '<rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="9" cy="11" r="2"/><path d="M14 10h4M14 14h4M6 16c.8-1.5 1.8-2 3-2s2.2.5 3 2"/>',
  crown: '<path d="M3 8l4 4 5-7 5 7 4-4-2 11H5z"/>',
  trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  shield: '<path d="M12 3l8 3v6c0 4.5-3.4 8-8 9-4.6-1-8-4.5-8-9V6z"/><path d="m8.5 12 2.5 2.5 4.5-5"/>',
  grid: '<rect x="4" y="4" width="7" height="7" rx="1.5"/><rect x="13" y="4" width="7" height="7" rx="1.5"/><rect x="4" y="13" width="7" height="7" rx="1.5"/><rect x="13" y="13" width="7" height="7" rx="1.5"/>',
  image: '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="2"/><path d="m21 16-5-5-9 9"/>',
  bell: '<path d="M6 16V11a6 6 0 0 1 12 0v5l2 2H4z"/><path d="M10 20a2 2 0 0 0 4 0"/>',
  /* 商家主页底栏的三个（照 App 的 icon_consult / icon_zhuanfa / icon_connect）：气泡带两行字、转发箭头、微信标 */
  consult: '<path d="M12 3.5c-5.2 0-9.5 3.4-9.5 7.7 0 2.5 1.4 4.7 3.6 6.1l-.8 3.2 3.9-2c.9.2 1.8.3 2.8.3 5.2 0 9.5-3.4 9.5-7.7S17.2 3.5 12 3.5z"/><path d="M8 9.8h8M8 12.8h5"/>',
  forward: '<path d="M13.5 5.5 21 12l-7.5 6.5v-4.2C8.8 14.3 5.4 16 3 19.8c.6-6.2 4.3-9.6 10.5-10.3z" fill="currentColor" stroke="none"/>',
  wechat: '<g fill="currentColor" stroke="none"><path d="M2.2 9.4a7.4 6.2 0 1 0 14.8 0 7.4 6.2 0 1 0-14.8 0z"/><path d="M4.9 13.9 3.6 17.2l3.4-1.7z"/><path d="M11 14.2a5.4 4.6 0 1 0 10.8 0 5.4 4.6 0 1 0-10.8 0z"/><path d="M13.4 17.8l-1 2.7 2.9-1.5z"/></g><g class="ic-eye"><circle cx="6.9" cy="7.9" r="1.05"/><circle cx="11.9" cy="7.9" r="1.05"/><circle cx="14.5" cy="13.4" r=".9"/><circle cx="18.2" cy="13.4" r=".9"/></g>',
};

export function icon(name, size = 20) {
  return raw(`<svg class="ic ic-${name}" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">${P[name] || ''}</svg>`);
}
