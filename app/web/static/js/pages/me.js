/* 知屿 KnowIsle v1.5 个人中心交互：
 * - 5 Tab 结构（概览与成长 / 我的内容 / 收藏与关注 / 站内通知 / AI 额度与模型 Key）+ URL hash 联动；
 * - 编辑个人资料弹窗（修改昵称/年级/专业 + 8 款岛屿 SVG 预设头像点选），调用 PATCH /api/users/me 并同步刷新顶栏；
 * - 按需加载 ECharts 5.6.0 绘制双主题自适应成长贡献维度分布图；
 * - 完整保留积分明细、AI 额度兑换、自定义 Key、站内通知未读同步及收藏/关注管理契约。
 */
(function () {
  'use strict';

  var CHART_FONT = 'Manrope, "Noto Sans SC", sans-serif';

  var AVATAR_OPTIONS = [
    '/static/avatars/island-1.svg',
    '/static/avatars/island-2.svg',
    '/static/avatars/island-3.svg',
    '/static/avatars/island-4.svg',
    '/static/avatars/island-5.svg',
    '/static/avatars/island-6.svg',
    '/static/avatars/island-7.svg',
    '/static/avatars/island-8.svg',
  ];

  var echartsLoading = null;
  function ensureEcharts() {
    if (window.echarts) return Promise.resolve(true);
    if (!echartsLoading) {
      echartsLoading = new Promise(function (resolve, reject) {
        var script = document.createElement('script');
        script.src = '/static/vendor/echarts-5.6.0.min.js';
        script.async = true;
        script.onload = function () { resolve(true); };
        script.onerror = function () { reject(new Error('图表组件加载失败')); };
        document.head.appendChild(script);
      }).catch(function () {
        echartsLoading = null;
        return false;
      });
    }
    return echartsLoading;
  }

  function setUnreadBadge(unread) {
    var badge = document.getElementById('notif-badge');
    if (!badge) return;
    badge.textContent = unread > 99 ? '99+' : unread;
    badge.classList.toggle('hidden', unread === 0);
  }

  function updateUnreadBadge(delta) {
    var badge = document.getElementById('notif-badge');
    var current = badge ? (parseInt(badge.textContent, 10) || 0) : 0;
    setUnreadBadge(Math.max(0, current + delta));
    ZY.api.get('/api/notifications/unread-count')
      .then((data) => setUnreadBadge(data.unread || 0)).catch(() => {});
  }

  function syncNavbarProfile(profile) {
    if (typeof document === 'undefined' || !profile) return;
    var nickNodes = document.querySelectorAll ? document.querySelectorAll('[data-top-nickname]') : [];
    for (var i = 0; i < nickNodes.length; i++) {
      nickNodes[i].textContent = profile.nickname || '';
    }
    var avatarNodes = document.querySelectorAll ? document.querySelectorAll('[data-top-avatar]') : [];
    var initial = (profile.nickname || '?').slice(0, 1);
    for (var k = 0; k < avatarNodes.length; k++) {
      var node = avatarNodes[k];
      if (profile.avatar_url) {
        if (node.tagName === 'IMG') {
          node.src = profile.avatar_url;
        } else if (document.createElement && node.replaceWith) {
          var img = document.createElement('img');
          img.src = profile.avatar_url;
          img.alt = '';
          img.className = 'h-7 w-7 rounded-full object-cover avatar-ring';
          img.setAttribute('data-top-avatar', '');
          node.replaceWith(img);
        }
      } else if (node.tagName === 'IMG' && document.createElement && node.replaceWith) {
        var span = document.createElement('span');
        span.className = 'h-7 w-7 avatar-ring flex items-center justify-center text-xs font-bold';
        span.setAttribute('data-top-avatar', '');
        span.textContent = initial;
        node.replaceWith(span);
      } else {
        node.textContent = initial;
      }
    }
  }

  function readPageData() {
    if (typeof document === 'undefined' || !document.getElementById) return {};
    var el = document.getElementById('me-page-data');
    if (!el || !el.textContent) return {};
    try {
      return JSON.parse(el.textContent);
    } catch (e) {
      return {};
    }
  }

  function mePage(initialScore) {
    var seed = readPageData();
    var allowedTabs = ['overview', 'content', 'social', 'notifications', 'ai'];
    var growthChartInstance = null;

    return {
      loading: false,
      score: initialScore,
      tab: 'overview',
      tabs: allowedTabs,

      profile: {
        nickname: seed.nickname || '',
        avatar_url: seed.avatar_url || '',
        grade: seed.grade || '',
        major_id: seed.major_id != null ? String(seed.major_id) : '',
        major_name: seed.major_name || '',
      },
      avatarOptions: AVATAR_OPTIONS,
      profileOpen: false,
      profileSaving: false,
      profileError: '',
      profileForm: {nickname: '', avatar_url: '', grade: '', major_id: ''},
      majors: [],
      majorsLoading: false,
      _profileA11y: null,

      chartReady: false,
      chartHasData: false,

      logs: [], logsTotal: 0, logsPage: 1, logsLoading: false, logsLoaded: false, logsError: '',
      quota: null, quotaError: '', exchangeCount: 1, exchangeMsg: '', exchangeLoading: false,
      keyInfo: null, keyLoaded: false, keyEditing: false, keyError: '', keyLoading: false,
      notifActionLoading: false, busyFavorite: '', busyFollow: '',
      keyForm: {base_url: '', api_key: '', model_short: '', model_medium: '', model_long: ''},
      notifs: [], notifsTotal: 0, notifsPage: 1, notifsLoading: false, notifsLoaded: false, notifsError: '',
      favs: [], favsTotal: 0, favsPage: 1, favsLoading: false, favsLoaded: false, favsError: '',
      follows: [], followsTotal: 0, followsPage: 1, followsLoading: false, followsLoaded: false, followsError: '',

      contentLoaded: false,
      myPosts: [], myPostsTotal: 0, myPostsPage: 1, myPostsLoading: false, myPostsError: '',
      myResources: [], myResourcesTotal: 0, myResourcesPage: 1, myResourcesLoading: false, myResourcesError: '',
      myChats: [], myChatsTotal: 0, myChatsPage: 1, myChatsLoading: false, myChatsError: '',

      REASON_LABELS: {
        upload_approved: '资料审核通过',
        answer_accepted: '回答被采纳',
        download_cost: '下载资料支出',
        download_share: '资料下载分成',
        download_reward: '资料被下载奖励',
        quota_exchange: '兑换 AI 额度',
        post_featured: '经验帖设为精华',
        bounty_escrow: '发布求援托管悬赏',
        bounty_award: '求援响应获得悬赏',
        co_review_reward: '完成协审奖励',
      },

      reasonLabel(reason) {
        return this.REASON_LABELS[reason] || '其他积分变动';
      },

      boardLabel(board) {
        return {qa: '知屿问答', discuss: '讨论区', experience: '经验长廊', bounty: '资料求援'}[board] || '其他板块';
      },

      statusLabel(status) {
        return {active: '正常', muted: '禁言中', frozen: '已冻结', pending: '待审核', disabled: '已停用'}[status] || '未知状态';
      },

      reviewStatusLabel(status) {
        return {approved: '已上架', co_reviewing: '审核中', pending: '预检中', rejected: '已驳回'}[status] || status;
      },

      reviewStatusClass(status) {
        if (status === 'approved') return 'badge-brand';
        if (status === 'rejected') return 'badge-danger';
        if (status === 'co_reviewing') return 'badge-accent';
        return 'badge-slate';
      },

      get favResources() { return this.favs.filter((f) => f.target_type === 'resource'); },
      get favPosts() { return this.favs.filter((f) => f.target_type === 'post'); },
      get followCourses() { return this.follows.filter((f) => f.target_type === 'course'); },
      get followUsers() { return this.follows.filter((f) => f.target_type === 'user'); },

      syncTabFromHash() {
        var hash = (typeof window !== 'undefined' && window.location && window.location.hash) || '';
        if (hash === '#notifications' || hash.startsWith('#notification-')) {
          this.tab = 'notifications';
        } else if (hash === '#content') {
          this.tab = 'content';
          this.ensureContentLoaded();
        } else if (hash === '#social') {
          this.tab = 'social';
        } else if (hash === '#ai') {
          this.tab = 'ai';
        } else if (hash === '#score-logs' || hash === '#overview') {
          this.tab = 'overview';
        }
      },

      setTab(name) {
        if (!allowedTabs.includes(name) || this.tab === name) return;
        this.tab = name;
        if (name === 'content') this.ensureContentLoaded();
        if (name === 'overview') {
          this.$nextTick(() => this.renderGrowthChart());
        }
        if (typeof window !== 'undefined' && window.ZY && window.ZY.motion) {
          ZY.motion.tabs(this.$el);
        }
      },

      nextTab(direction) {
        var idx = allowedTabs.indexOf(this.tab);
        this.setTab(allowedTabs[(idx + direction + allowedTabs.length) % allowedTabs.length]);
      },

      firstTab() { this.setTab(allowedTabs[0]); },
      lastTab() { this.setTab(allowedTabs[allowedTabs.length - 1]); },

      ensureContentLoaded() {
        if (this.contentLoaded) return;
        this.contentLoaded = true;
        this.loadMyPosts(false);
        this.loadMyResources(false);
        this.loadMyChats(false);
      },

      loadAll() {
        this.syncTabFromHash();
        if (typeof window !== 'undefined' && window.addEventListener) {
          window.addEventListener('hashchange', () => this.syncTabFromHash());
          window.addEventListener('zy:theme-change', () => {
            if (this.tab === 'overview') this.renderGrowthChart();
          });
          window.addEventListener('resize', () => {
            if (growthChartInstance) growthChartInstance.resize();
          });
        }
        if (typeof this.$nextTick === 'function' && typeof document !== 'undefined') {
          this.$nextTick(() => {
            var modal = document.getElementById('profile-modal');
            if (modal && window.ZY && ZY.bindModalA11y) {
              this._profileA11y = ZY.bindModalA11y(modal, {
                isOpen: () => this.profileOpen,
                onEscape: () => { if (!this.profileSaving) this.profileOpen = false; },
              });
              if (typeof this.$watch === 'function') {
                this.$watch('profileOpen', () => { if (this._profileA11y) this._profileA11y.sync(); });
              }
            }
          });
        }
        this.loadLogs();
        this.loadQuota();
        this.loadKey();
        this.loadNotifs();
        this.loadFavs();
        this.loadFollows();
        if (this.tab === 'content') this.ensureContentLoaded();
      },

      async openProfileModal() {
        this.profileError = '';
        this.profileForm = {
          nickname: this.profile.nickname || '',
          avatar_url: this.profile.avatar_url || '',
          grade: this.profile.grade || '',
          major_id: this.profile.major_id ? String(this.profile.major_id) : '',
        };
        this.profileOpen = true;
        if (!this.majors.length && !this.majorsLoading) {
          this.majorsLoading = true;
          try {
            var data = await ZY.api.get('/api/majors');
            this.majors = data.items || [];
          } catch (e) {
            /* 专业列表暂不可用时允许先修改昵称/头像 */
          } finally {
            this.majorsLoading = false;
          }
        }
      },

      selectAvatar(url) {
        this.profileForm.avatar_url = this.profileForm.avatar_url === url ? '' : url;
      },

      async saveProfile() {
        var nick = (this.profileForm.nickname || '').trim();
        if (nick.length < 2 || nick.length > 32) {
          this.profileError = '昵称长度需在 2~32 个字符之间';
          return;
        }
        this.profileSaving = true;
        this.profileError = '';
        try {
          var data = await ZY.api.patch('/api/users/me', {
            nickname: nick,
            avatar_url: this.profileForm.avatar_url || '',
            grade: (this.profileForm.grade || '').trim(),
            major_id: this.profileForm.major_id ? Number(this.profileForm.major_id) : null,
          });
          this.profile = {
            nickname: data.nickname || nick,
            avatar_url: data.avatar_url || '',
            grade: data.grade || '',
            major_id: data.major ? String(data.major.id) : '',
            major_name: data.major ? data.major.name : '',
          };
          syncNavbarProfile(this.profile);
          this.profileOpen = false;
          if (window.ZY && ZY.toast) ZY.toast('个人资料已更新', 'success');
        } catch (e) {
          this.profileError = e.message || '保存失败，请检查输入后重试';
        } finally {
          this.profileSaving = false;
        }
      },

      async renderGrowthChart() {
        if (typeof document === 'undefined' || !document.getElementById) return;
        var container = document.getElementById('me-growth-chart');
        if (!container) return;

        var buckets = {};
        for (var i = 0; i < this.logs.length; i++) {
          var log = this.logs[i];
          if (!log || !(log.delta > 0)) continue;
          var label = this.reasonLabel(log.reason);
          buckets[label] = (buckets[label] || 0) + Number(log.delta || 0);
        }
        var entries = Object.keys(buckets).map((k) => ({name: k, value: buckets[k]}))
          .sort((a, b) => b.value - a.value);
        this.chartHasData = entries.length > 0;
        if (!entries.length) {
          if (growthChartInstance) {
            growthChartInstance.dispose();
            growthChartInstance = null;
          }
          return;
        }

        var ok = await ensureEcharts();
        if (!ok || !window.echarts || !container.isConnected) return;
        if (!growthChartInstance) growthChartInstance = window.echarts.init(container);
        var isDark = document.documentElement && document.documentElement.dataset &&
          document.documentElement.dataset.theme === 'dark';
        var labelColor = isDark ? '#b4cad6' : '#364d5a';
        var splitColor = isDark ? 'rgba(148, 194, 182, 0.14)' : '#e6efeb';
        var barStart = isDark ? '#10b981' : '#057a55';
        var barEnd = isDark ? '#34d399' : '#10b981';

        growthChartInstance.setOption({
          textStyle: {fontFamily: CHART_FONT, color: labelColor, fontSize: 12},
          tooltip: {
            trigger: 'axis',
            axisPointer: {
              type: 'shadow',
              shadowStyle: {color: isDark ? 'rgba(52, 211, 153, 0.08)' : 'rgba(5, 122, 85, 0.06)'},
            },
            backgroundColor: isDark ? 'rgba(13, 30, 38, 0.88)' : 'rgba(255, 255, 255, 0.90)',
            borderColor: isDark ? 'rgba(148, 194, 182, 0.24)' : 'rgba(15, 36, 48, 0.10)',
            borderWidth: 1,
            textStyle: {fontFamily: CHART_FONT, color: isDark ? '#f1f5f9' : '#0f2430', fontSize: 12},
            extraCssText: 'backdrop-filter: blur(12px); border-radius: 12px; box-shadow: 0 10px 28px -8px rgba(15, 36, 48, 0.18);',
          },
          grid: {left: 112, right: 24, top: 14, bottom: 20},
          xAxis: {
            type: 'value',
            axisLabel: {color: labelColor, fontSize: 11},
            splitLine: {lineStyle: {color: splitColor}},
          },
          yAxis: {
            type: 'category',
            data: entries.map((e) => e.name).reverse(),
            axisLabel: {color: labelColor, fontSize: 12},
            axisLine: {lineStyle: {color: splitColor}},
          },
          series: [{
            name: '贡献分增量',
            type: 'bar',
            barWidth: 16,
            data: entries.map((e) => e.value).reverse(),
            itemStyle: {
              borderRadius: [0, 6, 6, 0],
              color: new window.echarts.graphic.LinearGradient(0, 0, 1, 0, [
                {offset: 0, color: barStart},
                {offset: 1, color: barEnd},
              ]),
            },
          }],
        });
        this.chartReady = true;
      },

      async loadLogs(append) {
        if (this.logsLoading) return;
        var page = append ? this.logsPage + 1 : 1;
        this.logsLoading = true;
        this.logsError = '';
        try {
          var data = await ZY.api.get('/api/users/me/score-logs?page=' + page + '&size=20');
          this.logs = append ? this.logs.concat(data.items || []) : (data.items || []);
          this.logsTotal = data.total || 0;
          this.logsPage = page;
          this.logsLoaded = true;
          if (this.tab === 'overview') {
            this.$nextTick(() => this.renderGrowthChart());
          }
        } catch (e) {
          this.logsError = e.message;
        } finally {
          this.logsLoading = false;
        }
      },

      setScore(score) {
        this.score = score;
        var top = document.getElementById('top-score');
        if (top) top.textContent = score;
      },

      async loadMyPosts(append) {
        if (this.myPostsLoading) return;
        var page = append ? this.myPostsPage + 1 : 1;
        this.myPostsLoading = true;
        this.myPostsError = '';
        try {
          var data = await ZY.api.get('/api/users/me/posts?page=' + page + '&size=10');
          this.myPosts = append ? this.myPosts.concat(data.items || []) : (data.items || []);
          this.myPostsTotal = data.total || 0;
          this.myPostsPage = page;
        } catch (e) {
          this.myPostsError = e.message;
        } finally {
          this.myPostsLoading = false;
        }
      },

      async loadMyResources(append) {
        if (this.myResourcesLoading) return;
        var page = append ? this.myResourcesPage + 1 : 1;
        this.myResourcesLoading = true;
        this.myResourcesError = '';
        try {
          var data = await ZY.api.get('/api/users/me/resources?page=' + page + '&size=10');
          this.myResources = append ? this.myResources.concat(data.items || []) : (data.items || []);
          this.myResourcesTotal = data.total || 0;
          this.myResourcesPage = page;
        } catch (e) {
          this.myResourcesError = e.message;
        } finally {
          this.myResourcesLoading = false;
        }
      },

      async loadMyChats(append) {
        if (this.myChatsLoading) return;
        var page = append ? this.myChatsPage + 1 : 1;
        this.myChatsLoading = true;
        this.myChatsError = '';
        try {
          var data = await ZY.api.get('/api/chat/history?page=' + page + '&size=10');
          this.myChats = append ? this.myChats.concat(data.items || []) : (data.items || []);
          this.myChatsTotal = data.total || 0;
          this.myChatsPage = page;
        } catch (e) {
          this.myChatsError = e.message;
        } finally {
          this.myChatsLoading = false;
        }
      },

      async loadQuota() {
        this.quotaError = '';
        try { this.quota = await ZY.api.get('/api/users/me/quota'); }
        catch (e) { this.quotaError = e.message; }
      },

      exchange() {
        var count = Number(this.exchangeCount);
        if (!Number.isInteger(count) || count < 1 || count > 100 || !this.quota) {
          this.quotaError = '兑换次数须为 1~100 的整数';
          return;
        }
        var cost = count * this.quota.exchange_rate;
        this.$dispatch('zy-ask', {
          title: '确认兑换 AI 额度',
          message: '将消耗 ' + cost + ' 贡献分，兑换 ' + count + ' 次 AI 额度；当前贡献分 ' +
            this.score + ' 分，兑换后剩余 ' + (this.score - cost) + ' 分。',
          confirmText: '确认兑换',
          onConfirm: () => this.doExchange(count),
        });
      },

      async doExchange(count) {
        if (this.exchangeLoading) return;
        this.exchangeLoading = true;
        this.quotaError = '';
        this.exchangeMsg = '';
        var before = this.quota ? this.quota.bonus_balance : 0;
        try {
          var data = await ZY.api.post('/api/users/me/quota/exchange', {count: count});
          this.setScore(data.score);
          this.exchangeMsg = '兑换成功：新增 ' + (data.bonus_balance - before) + ' 次额度，消耗 ' +
            data.spent + ' 贡献分，剩余 ' + data.score + ' 分。';
          ZY.toast('兑换成功', 'success');
          await this.loadQuota();
        } catch (e) {
          this.quotaError = e.message;
        } finally {
          this.exchangeLoading = false;
        }
      },

      async loadKey() {
        this.keyError = '';
        try {
          this.keyInfo = await ZY.api.get('/api/users/me/llm-key');
        } catch (e) {
          if (e.status === 404) this.keyInfo = null;
          else this.keyError = e.message;
        } finally {
          // 首次请求完成前不渲染配置表单，避免"未配置 Key"表单闪现误导用户填写
          this.keyLoaded = true;
        }
      },

      startEdit() {
        this.keyEditing = true;
        this.keyError = '';
        this.keyForm = {
          base_url: (this.keyInfo && this.keyInfo.base_url) || '',
          api_key: '',
          model_short: (this.keyInfo && this.keyInfo.model_short) || '',
          model_medium: (this.keyInfo && this.keyInfo.model_medium) || '',
          model_long: (this.keyInfo && this.keyInfo.model_long) || '',
        };
      },

      async saveKey() {
        this.keyError = '';
        if (!this.keyForm.base_url.trim()) { this.keyError = '请填写 Base URL'; return; }
        if (!this.keyForm.api_key.trim()) { this.keyError = '请填写 API Key'; return; }
        this.keyLoading = true;
        try {
          await ZY.api.put('/api/users/me/llm-key', {
            base_url: this.keyForm.base_url.trim(),
            api_key: this.keyForm.api_key.trim(),
            model_short: this.keyForm.model_short.trim() || null,
            model_medium: this.keyForm.model_medium.trim() || null,
            model_long: this.keyForm.model_long.trim() || null,
          });
          this.keyEditing = false;
          this.keyForm.api_key = '';
          ZY.toast('Key 已保存', 'success');
          await this.loadKey();
          await this.loadQuota();
        } catch (e) {
          this.keyError = e.message;
        } finally {
          this.keyLoading = false;
        }
      },

      deleteKey() {
        this.$dispatch('zy-ask', {
          title: '删除自定义 Key',
          message: '确定删除自定义 Key？删除后 AI 问答将回到平台额度通道。',
          confirmText: '删除',
          danger: true,
          onConfirm: () => this.doDeleteKey(),
        });
      },

      async doDeleteKey() {
        this.keyLoading = true;
        this.keyError = '';
        try {
          await ZY.api.del('/api/users/me/llm-key');
          this.keyEditing = false;
          ZY.toast('已删除自定义 Key', 'success');
          await this.loadKey();
          await this.loadQuota();
        } catch (e) {
          this.keyError = e.message;
        } finally {
          this.keyLoading = false;
        }
      },

      async loadNotifs(append) {
        if (this.notifsLoading) return;
        var page = append ? this.notifsPage + 1 : 1;
        this.notifsLoading = true;
        this.notifsError = '';
        try {
          var data = await ZY.api.get('/api/notifications?page=' + page + '&size=20');
          this.notifs = append ? this.notifs.concat(data.items || []) : (data.items || []);
          this.notifsTotal = data.total || 0;
          this.notifsPage = page;
          this.notifsLoaded = true;
        } catch (e) {
          this.notifsError = e.message;
        } finally {
          this.notifsLoading = false;
        }
      },

      async markAllRead() {
        if (this.notifActionLoading) return;
        this.notifActionLoading = true;
        var unread = this.notifs.filter((n) => !n.is_read).length;
        try {
          await ZY.api.post('/api/notifications/read', {});
          for (var i = 0; i < this.notifs.length; i++) this.notifs[i].is_read = true;
          updateUnreadBadge(-unread);
          ZY.toast('已全部标记为已读', 'success');
        } catch (e) {
          this.notifsError = e.message;
        } finally {
          this.notifActionLoading = false;
        }
      },

      async openNotif(n) {
        if (!n.is_read) {
          try {
            await ZY.api.post('/api/notifications/read', {ids: [n.id]});
            n.is_read = true;
            updateUnreadBadge(-1);
          } catch (e) { /* 已读失败不阻止打开通知目标 */ }
        }
        if (n.link) window.location.href = n.link;
        else {
          var row = document.getElementById('notification-' + n.id);
          if (row && row.focus) row.focus();
        }
      },

      async loadFavs(append) {
        if (this.favsLoading) return;
        var page = append ? this.favsPage + 1 : 1;
        this.favsLoading = true;
        this.favsError = '';
        try {
          var data = await ZY.api.get('/api/favorites?page=' + page + '&size=20');
          this.favs = append ? this.favs.concat(data.items || []) : (data.items || []);
          this.favsTotal = data.total || 0;
          this.favsPage = page;
          this.favsLoaded = true;
        } catch (e) {
          this.favsError = e.message;
        } finally {
          this.favsLoading = false;
        }
      },

      favoriteKey(f) { return f.target_type + ':' + f.target_id; },

      async unfavorite(f) {
        var key = this.favoriteKey(f);
        if (this.busyFavorite) return;
        this.busyFavorite = key;
        this.favsError = '';
        try {
          await ZY.api.del('/api/favorites', {target_type: f.target_type, target_id: f.target_id});
          this.favs = this.favs.filter((x) => x !== f);
          this.favsTotal = Math.max(0, this.favsTotal - 1);
          ZY.toast('已取消收藏', 'success');
        } catch (e) {
          this.favsError = e.message;
        } finally {
          this.busyFavorite = '';
        }
      },

      async loadFollows(append) {
        if (this.followsLoading) return;
        var page = append ? this.followsPage + 1 : 1;
        this.followsLoading = true;
        this.followsError = '';
        try {
          var data = await ZY.api.get('/api/follows?page=' + page + '&size=20');
          this.follows = append ? this.follows.concat(data.items || []) : (data.items || []);
          this.followsTotal = data.total || 0;
          this.followsPage = page;
          this.followsLoaded = true;
        } catch (e) {
          this.followsError = e.message;
        } finally {
          this.followsLoading = false;
        }
      },

      followKey(f) { return f.target_type + ':' + f.target_id; },

      async unfollow(f) {
        var key = this.followKey(f);
        if (this.busyFollow) return;
        this.busyFollow = key;
        this.followsError = '';
        try {
          await ZY.api.del('/api/follows', {target_type: f.target_type, target_id: f.target_id});
          this.follows = this.follows.filter((x) => x !== f);
          this.followsTotal = Math.max(0, this.followsTotal - 1);
          ZY.toast('已取消关注', 'success');
        } catch (e) {
          this.followsError = e.message;
        } finally {
          this.busyFollow = '';
        }
      },
    };
  }

  window.mePage = mePage;
})();
