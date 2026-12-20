/* 在加载 CSS 前恢复当前浏览器内、按用户隔离的手册偏好。 */
(function () {
  'use strict';
  const html = document.documentElement;
  const id = document.querySelector?.('meta[name="zy-user-id"]')?.content || 'anonymous';
  const key = 'zhiyu:journal:' + id;
  const system = globalThis.matchMedia?.('(prefers-color-scheme: dark)');
  const tones = ['honey', 'mint', 'sky', 'lilac', 'peach'];
  const modes = ['system', 'light', 'dark'];
  const defaults = { tone: 'honey', mode: 'system', compact: false };
  const normalize = value => ({
    tone: tones.includes(value?.tone) ? value.tone : defaults.tone,
    mode: modes.includes(value?.mode) ? value.mode : defaults.mode,
    compact: value?.compact === true,
  });
  let saved = defaults;
  try {
    const legacy = localStorage.getItem('zhiyu:theme');
    if (legacy === 'dark' || legacy === 'light') saved = { ...defaults, mode: legacy };
    const raw = localStorage.getItem(key);
    if (raw) saved = normalize(JSON.parse(raw));
  } catch (e) { /* 旧偏好或不可用的存储 */ }

  function apply(value, notify = true) {
    const prefs = normalize(value);
    const theme = prefs.mode === 'system' ? (system?.matches ? 'dark' : 'light') : prefs.mode;
    const changed = html.dataset.theme !== theme;
    html.dataset.tone = prefs.tone;
    html.dataset.compact = String(prefs.compact);
    html.dataset.theme = theme;
    if (changed && notify) {
      window.dispatchEvent(new CustomEvent('zy:theme-change', { detail: { theme } }));
    }
  }
  function save(value) {
    saved = normalize(value);
    apply(saved);
    try {
      localStorage.setItem(key, JSON.stringify(saved));
      return true;
    } catch (e) { return false; }
  }
  apply(saved, false);
  globalThis.ZYJournal = { apply, save, read: () => ({ ...saved }), defaults, system };
})();
