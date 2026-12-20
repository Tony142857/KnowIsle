/* 知屿 KnowIsle 跨页复用组件与主题切换器，经 alpine:init 在 Alpine 启动前注册。
 * 依赖 api.js（window.ZY.api），须在 alpine-*.min.js 之前加载（defer 按序执行）。
 */
window.ZY = window.ZY || {};
(function () {
  'use strict';
  var TOAST_STYLE = {
    success: 'toast-card toast-success',
    error: 'toast-card toast-error',
    info: 'toast-card toast-info',
  };
  var TOAST_ICON = {
    success: 'M20 6 9 17l-5-5',
    error: 'M18 6 6 18M6 6l12 12',
    info: 'M12 8h.01M12 12v4',
  };

  /* 快捷切换和命令面板共用当前用户的手册偏好。 */
  window.ZY.theme = {
    get: function () {
      return document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
    },
    set: function (next) {
      var theme = next === 'dark' ? 'dark' : 'light';
      var reduced = window.ZY.motion && window.ZY.motion.reduced && window.ZY.motion.reduced();
      if (!reduced) {
        document.documentElement.classList.add('theme-transition');
        setTimeout(function () {
          document.documentElement.classList.remove('theme-transition');
        }, 220);
      }
      document.documentElement.dataset.theme = theme;
      if (window.ZYJournal) {
        window.ZYJournal.save({ ...window.ZYJournal.read(), mode: theme });
      } else {
        try { localStorage.setItem('zhiyu:theme', theme); } catch (e) { /* 忽略不可写存储 */ }
      }
      window.dispatchEvent(new CustomEvent('zy:theme-change', {detail: {theme: theme}}));
      return theme;
    },
    toggle: function () {
      return this.set(this.get() === 'dark' ? 'light' : 'dark');
    },
  };

  window.ZY.toast = function (message, type) {
    type = TOAST_STYLE[type] ? type : 'info';
    var host = document.getElementById('zy-toasts');
    if (!host) return;
    var el = document.createElement('div');
    el.className = 'pointer-events-auto relative flex items-center gap-2 overflow-hidden px-4 py-2.5 text-sm ' +
      'animate-fade-up transition-all duration-island ease-island ' + TOAST_STYLE[type];
    el.setAttribute('role', type === 'error' ? 'alert' : 'status');
    el.setAttribute('aria-atomic', 'true');
    var icon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    icon.setAttribute('class', 'h-4 w-4 shrink-0');
    icon.setAttribute('viewBox', '0 0 24 24');
    icon.setAttribute('fill', 'none');
    icon.setAttribute('stroke', 'currentColor');
    icon.setAttribute('stroke-width', '2');
    icon.setAttribute('aria-hidden', 'true');
    var path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    path.setAttribute('stroke-linecap', 'round');
    path.setAttribute('stroke-linejoin', 'round');
    path.setAttribute('d', TOAST_ICON[type]);
    icon.appendChild(path);
    var text = document.createElement('span');
    text.textContent = message;
    var close = document.createElement('button');
    close.type = 'button';
    close.className = '-mr-2 ml-2 rounded p-1 text-muted hover:text-primary';
    close.setAttribute('aria-label', '关闭提示');
    close.textContent = '×';
    close.addEventListener('click', function () { el.remove(); });
    el.appendChild(icon);
    el.appendChild(text);
    el.appendChild(close);
    host.appendChild(el);
    if (type === 'error') return;
    var bar = document.createElement('span');
    bar.className = 'zy-toast-bar';
    bar.setAttribute('aria-hidden', 'true');
    el.appendChild(bar);
    setTimeout(function () {
      el.classList.remove('animate-fade-up');
      void el.offsetWidth;
      el.classList.add('opacity-0', 'translate-x-2', '-translate-y-1', 'scale-95');
    }, 2600);
    setTimeout(function () { el.remove(); }, 2900);
  };

  window.ZY.report = function (targetType, targetId) {
    window.dispatchEvent(new CustomEvent('zy-report', {
      detail: {targetType: targetType, targetId: Number(targetId)},
    }));
  };

  /* 相对时间（列表页统一口径）：服务端时间戳为带时区 ISO，直接可解析 */
  window.ZY.relTime = function (iso) {
    if (!iso) return '';
    var t = new Date(iso);
    if (isNaN(t.getTime())) return '';
    var diff = Date.now() - t.getTime();
    if (diff < 0) diff = 0;
    var min = Math.floor(diff / 60000);
    if (min < 1) return '刚刚';
    if (min < 60) return min + ' 分钟前';
    var h = Math.floor(min / 60);
    if (h < 24) return h + ' 小时前';
    var d = Math.floor(h / 24);
    if (d === 1) return '昨天';
    if (d < 7) return d + ' 天前';
    return String(iso).slice(0, 10);
  };

  /* 弹窗可访问性辅助：焦点圈定 + Esc + 焦点还原。 */
  window.ZY.bindModalA11y = function (el, opts) {
    opts = opts || {};
    var isOpen = opts.isOpen || function () { return true; };
    var onEscape = opts.onEscape || null;
    var prevFocus = null;
    var open = false;
    var FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), ' +
      'select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

    function focusables() {
      return Array.prototype.filter.call(el.querySelectorAll(FOCUSABLE), function (node) {
        return node.offsetParent !== null || node === document.activeElement;
      });
    }
    function onKeydown(e) {
      if (!open) return;
      if (e.key === 'Escape') {
        if (onEscape) { e.preventDefault(); onEscape(); }
        return;
      }
      if (e.key !== 'Tab') return;
      var list = focusables();
      if (!list.length) return;
      var first = list[0];
      var last = list[list.length - 1];
      if (e.shiftKey && (document.activeElement === first || !el.contains(document.activeElement))) {
        e.preventDefault(); last.focus();
      } else if (!e.shiftKey && (document.activeElement === last || !el.contains(document.activeElement))) {
        e.preventDefault(); first.focus();
      }
    }
    return {
      sync: function () {
        var nowOpen = !!isOpen();
        if (nowOpen === open) return;
        open = nowOpen;
        if (open) {
          prevFocus = document.activeElement;
          if (window.ZY.motion) {
            if (window.ZY.motion.stopScroll) window.ZY.motion.stopScroll();
            ZY.motion.enter(el.querySelector('.modal-panel, .cmd-palette') || el);
          }
          document.addEventListener('keydown', onKeydown);
          setTimeout(function () {
            var input = el.querySelector('input:not([disabled])');
            var list = focusables();
            var target = (input && input.offsetParent !== null) ? input : list[0];
            if (target) target.focus();
          }, 0);
        } else {
          document.removeEventListener('keydown', onKeydown);
          if (window.ZY.motion && window.ZY.motion.startScroll) {
            window.ZY.motion.startScroll();
          }
          if (prevFocus && prevFocus.focus) prevFocus.focus();
          prevFocus = null;
        }
      },
    };
  };
})();

