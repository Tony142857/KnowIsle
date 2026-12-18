/* 首帧防闪烁主题初始化：在 CSS 之前同步执行，默认浅色（晨屿）。 */
(function () {
  'use strict';
  var theme = 'light';
  try {
    var saved = localStorage.getItem('zhiyu:theme');
    if (saved === 'dark' || saved === 'light') theme = saved;
  } catch (e) { /* 存储不可用时回落默认浅色 */ }
  document.documentElement.dataset.theme = theme;
})();
