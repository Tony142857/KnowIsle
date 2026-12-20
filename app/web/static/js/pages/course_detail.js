/* 知屿 KnowIsle v1.5 课程空间交互：
 * - courseFollow：课程关注计数与状态切换；
 * - courseTabs：4 Tab 懒加载（资料库 / AI 问答 / 讨论 / 贡献榜）、URL 状态同步、
 *   资料库网格/列表视图切换、章节树关键字微型过滤、快捷提问跳问答工作台、贡献榜领奖台切片；
 * - chapterAdder：共建者/管理员添加章节后局部插入树节点（经 ZY.ui.chapterNode）。
 *
 * 加载时序：非 defer 同步加载，早于 Alpine 启动前就绪。
 */
(function () {
  'use strict';

  function courseFollow(courseId, following, count, loggedIn) {
    return {
      following: following,
      count: count,
      loading: false,
      error: '',
      async toggle() {
        if (!loggedIn) {
          window.location.href = '/login';
          return;
        }
        this.loading = true;
        this.error = '';
        try {
          await ZY.api.request(this.following ? 'DELETE' : 'POST', '/api/follows', {
            target_type: 'course',
            target_id: courseId,
          });
          this.following = !this.following;
          this.count += this.following ? 1 : -1;
          ZY.toast(this.following ? '已关注本课程' : '已取消关注', 'success');
        } catch (e) {
          this.error = e.message;
        } finally {
          this.loading = false;
        }
      },
    };
  }

  function courseTabs(courseId, loggedIn) {
    var tabs = ['resources', 'chat', 'discuss', 'rank'];
    return {
      tab: 'resources',
      viewMode: 'grid',
      resources: [],
      total: 0,
      page: 1,
      size: 12,
      query: '',
      chapterFilter: '',
      loading: false,
      loaded: false,
      error: '',
      needLogin: !loggedIn,
      selectedChapter: null,
      selectedChapterTitle: '',
      requestSeq: 0,
      searchTimer: null,

      quickAsk: '',
      quickPrompts: [
        '总结本课程核心知识框架与期末高频考点',
        '对比重点章节中最易混淆的核心概念',
        '列出本课程关键公式及典型适用条件',
      ],

      rankItems: [],
      rankLoading: false,
      rankLoaded: false,
      rankError: '',

      get rankPodium() {
        return this.rankItems.slice(0, 3);
      },

      get rankRest() {
        return this.rankItems.slice(3);
      },

      init() {
        this.readUrl();
        window.addEventListener('popstate', () => {
          this.readUrl();
          this.activateTab(false);
        });
        this.activateTab(false);
      },

      setViewMode(mode) {
        if ((mode !== 'grid' && mode !== 'list') || this.viewMode === mode) return;
        this.viewMode = mode;
        var grid = typeof document !== 'undefined' && document.getElementById
          ? document.getElementById('course-resource-grid')
          : null;
        if (!grid || !grid.classList) return;
        var applyLayout = () => {
          var isList = this.viewMode === 'list';
          grid.classList.toggle('grid-cols-1', isList);
          grid.classList.toggle('sm:grid-cols-2', !isList);
        };
        var cards = grid.querySelectorAll ? grid.querySelectorAll('[data-flip-card]') : null;
        if (cards && cards.length && window.ZY && window.ZY.motion &&
            typeof window.ZY.motion.flipLayout === 'function') {
          window.ZY.motion.flipLayout(cards, applyLayout, {
            duration: 0.36,
            ease: 'power3.out',
            stagger: 0.02,
          });
        } else {
          applyLayout();
        }
      },

      filterChapters() {
        var tree = document.getElementById('chapter-tree');
        if (!tree || !tree.querySelectorAll) return;
        var term = this.chapterFilter.trim().toLocaleLowerCase();
        var items = tree.querySelectorAll('li[data-chapter-id]');
        for (var i = 0; i < items.length; i++) {
          var li = items[i];
          if (!term) {
            li.classList.remove('hidden');
            continue;
          }
          var titles = li.querySelectorAll('[data-chapter-title]');
          var hit = false;
          for (var k = 0; k < titles.length; k++) {
            var raw = (titles[k].dataset && titles[k].dataset.chapterTitle) || titles[k].textContent || '';
            if (raw.toLocaleLowerCase().includes(term)) {
              hit = true;
              break;
            }
          }
          li.classList.toggle('hidden', !hit);
        }
      },

      submitQuickAsk(preset) {
        var q = (typeof preset === 'string' ? preset : this.quickAsk).trim();
        var base = '/library/chat?course_id=' + courseId;
        window.location.href = q ? (base + '&q=' + encodeURIComponent(q)) : base;
      },

      readUrl() {
        var params = new URLSearchParams(window.location.search);
        this.tab = tabs.includes(params.get('tab')) ? params.get('tab') : 'resources';
        this.query = params.get('q') || '';
        this.page = Math.max(1, Number(params.get('page')) || 1);
        var chapter = Number(params.get('chapter_id'));
        this.selectedChapter = chapter > 0 ? chapter : null;
        this.updateChapterTitle();
      },

      syncUrl(push) {
        var params = new URLSearchParams(window.location.search);
        if (this.tab === 'resources') params.delete('tab'); else params.set('tab', this.tab);
        if (this.query.trim()) params.set('q', this.query.trim()); else params.delete('q');
        if (this.selectedChapter !== null) params.set('chapter_id', this.selectedChapter);
        else params.delete('chapter_id');
        if (this.page > 1 && this.tab === 'resources') params.set('page', this.page);
        else params.delete('page');
        var url = window.location.pathname + (params.toString() ? '?' + params : '');
        window.history[push ? 'pushState' : 'replaceState']({tab: this.tab}, '', url);
      },

      setTab(tab) {
        if (!tabs.includes(tab) || tab === this.tab) return;
        this.tab = tab;
        this.syncUrl(true);
        this.activateTab(false);
        if (window.ZY && window.ZY.motion) ZY.motion.tabs(this.$el);
      },

      nextTab(direction) {
        var index = tabs.indexOf(this.tab);
        this.setTab(tabs[(index + direction + tabs.length) % tabs.length]);
      },

      firstTab() {
        this.setTab(tabs[0]);
      },

      lastTab() {
        this.setTab(tabs[tabs.length - 1]);
      },

      activateTab(push) {
        this.syncUrl(push);
        if (this.tab === 'resources') this.loadResources();
        if (this.tab === 'rank' && !this.rankLoaded && !this.rankLoading) this.loadRank();
      },

      updateChapterTitle() {
        this.selectedChapterTitle = '';
        if (this.selectedChapter === null) return;
        var item = document.querySelector('li[data-chapter-id="' + this.selectedChapter + '"] [data-chapter-title]');
        this.selectedChapterTitle = item ? item.dataset.chapterTitle : '章节 #' + this.selectedChapter;
      },

      selectChapter(id) {
        this.selectedChapter = this.selectedChapter === id ? null : id;
        this.page = 1;
        this.updateChapterTitle();
        this.tab = 'resources';
        this.syncUrl(true);
        if (!this.needLogin) this.loadResources();
      },

      clearChapter() {
        this.selectedChapter = null;
        this.selectedChapterTitle = '';
        this.page = 1;
        this.syncUrl(true);
        this.loadResources();
      },

      clearResourceFilters() {
        this.query = '';
        this.selectedChapter = null;
        this.selectedChapterTitle = '';
        this.page = 1;
        this.syncUrl(true);
        this.loadResources();
      },

      scheduleSearch() {
        clearTimeout(this.searchTimer);
        this.searchTimer = setTimeout(() => this.searchResources(), 320);
      },

      searchResources() {
        clearTimeout(this.searchTimer);
        this.page = 1;
        this.syncUrl(true);
        this.loadResources();
      },

      goPage(page) {
        if (page < 1 || (page - 1) * this.size >= this.total) return;
        this.page = page;
        this.syncUrl(true);
        this.loadResources();
      },

      async loadResources() {
        if (this.needLogin) {
          this.loaded = true;
          return;
        }
        var seq = ++this.requestSeq;
        this.loading = true;
        this.error = '';
        try {
          var params = new URLSearchParams({
            course_id: String(courseId),
            page: String(this.page),
            size: String(this.size),
          });
          if (this.selectedChapter !== null) params.set('chapter_id', this.selectedChapter);
          if (this.query.trim()) params.set('q', this.query.trim());
          var data = await ZY.api.get('/api/resources?' + params);
          if (seq !== this.requestSeq) return;
          this.resources = data.items || [];
          this.total = data.total || 0;
          this.loaded = true;
          if (!this.resources.length && this.total && this.page > 1) {
            this.goPage(Math.ceil(this.total / this.size));
          }
        } catch (e) {
          if (seq === this.requestSeq) this.error = e.message;
        } finally {
          if (seq === this.requestSeq) this.loading = false;
        }
      },

      async loadRank() {
        this.rankLoading = true;
        this.rankError = '';
        try {
          var data = await ZY.api.get('/api/courses/' + courseId + '/leaderboard?limit=20');
          this.rankItems = data.items || [];
          this.rankLoaded = true;
        } catch (e) {
          this.rankError = e.message;
        } finally {
          this.rankLoading = false;
        }
      },
    };
  }

  function insertChapterNode(ch) {
    var tree = document.getElementById('chapter-tree');
    if (!tree) return;
    var empty = document.getElementById('chapter-tree-empty');
    if (empty) empty.classList.add('hidden');
    var li = ZY.ui.chapterNode(ch);
    if (ch.parent_id) {
      var parent = tree.querySelector('li[data-chapter-id="' + ch.parent_id + '"]');
      if (parent) {
        var ul = parent.querySelector(':scope > ul');
        if (!ul) {
          ul = document.createElement('ul');
          ul.className = 'ml-3 border-l border-default pl-2';
          parent.appendChild(ul);
        }
        ul.appendChild(li);
        return;
      }
    }
    tree.appendChild(li);
    if (window.ZY && window.ZY.motion) ZY.motion.enter(li);
  }

  function chapterAdder(courseId) {
    return {
      title: '',
      parent_id: '',
      loading: false,
      error: '',
      async submit() {
        if (!this.title.trim()) {
          this.error = '请填写章节标题';
          return;
        }
        this.loading = true;
        this.error = '';
        try {
          var ch = await ZY.api.post('/api/courses/' + courseId + '/chapters', {
            title: this.title.trim(),
            parent_id: this.parent_id ? Number(this.parent_id) : null,
          });
          insertChapterNode(ch);
          if (!ch.parent_id) {
            var select = document.getElementById('chapter-parent-select');
            if (select) {
              var opt = document.createElement('option');
              opt.value = ch.id;
              opt.textContent = '归于「' + ch.title + '」下';
              select.appendChild(opt);
            }
          }
          this.title = '';
          this.parent_id = '';
          ZY.toast('章节已添加', 'success');
        } catch (e) {
          this.error = e.message;
        } finally {
          this.loading = false;
        }
      },
    };
  }

  function courseAdminDelete(courseId, courseName) {
    return {
      loading: false,
      error: '',
      ask() {
        this.$dispatch('zy-ask', {
          title: '彻底删除公共课程',
          message: '确认彻底删除公共课程「' + courseName + '」？将删除课程、章节、公共资料/资源、切块、向量索引与审核任务；课程下社区帖子保留但解除课程关联，AI 问答历史保留但解除关联，已发放贡献分不追回。此操作不可恢复。',
          confirmText: '彻底删除',
          danger: true,
          onConfirm: () => this.remove(),
        });
      },
      async remove() {
        if (this.loading) return;
        this.loading = true;
        this.error = '';
        try {
          await ZY.api.del('/api/admin/courses/' + courseId);
          ZY.toast('公共课程已彻底删除', 'success');
          window.location.href = '/admin?tab=space';
        } catch (e) {
          this.error = e.message;
          ZY.toast(e.message, 'error');
        } finally {
          this.loading = false;
        }
      },
    };
  }

  window.courseFollow = courseFollow;
  window.courseTabs = courseTabs;
  window.chapterAdder = chapterAdder;
  window.courseAdminDelete = courseAdminDelete;
})();