document.addEventListener('alpine:init', function () {
  'use strict';

  Alpine.data('themeSwitcher', function () {
    return {
      theme: ZY.theme.get(),
      init() {
        var self = this;
        window.addEventListener('zy:theme-change', function (e) {
          self.theme = (e.detail && e.detail.theme) || ZY.theme.get();
        });
      },
      toggle() {
        this.theme = ZY.theme.toggle();
      },
    };
  });

  Alpine.data('navDropdown', function (placement) {
    return {
      open: false,
      closeDelay: 200,
      _hovering: false,
      _closeTimer: null,
      _cleanupFloat: null,
      init() {
        var self = this;
        this.$watch('open', function (isOpen) {
          if (self._cleanupFloat) {
            self._cleanupFloat();
            self._cleanupFloat = null;
          }
          if (isOpen && window.ZY && window.ZY.fx && window.ZY.fx.positionDropdown &&
              self.$refs && self.$refs.trigger && self.$refs.panel) {
            self.$nextTick(function () {
              if (!self.open) return;
              self._cleanupFloat = window.ZY.fx.positionDropdown(
                self.$refs.trigger,
                self.$refs.panel,
                placement || 'bottom-start'
              );
            });
          }
        });
      },
      destroy() {
        this._cancelClose();
        if (this._cleanupFloat) {
          this._cleanupFloat();
          this._cleanupFloat = null;
        }
      },
      _cancelClose() {
        if (this._closeTimer) {
          clearTimeout(this._closeTimer);
          this._closeTimer = null;
        }
      },
      hoverOpen() {
        this._hovering = true;
        this._cancelClose();
        this.open = true;
      },
      scheduleClose() {
        this._hovering = false;
        var self = this;
        this._cancelClose();
        this._closeTimer = setTimeout(function () {
          self._closeTimer = null;
          if (!self._hovering) self.open = false;
        }, this.closeDelay);
      },
      toggle() {
        this._cancelClose();
        if (this._hovering) {
          // 鼠标悬停时点击触发器：保持展开，移出整个菜单区域自动收回
          this.open = true;
          return;
        }
        this.open = !this.open;
      },
      close() {
        this._cancelClose();
        this._hovering = false;
        this.open = false;
      },
      openFocusFirst() {
        this._cancelClose();
        this.open = true;
        var self = this;
        this.$nextTick(function () {
          var first = self.$refs && self.$refs.panel && self.$refs.panel.querySelector('a, button');
          if (first && first.focus) first.focus();
        });
      },
    };
  });

  Alpine.data('voteBox', function (targetType, targetId, score, myVote, loggedIn) {
    return {
      score: score, myVote: myVote, loading: false, error: '',
      async vote(value) {
        if (!loggedIn) { window.location.href = '/login'; return; }
        this.loading = true; this.error = '';
        try {
          const data = await ZY.api.post('/api/votes', {
            target_type: targetType, target_id: targetId, value: value,
          });
          this.score = data.score; this.myVote = data.my_vote;
        } catch (e) { this.error = e.message; }
        finally { this.loading = false; }
      },
    };
  });

  Alpine.data('favBox', function (targetType, targetId, favorited, loggedIn, countElId) {
    return {
      favorited: favorited, loading: false, error: '',
      async toggle() {
        if (!loggedIn) { window.location.href = '/login'; return; }
        this.loading = true; this.error = '';
        try {
          await ZY.api.request(this.favorited ? 'DELETE' : 'POST', '/api/favorites', {
            target_type: targetType, target_id: targetId,
          });
          this.favorited = !this.favorited;
          if (countElId) {
            const el = document.getElementById(countElId);
            if (el) el.textContent = Math.max(0, parseInt(el.textContent, 10) + (this.favorited ? 1 : -1));
          }
        } catch (e) { this.error = e.message; }
        finally { this.loading = false; }
      },
    };
  });

  Alpine.data('mobileNav', function () {
    return {
      mobileOpen: false, _a11y: null,
      init() {
        const panel = this.$refs.mobilePanel;
        if (!panel) return;
        this._a11y = ZY.bindModalA11y(panel, {
          isOpen: () => this.mobileOpen,
          onEscape: () => this.close(),
        });
        this.$watch('mobileOpen', () => this._a11y.sync());
      },
      toggle() { this.mobileOpen = !this.mobileOpen; },
      close() { if (this.mobileOpen) this.mobileOpen = false; },
    };
  });

  Alpine.data('reportModal', function () {
    return {
      open: false, loading: false, reason: '', error: '',
      targetType: '', targetId: null, _a11y: null,
      init() {
        this._a11y = ZY.bindModalA11y(this.$root, {
          isOpen: () => this.open,
          onEscape: () => this.close(),
        });
        this.$watch('open', () => this._a11y.sync());
      },
      ask(detail) {
        if (!detail || !detail.targetType || !detail.targetId) return;
        this.targetType = detail.targetType;
        this.targetId = Number(detail.targetId);
        this.reason = '';
        this.error = '';
        this.open = true;
      },
      close() {
        if (!this.loading) this.open = false;
      },
      async submit() {
        const reason = this.reason.trim();
        if (!reason) { this.error = '请填写举报理由'; return; }
        this.loading = true;
        this.error = '';
        ZY.setBusy(this, true);
        try {
          const data = await ZY.api.post('/api/reports', {
            target_type: this.targetType,
            target_id: this.targetId,
            reason: reason,
          });
          this.open = false;
          ZY.toast(data.created === false ? '你已举报过该内容，无需重复提交' : '举报已提交，感谢共同维护社区',
            data.created === false ? 'info' : 'success');
        } catch (e) {
          this.error = e.message || '举报提交失败，请重试';
        } finally {
          this.loading = false;
          ZY.setBusy(this, false);
        }
      },
    };
  });

  Alpine.data('confirmModal', function (defaults) {
    defaults = defaults || {};
    return {
      open: false, loading: false,
      title: defaults.title || '确认操作',
      message: defaults.message || '',
      confirmText: defaults.confirmText || '确认',
      withInput: false, placeholder: '', requireInput: false,
      input: '', _onConfirm: null, _a11y: null,
      danger: !!defaults.danger,

      init() {
        var self = this;
        this._a11y = ZY.bindModalA11y(this.$root, {
          isOpen: function () { return self.open; },
          onEscape: function () { self.close(); },
        });
        this.$watch('open', function () { self._a11y.sync(); });
      },

      ask(options) {
        options = options || {};
        this.title = options.title || this.title;
        this.message = options.message || '';
        this.confirmText = options.confirmText || '确认';
        this.withInput = !!options.withInput;
        this.placeholder = options.placeholder || '';
        this.requireInput = !!options.requireInput;
        this.danger = !!options.danger;
        this.input = '';
        this._onConfirm = options.onConfirm || null;
        this.open = true;
      },
      close() {
        if (this.loading) return;
        this.open = false;
        this._onConfirm = null;
      },
      async confirm() {
        if (this.requireInput && !this.input.trim()) return;
        this.loading = true;
        try {
          if (this._onConfirm) await this._onConfirm(this.input.trim());
          this.open = false;
          this._onConfirm = null;
        } finally { this.loading = false; }
      },
    };
  });
});
