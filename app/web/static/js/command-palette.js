/* 全局 ⌘K / Ctrl+K 命令面板组件（command-palette.js）。
 * 依赖 ZY.api / ZY.bindModalA11y / ZY.theme，须在 alpine-3.14.1.min.js 之前加载。
 */
document.addEventListener('alpine:init', function () {
  'use strict';

  function isLoggedIn() {
    var meta = document.querySelector('meta[name="zy-user-id"]');
    return !!(meta && meta.content && meta.content !== 'anonymous');
  }

  function quickActions() {
    var dark = window.ZY && window.ZY.theme && window.ZY.theme.get() === 'dark';
    return [
      {kind: 'nav', title: '课程空间', subtitle: '浏览各专业公共课程与精选资料', badge: '导航', href: '/majors', keywords: 'majors 课程 专业 公共库'},
      {kind: 'nav', title: '个人知识库', subtitle: '上传私有课件、章节树管理与 AI 对话', badge: '导航', href: '/library', keywords: 'library 个人 知识库 上传'},
      {kind: 'nav', title: '知屿问答', subtitle: '发起课程提问与 AI 首答溯源', badge: '板块', href: '/boards/qa', keywords: 'qa 问答 提问'},
      {kind: 'nav', title: '复习工具', subtitle: '生成结构化复习大纲与考点自测习题', badge: 'AI 工具', href: '/library/review', keywords: 'review 复习 大纲 习题'},
      {kind: 'nav', title: '发布新帖', subtitle: '讨论交流、经验长廊或资料悬赏求援', badge: '创作', href: '/posts/new', keywords: 'post new 发帖'},
      {kind: 'nav', title: '全站搜索', subtitle: '按专业、板块与资源维度高级筛选', badge: '搜索', href: '/search', keywords: 'search 搜索'},
      {
        kind: 'theme',
        title: dark ? '切换为「晨屿」浅色主题' : '切换为「夜屿」深色主题',
        subtitle: '即时切换双主题并持久化记忆',
        badge: '外观',
        keywords: 'theme dark light 浅色 深色 主题 夜间',
      },
    ];
  }

  Alpine.data('commandPalette', function () {
    return {
      open: false,
      query: '',
      loading: false,
      searched: false,
      error: '',
      posts: [],
      resources: [],
      activeIndex: 0,
      _timer: null,
      _reqSeq: 0,
      _a11y: null,
      _keyHandler: null,

      init() {
        var self = this;
        var host = this.$refs.dialog || this.$root;
        if (window.ZY && window.ZY.bindModalA11y) {
          this._a11y = ZY.bindModalA11y(host, {
            isOpen: function () { return self.open; },
            onEscape: function () { self.close(); },
          });
          this.$watch('open', function () { self._a11y.sync(); });
        }
        this._keyHandler = function (e) {
          if ((e.ctrlKey || e.metaKey) && String(e.key || '').toLowerCase() === 'k') {
            e.preventDefault();
            if (self.open) self.close();
            else self.openPalette();
            return;
          }
          if (e.key === 'Escape' && self.open) {
            e.preventDefault();
            self.close();
          }
        };
        document.addEventListener('keydown', this._keyHandler);
      },

      openPalette() {
        this.open = true;
        this.activeIndex = 0;
        var self = this;
        this.$nextTick(function () {
          if (self.$refs.input && self.$refs.input.focus) self.$refs.input.focus();
        });
      },

      close() {
        this.open = false;
        if (this._timer) { clearTimeout(this._timer); this._timer = null; }
      },

      onInput() {
        this.activeIndex = 0;
        this.error = '';
        var q = this.query.trim();
        if (this._timer) { clearTimeout(this._timer); this._timer = null; }
        if (!q) {
          this._reqSeq += 1;
          this.posts = [];
          this.resources = [];
          this.searched = false;
          this.loading = false;
          return;
        }
        if (!isLoggedIn()) {
          this.posts = [];
          this.resources = [];
          this.searched = false;
          this.loading = false;
          return;
        }
        var self = this;
        var seq = ++this._reqSeq;
        this.loading = true;
        this._timer = setTimeout(function () {
          self.fetchResults(q, seq);
        }, 220);
      },

      async fetchResults(q, seq) {
        try {
          var data = await ZY.api.get('/api/search?q=' + encodeURIComponent(q) + '&size=5');
          if (seq !== this._reqSeq) return;
          this.posts = (data.posts && data.posts.items) || [];
          this.resources = (data.resources && data.resources.items) || [];
          this.searched = true;
        } catch (e) {
          if (seq !== this._reqSeq) return;
          this.posts = [];
          this.resources = [];
          this.error = (e && e.message) || '检索失败';
        } finally {
          if (seq === this._reqSeq) this.loading = false;
        }
      },

      flatItems() {
        var q = this.query.trim();
        var lower = q.toLowerCase();
        var actions = quickActions();
        if (!q) return actions;
        var out = actions.filter(function (a) {
          var hay = (a.title + ' ' + a.subtitle + ' ' + a.keywords).toLowerCase();
          return hay.indexOf(lower) !== -1;
        });
        this.posts.forEach(function (p) {
          out.push({
            kind: 'post',
            title: p.title,
            subtitle: p.board_name || '社区帖子',
            badge: '帖子',
            href: '/posts/' + p.id,
          });
        });
        this.resources.forEach(function (r) {
          out.push({
            kind: 'resource',
            title: r.title,
            subtitle: r.course_name || '课程资料',
            badge: '资料',
            href: '/resources/' + r.id,
          });
        });
        out.push({
          kind: 'nav',
          title: '在全站搜索中查看「' + q + '」',
          subtitle: isLoggedIn() ? '打开完整搜索页按专业与板块筛选' : '跳转全站搜索（未登录将先前往登录）',
          badge: '回车直达',
          href: '/search?q=' + encodeURIComponent(q),
        });
        return out;
      },

      move(delta) {
        var items = this.flatItems();
        if (!items.length) return;
        this.activeIndex = (this.activeIndex + delta + items.length) % items.length;
      },

      activate(item) {
        var target = item || this.flatItems()[this.activeIndex];
        if (!target) return;
        if (target.kind === 'theme') {
          if (window.ZY && window.ZY.theme) ZY.theme.toggle();
          this.close();
          return;
        }
        if (target.href) {
          this.close();
          window.location.href = target.href;
        }
      },
    };
  });
});
