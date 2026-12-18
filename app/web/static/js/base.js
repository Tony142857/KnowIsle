/* 知屿 KnowIsle base.html 全局脚本：通知未读轮询 + 首屏/滚动动效初始化。 */
(function () {
  'use strict';
  document.body.addEventListener('htmx:afterRequest', function (evt) {
    if (!evt.detail.pathInfo || evt.detail.pathInfo.requestPath !== '/api/notifications/unread-count') return;
    try {
      var data = JSON.parse(evt.detail.xhr.responseText);
      var badge = document.getElementById('notif-badge');
      if (!badge) return;
      badge.textContent = data.unread > 99 ? '99+' : data.unread;
      badge.classList.toggle('hidden', !data.unread);
    } catch (e) { /* 接口未就绪时忽略 */ }
  });

  function initMotion() {
    if (!window.ZY || !window.ZY.motion) return;
    document.querySelectorAll('[data-motion="page-header"]').forEach(function (el) {
      ZY.motion.enter(el);
    });
    if (ZY.motion.reveal) ZY.motion.reveal();
    if (ZY.motion.countUp) ZY.motion.countUp();
    if (ZY.motion.bindSpotlight) ZY.motion.bindSpotlight();
    if (ZY.motion.initFx) ZY.motion.initFx();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initMotion);
  else initMotion();
})();
