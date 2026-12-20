/* 独立于页面表单和路由，关闭弹窗时还原尚未保存的预览。 */
(function () {
  'use strict';
  const now = new Date();
  const today = document.querySelector('[data-journal-today]');
  if (today) {
    today.dateTime = [now.getFullYear(), now.getMonth() + 1, now.getDate()]
      .map(n => String(n).padStart(2, '0')).join('-');
    today.textContent = now.toLocaleDateString('zh-CN', {
      month: 'long', day: 'numeric', weekday: 'short',
    });
  }

  const prefs = window.ZYJournal;
  const dialog = document.getElementById('appearance');
  const form = document.getElementById('appearance-form');
  function preview() {
    const { tone, mode, compact } = form.elements;
    form.querySelector('output').textContent = form.querySelector('[name=tone]:checked').getAttribute('aria-label');
    const draft = { tone: tone.value, mode: mode.value, compact: compact.checked };
    prefs.apply(draft);
    return draft;
  }
  prefs.system?.addEventListener('change', () => {
    if (dialog?.open) preview();
    else prefs.apply(prefs.read());
  });
  if (!dialog || !form) return;
  function populate(values) {
    form.elements.tone.value = values.tone;
    form.elements.mode.value = values.mode;
    form.elements.compact.checked = values.compact;
    preview();
  }
  document.querySelectorAll('[data-appearance-open]').forEach(button => {
    button.addEventListener('click', () => {
      populate(prefs.read());
      dialog.showModal();
    });
  });
  form.addEventListener('change', preview);
  form.querySelector('[data-defaults]').addEventListener('click', () => populate(prefs.defaults));
  dialog.addEventListener('click', e => {
    if (e.target === dialog || e.target.closest('[data-dismiss]')) dialog.close();
  });
  dialog.addEventListener('close', () => prefs.apply(prefs.read()));
  form.addEventListener('submit', e => {
    e.preventDefault();
    const stored = prefs.save(preview());
    dialog.close();
    ZY.toast(stored ? '已保存外观' : '浏览器存储不可用，外观仅在本页生效', stored ? 'success' : 'info');
  });
})();
