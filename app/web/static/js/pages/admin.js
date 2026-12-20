/* 管理后台交互（admin.html，v1.1 CSP 外置）。
 * majorImport / adminCourses / createCourse / adminUsers / userRow / adminConfig /
 * adminReports / adminDashboard —— 六个 Tab 的数据源。
 * 注意：本文件须在 Alpine 启动前执行（模板 head 块内同步加载，勿加 defer）。
 * v1.1：删除私有 adminApi/adminPost 封装（全站第三套），统一走 ZY.api；
 * 保存 / 任命 / 裁决 / 处理成功均给 ZY.toast 反馈；时间统一 ZY.relTime（模板侧）。 */
(function () {
  'use strict';

  const CHART_FONT = 'Manrope, "Noto Sans SC", sans-serif';

  // ECharts 只在运营看板首次打开时加载（约 1MB），不在后台首屏阻塞其他 Tab。
  let echartsLoading = null;
  function ensureEcharts() {
    if (window.echarts) return Promise.resolve(true);
    if (!echartsLoading) {
      echartsLoading = new Promise(function (resolve, reject) {
        const script = document.createElement('script');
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

  function adminTabs() {
    const allowed = ['review', 'space', 'users', 'config', 'reports', 'dashboard'];
    return {
      tab: 'review',
      init() {
        const current = new URLSearchParams(window.location.search).get('tab');
        this.tab = allowed.includes(current) ? current : 'review';
        window.addEventListener('popstate', () => {
          const tab = new URLSearchParams(window.location.search).get('tab');
          this.tab = allowed.includes(tab) ? tab : 'review';
          this.notify();
        });
        this.notify();
      },
      setTab(tab) {
        if (!allowed.includes(tab)) return;
        this.tab = tab;
        const params = new URLSearchParams(window.location.search);
        if (tab === 'review') params.delete('tab'); else params.set('tab', tab);
        window.history.pushState({}, '', window.location.pathname + (params.toString() ? '?' + params : ''));
        this.notify();
        if (window.ZY.motion) ZY.motion.tabs(this.$el);
      },
      nextTab(direction) {
        const index = allowed.indexOf(this.tab);
        this.setTab(allowed[(index + direction + allowed.length) % allowed.length]);
      },
      firstTab() { this.setTab(allowed[0]); },
      lastTab() { this.setTab(allowed[allowed.length - 1]); },
      notify() { this.$nextTick(() => window.dispatchEvent(new CustomEvent('admin:tab', {detail: this.tab}))); },
    };
  }

  // 管理后台首屏 KPI 概览：并发汇总终审队列、协审中、待审批课程与待处理举报
  function adminOverview() {
    return {
      loading: false,
      loaded: false,
      error: '',
      finalPending: null,
      coPending: null,
      coursesPending: null,
      reportsOpen: null,
      onTab(tab) { if (tab === 'review' && !this.loaded && !this.loading) this.load(); },
      async load() {
        this.loading = true; this.error = '';
        try {
          const [tasksRes, coursesRes, reportsRes] = await Promise.all([
            ZY.api.get('/api/admin/review/tasks'),
            ZY.api.get('/api/admin/courses?status=pending&page=1&size=1'),
            ZY.api.get('/api/admin/reports?status=open&page=1&size=1'),
          ]);
          const tasks = (tasksRes && tasksRes.items) || [];
          this.finalPending = tasks.filter(t => t.stage === 'final').length;
          this.coPending = tasks.filter(t => t.stage === 'co_review').length;
          this.coursesPending = Number((coursesRes && coursesRes.total) || 0);
          this.reportsOpen = Number((reportsRes && reportsRes.total) || 0);
          this.loaded = true;
        } catch (e) {
          this.error = e.message;
        } finally {
          this.loading = false;
        }
      },
    };
  }

  // 专业批量导入：优先按 JSON 解析，失败按逐行「名称,代码」解析
  function majorImport() {
    return {
      text: '', loading: false, error: '', result: '',
      parseItems() {
        const raw = this.text.trim();
        if (!raw) throw new Error('请输入专业名单');
        if (raw.startsWith('[')) {
          const arr = JSON.parse(raw);
          return arr.map(it => ({name: String(it.name || '').trim(),
                                code: it.code ? String(it.code).trim() : null}));
        }
        return raw.split('\n').map(line => line.trim()).filter(Boolean).map(line => {
          const parts = line.split(/[,，]/);
          return {name: parts[0].trim(), code: parts[1] ? parts[1].trim() : null};
        });
      },
      async submit() {
        this.loading = true; this.error = ''; this.result = '';
        try {
          const items = this.parseItems();
          if (!items.length || items.some(it => !it.name)) throw new Error('存在空名称行，请检查格式');
          const data = await ZY.api.post('/api/admin/majors', {items: items});
          this.result = '导入完成：新增 ' + data.created + ' 个，跳过已存在 ' + data.skipped + ' 个';
          this.text = '';
          ZY.toast('专业导入完成', 'success');
          window.dispatchEvent(new CustomEvent('admin:majors-changed', {detail: data}));
        } catch (e) { this.error = e.message; }
        finally { this.loading = false; }
      },
    };
  }

  // 专业管理：列表（含引用计数）+ 单个新增 + 删除（有课程空间时需先删除课程）
  function adminMajors() {
    return {
      items: [], total: 0, loaded: false, loading: false, busyId: null,
      error: '', result: '', form: {name: '', code: ''},
      onTab(tab) { if (tab === 'space' && !this.loaded && !this.loading) this.load(); },
      onMajorsChanged() { if (!this.loading) this.load(); },
      async load() {
        this.loading = true; this.error = '';
        try {
          const data = await ZY.api.get('/api/admin/majors');
          this.items = data.items || [];
          this.total = data.total || 0;
          this.loaded = true;
        } catch (e) { this.error = e.message; }
        finally { this.loading = false; }
      },
      async create() {
        if (this.loading) return;
        this.error = ''; this.result = '';
        const name = this.form.name.trim();
        const code = this.form.code.trim();
        if (!name) { this.error = '请填写专业名称'; return; }
        this.loading = true;
        let created = false;
        try {
          const data = await ZY.api.post('/api/admin/majors', {
            items: [{name: name, code: code || null}],
          });
          if (!data.created) {
            this.error = '已存在同名专业「' + name + '」';
          } else {
            this.result = '已新增专业「' + name + '」';
            this.form = {name: '', code: ''};
            ZY.toast('专业已新增', 'success');
            created = true;
          }
        } catch (e) { this.error = e.message; }
        finally { this.loading = false; }
        if (created) window.dispatchEvent(new CustomEvent('admin:majors-changed'));
      },
      askDelete(m) {
        this.error = ''; this.result = '';
        if (m.course_count > 0) {
          this.error = '专业「' + m.name + '」下还有 ' + m.course_count
            + ' 个课程空间，请先在「公共课程空间」删除课程后再删除专业';
          ZY.toast(this.error, 'error');
          return;
        }
        const extra = (m.user_count || m.post_count)
          ? '该专业下有 ' + m.user_count + ' 位用户、' + m.post_count
            + ' 篇帖子；删除后这些用户的专业与帖子的专业标记将置空（内容保留）。'
          : '该专业下没有课程空间、用户或帖子引用。';
        this.$dispatch('zy-ask', {
          title: '删除专业',
          message: '确认删除专业「' + m.name + '」？' + extra + '此操作不可恢复。',
          confirmText: '删除专业', danger: true,
          onConfirm: () => this.deleteMajor(m),
        });
      },
      async deleteMajor(m) {
        if (this.busyId !== null) return;
        this.busyId = m.id; this.error = ''; this.result = '';
        let removed = false;
        try {
          await ZY.api.del('/api/admin/majors/' + m.id);
          this.result = '已删除专业「' + m.name + '」';
          ZY.toast('专业已删除', 'success');
          removed = true;
        } catch (e) {
          this.error = e.message;
          ZY.toast(e.message, 'error');
        } finally { this.busyId = null; }
        if (removed) window.dispatchEvent(new CustomEvent('admin:majors-changed'));
      },
    };
  }

  // 公共课程列表：状态过滤 + 审批通过 / 停用
  function adminCourses() {
    return {
      status: '', items: [], total: 0, page: 1, size: 20, loading: false, loaded: false, error: '', busyCourse: null,
      statusLabel(s) { return {active: '已开通', pending: '待审批', disabled: '已停用'}[s] || '未知状态'; },
      onTab(tab) { if (tab === 'space' && !this.loaded && !this.loading) this.load(1); },
      async load(page) {
        this.page = Math.max(1, page || 1);
        this.loading = true; this.error = '';
        try {
          const data = await ZY.api.get('/api/admin/courses?page=' + this.page + '&size=' + this.size
            + (this.status ? '&status=' + this.status : ''));
          this.items = data.items || [];
          this.total = data.total || 0;
          this.loaded = true;
        } catch (e) { this.error = e.message; }
        finally { this.loading = false; }
      },
      setStatus(c, status) {
        if (status === 'disabled') {
          // 停用为破坏性操作：全局 confirmModal 确认后再提交
          this.$dispatch('zy-ask', {
            title: '停用课程',
            message: '确认停用课程「' + c.name + '」？停用后不再公开展示。',
            confirmText: '停用', danger: true,
            onConfirm: () => this.applyStatus(c, status),
          });
          return;
        }
        this.applyStatus(c, status);
      },
      async applyStatus(c, status) {
        if (this.busyCourse !== null) return;
        this.busyCourse = c.id; this.error = '';
        try {
          await ZY.api.patch('/api/admin/courses/' + c.id, {status: status});
          c.status = status;
          ZY.toast(status === 'active' ? '课程已开通' : '课程已停用', 'success');
          // 当前状态过滤下列表已变化（如 pending→active），重新拉取以免留下过期行。
          await this.load(this.page);
        } catch (e) { this.error = e.message; }
        finally { this.busyCourse = null; }
      },
      askDelete(c) {
        this.$dispatch('zy-ask', {
          title: '彻底删除公共课程',
          message: '确认彻底删除公共课程「' + c.name + '」？将删除课程、章节、公共资料/资源、切块、向量索引与审核任务；课程下社区帖子保留但解除课程关联，AI 问答历史保留但解除关联，已发放贡献分不追回。此操作不可恢复。',
          confirmText: '彻底删除', danger: true,
          onConfirm: () => this.deleteCourse(c),
        });
      },
      async deleteCourse(c) {
        if (this.busyCourse !== null) return;
        this.busyCourse = c.id; this.error = '';
        try {
          await ZY.api.del('/api/admin/courses/' + c.id);
          ZY.toast('公共课程已彻底删除', 'success');
          await this.load(this.page);
        } catch (e) {
          this.error = e.message;
          ZY.toast(e.message, 'error');
        } finally { this.busyCourse = null; }
      },
    };
  }

  // 创建课程：管理员直接 active；专业列表取自 GET /api/majors
  function createCourse() {
    return {
      majors: [], majorsLoaded: false, form: {name: '', major_id: '', description: ''},
      loading: false, error: '', result: '',
      onTab(tab) { if (tab === 'space' && !this.majorsLoaded && !this.loading) this.loadMajors(); },
      async loadMajors() {
        try {
          const data = await ZY.api.get('/api/majors');
          this.majors = data.items || []; this.majorsLoaded = true;
        } catch (e) { this.error = e.message; }
      },
      async submit() {
        this.error = ''; this.result = '';
        if (!this.form.name.trim()) { this.error = '请填写课程名'; return; }
        if (!this.form.major_id) { this.error = '请选择所属专业'; return; }
        this.loading = true;
        try {
          const data = await ZY.api.post('/api/courses', {
            name: this.form.name.trim(),
            major_id: Number(this.form.major_id),
            description: this.form.description.trim() || null,
          });
          this.result = '已创建并开通：' + data.name;
          this.form = {name: '', major_id: '', description: ''};
          ZY.toast('课程已创建并开通', 'success');
        } catch (e) { this.error = e.message; }
        finally { this.loading = false; }
      },
    };
  }

  // 用户治理：搜索 + 分页首屏
  function adminUsers() {
    return {
      q: '', items: [], total: 0, page: 1, size: 20, loading: false, loaded: false, error: '',
      onTab(tab) { if (tab === 'users' && !this.loaded && !this.loading) this.load(1); },
      async load(page) {
        this.page = Math.max(1, page || 1);
        this.loading = true; this.error = '';
        try {
          const data = await ZY.api.get('/api/admin/users?page=' + this.page + '&size=' + this.size
            + (this.q.trim() ? '&q=' + encodeURIComponent(this.q.trim()) : ''));
          this.items = data.items || [];
          this.total = data.total || 0;
          this.loaded = true;
        } catch (e) { this.error = e.message; }
        finally { this.loading = false; }
      },
    };
  }

  // 单行用户：角色任命 / 信用裁决 / 信用明细（展开行内操作）
  function userRow(u) {
    return {
      u: u, open: false, role: u.role, delta: null, reason: '',
      logs: null, logsLoading: false,
      loading: false, error: '', msg: '',
      roleLabel(r) { return {student: '学生', reviewer: '协审员', builder: '共建者', admin: '管理员'}[r] || '未知角色'; },
      statusLabel(s) { return {active: '正常', muted: '禁言中', frozen: '已冻结'}[s] || '未知状态'; },
      async setRole() {
        if (this.role === this.u.role) { this.error = '角色未变更'; this.msg = ''; return; }
        this.loading = true; this.error = ''; this.msg = '';
        try {
          const data = await ZY.api.put('/api/admin/users/' + this.u.id + '/role', {role: this.role});
          this.u.role = data.role;
          this.msg = '已任命为「' + this.roleLabel(data.role) + '」';
          ZY.toast(this.msg, 'success');
        } catch (e) { this.error = e.message; this.role = this.u.role; }
        finally { this.loading = false; }
      },
      submitCredit() {
        this.error = ''; this.msg = '';
        if (!Number.isInteger(this.delta) || this.delta === 0) { this.error = '分值须为 ±1~100 的非零整数'; return; }
        if (!this.reason.trim()) { this.error = '请填写裁决理由'; return; }
        this.$dispatch('zy-ask', {
          title: '确认信用裁决', message: '将对「' + this.u.nickname + '」调整信用分 ' + this.delta + '，并可能触发限流、禁言或冻结。',
          confirmText: '提交裁决', danger: this.delta < 0, onConfirm: () => this.applyCredit(),
        });
      },
      async applyCredit() {
        this.loading = true;
        try {
          const data = await ZY.api.post('/api/admin/users/' + this.u.id + '/credit', {
            delta: this.delta, reason: this.reason.trim(),
          });
          this.u.credit = data.credit;
          this.msg = '信用裁决已提交：' + (data.delta >= 0 ? '+' : '') + data.delta
            + '，当前信用分 ' + data.credit;
          this.delta = null; this.reason = '';
          ZY.toast('信用裁决已提交', 'success');
          if (this.logs !== null) await this.loadLogs();
        } catch (e) { this.error = e.message; }
        finally { this.loading = false; }
      },
      async loadLogs() {
        this.logsLoading = true; this.error = '';
        try {
          const data = await ZY.api.get('/api/admin/users/' + this.u.id + '/credit-logs');
          this.logs = data.items || [];
        } catch (e) { this.error = e.message; }
        finally { this.logsLoading = false; }
      },
    };
  }

  // 平台配置：行内编辑生效值 + 保存（PUT），422 detail 行内展示
  function adminConfig() {
    return {
      items: [], drafts: {}, rowErrors: {}, rowMsgs: {}, loaded: false,
      loading: false, error: '', savingKey: '',
      onTab(tab) { if (tab === 'config' && !this.loaded && !this.loading) this.load(); },
      async load() {
        this.loading = true; this.error = '';
        try {
          const data = await ZY.api.get('/api/admin/config');
          this.items = data.items || [];
          this.loaded = true;
          this.drafts = {};
          for (const item of this.items) this.drafts[item.key] = item.value;
        } catch (e) { this.error = e.message; }
        finally { this.loading = false; }
      },
      async save(item) {
        if (this.savingKey) return;
        this.savingKey = item.key;
        this.rowErrors = {...this.rowErrors, [item.key]: ''};
        this.rowMsgs = {...this.rowMsgs, [item.key]: ''};
        try {
          const data = await ZY.api.put('/api/admin/config/' + item.key,
                                        {value: Number(this.drafts[item.key])});
          this.rowMsgs = {...this.rowMsgs,
                          [item.key]: '已保存：' + data.previous + ' → ' + data.value};
          ZY.toast('配置已保存', 'success');
          await this.load();
        } catch (e) {
          this.rowErrors = {...this.rowErrors, [item.key]: e.message};
        } finally { this.savingKey = ''; }
      },
    };
  }

  // 举报处理（v0.8）：GET /api/admin/reports?status=&page=&size=
  // 处理流转：POST /api/admin/reports/{id}/handle {action: processing|resolve|dismiss, note?}
  function adminReports() {
    return {
      status: '', items: [], total: 0, page: 1, size: 20,
      loading: false, loaded: false, error: '', msg: '',
      onTab(tab) { if (tab === 'reports' && !this.loaded && !this.loading) this.load(1); },
      statusLabel(s) {
        return {open: '待处理', processing: '处理中', resolved: '已解决', dismissed: '已驳回'}[s] || '未知状态';
      },
      targetLabel(t) {
        return {resource: '资源', post: '帖子', comment: '评论', user: '用户'}[t] || '其他对象';
      },
      targetLink(r) {
        if (r.target_url && r.target_url.startsWith('/') && !r.target_url.startsWith('//')) return r.target_url;
        if (r.target_type === 'resource') return '/resources/' + r.target_id;
        if (r.target_type === 'post') return '/posts/' + r.target_id;
        return null;
      },
      async load(page) {
        this.page = Math.max(1, page);
        this.loading = true; this.error = ''; this.msg = '';
        try {
          let url = '/api/admin/reports?page=' + this.page + '&size=' + this.size;
          if (this.status) url += '&status=' + this.status;
          const data = await ZY.api.get(url);
          this.items = data.items || [];
          this.total = data.total || 0;
          this.loaded = true;
        } catch (e) { this.error = e.message; }
        finally { this.loading = false; }
      },
      handle(r, action) {
        // 解决 / 驳回可附备注：全局 confirmModal 输入（选填）；开始处理直接提交
        if (action === 'processing') {
          this.submitHandle(r, action, null);
          return;
        }
        this.$dispatch('zy-ask', {
          title: action === 'resolve' ? '解决举报' : '驳回举报',
          withInput: true,
          placeholder: action === 'resolve' ? '处理备注（选填）' : '驳回理由（选填）',
          confirmText: action === 'resolve' ? '解决' : '驳回', danger: action === 'dismiss',
          onConfirm: (note) => this.submitHandle(r, action, note),
        });
      },
      async submitHandle(r, action, note) {
        this.loading = true; this.error = ''; this.msg = '';
        try {
          const body = {action: action};
          if (note && note.trim()) body.note = note.trim();
          await ZY.api.post('/api/admin/reports/' + r.id + '/handle', body);
          this.msg = '已提交处理结果';
          ZY.toast('已提交处理结果', 'success');
          await this.load(this.page);
        } catch (e) { this.error = e.message; }
        finally { this.loading = false; }
      },
    };
  }

  let chartThemesRegistered = false;
  function currentChartTheme() {
    return document.documentElement && document.documentElement.dataset &&
      document.documentElement.dataset.theme === 'dark'
      ? 'knowisle-dark'
      : 'knowisle-light';
  }

  function registerChartThemes() {
    if (chartThemesRegistered || typeof echarts === 'undefined' || typeof echarts.registerTheme !== 'function') return;
    chartThemesRegistered = true;
    echarts.registerTheme('knowisle-light', {
      color: ['#057a55', '#10b981', '#c27803'],
      backgroundColor: 'transparent',
      textStyle: {fontFamily: CHART_FONT, color: '#364d5a'},
      legend: {textStyle: {fontFamily: CHART_FONT, color: '#364d5a'}},
      categoryAxis: {
        axisLine: {lineStyle: {color: '#d6e2dc'}},
        axisLabel: {color: '#526a75'},
        splitLine: {show: false},
      },
      valueAxis: {
        axisLine: {show: false},
        axisLabel: {color: '#526a75'},
        splitLine: {lineStyle: {color: '#ebf1ee', type: 'dashed'}},
      },
      tooltip: {
        backgroundColor: 'rgba(255, 255, 255, 0.90)',
        borderColor: 'rgba(15, 36, 48, 0.12)',
        borderWidth: 1,
        textStyle: {fontFamily: CHART_FONT, color: '#0f2430', fontSize: 12},
        extraCssText: 'backdrop-filter: blur(12px); border-radius: 12px; box-shadow: 0 12px 28px -8px rgba(15, 36, 48, 0.18);',
      },
    });
    echarts.registerTheme('knowisle-dark', {
      color: ['#34d399', '#38bdf8', '#f5b74f'],
      backgroundColor: 'transparent',
      textStyle: {fontFamily: CHART_FONT, color: '#b4cad6'},
      legend: {textStyle: {fontFamily: CHART_FONT, color: '#b4cad6'}},
      categoryAxis: {
        axisLine: {lineStyle: {color: 'rgba(148,194,182,0.22)'}},
        axisLabel: {color: '#84a2b0'},
        splitLine: {show: false},
      },
      valueAxis: {
        axisLine: {show: false},
        axisLabel: {color: '#84a2b0'},
        splitLine: {lineStyle: {color: 'rgba(148,194,182,0.1)', type: 'dashed'}},
      },
      tooltip: {
        backgroundColor: 'rgba(13, 30, 38, 0.88)',
        borderColor: 'rgba(148, 194, 182, 0.24)',
        borderWidth: 1,
        textStyle: {fontFamily: CHART_FONT, color: '#f1f5f9', fontSize: 12},
        extraCssText: 'backdrop-filter: blur(12px); border-radius: 12px; box-shadow: 0 12px 28px -8px rgba(2, 12, 16, 0.45);',
      },
    });
  }

  function areaFill(lightRgbaTop, darkRgbaTop) {
    const top = currentChartTheme() === 'knowisle-dark' ? darkRgbaTop : lightRgbaTop;
    if (typeof echarts !== 'undefined' && echarts.graphic && typeof echarts.graphic.LinearGradient === 'function') {
      return new echarts.graphic.LinearGradient(0, 0, 0, 1, [
        {offset: 0, color: top},
        {offset: 1, color: 'rgba(0,0,0,0)'},
      ]);
    }
    return top;
  }

  // 运营看板（v0.8 / v1.5 双主题增强）：GET /api/admin/dashboard → 指标卡组 + 近 7 天渐变趋势折线
  // 切到该 Tab 时父级派发 admin:tab 事件，此处首次 fetch 并初始化图表；主题切换时自动重绘。
  function adminDashboard() {
    return {
      inited: false, loading: false, error: '', data: null, chart: null, resizeHandler: null, themeHandler: null,
      init() {
        this.resizeHandler = () => { if (this.chart) this.chart.resize(); };
        this.themeHandler = () => {
          if (!this.chart || !this.data) return;
          if (typeof this.chart.dispose === 'function') this.chart.dispose();
          this.chart = null;
          this.$nextTick(() => this.renderChart());
        };
        window.addEventListener('resize', this.resizeHandler);
        window.addEventListener('zy:theme-change', this.themeHandler);
      },
      onTab(tab) {
        if (tab !== 'dashboard') return;
        if (this.inited) {
          this.$nextTick(() => { if (this.chart) this.chart.resize(); });
          return;
        }
        this.inited = true;
        this.$nextTick(() => {
          ensureEcharts().then((ready) => {
            if (!ready) { this.error = '图表组件加载失败，请刷新后重试'; return; }
            this.load();
          });
        });
      },
      async load() {
        this.loading = true; this.error = '';
        try {
          this.data = await ZY.api.get('/api/admin/dashboard');
          this.$nextTick(() => this.renderChart());
        } catch (e) { this.error = e.message; }
        finally { this.loading = false; }
      },
      renderChart() {
        const el = this.$refs.trendChart;
        if (!el || typeof echarts === 'undefined' || !this.data) return;
        registerChartThemes();
        const themeName = currentChartTheme();
        if (!this.chart) this.chart = echarts.init(el, themeName);
        const t = this.data.trend || {};
        this.chart.setOption({
          animation: !(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches),
          animationDuration: 300,
          animationDurationUpdate: 200,
          color: themeName === 'knowisle-dark'
            ? ['#34d399', '#38bdf8', '#f5b74f']
            : ['#057a55', '#10b981', '#c27803'],
          tooltip: {
            trigger: 'axis',
            axisPointer: {
              type: 'line',
              lineStyle: {
                color: themeName === 'knowisle-dark' ? 'rgba(52, 211, 153, 0.35)' : 'rgba(5, 122, 85, 0.28)',
                type: 'dashed',
              },
            },
          },
          legend: {data: ['问答', '发帖', '上传'], right: 0, top: 0},
          grid: {left: 44, right: 18, top: 42, bottom: 26},
          xAxis: {type: 'category', boundaryGap: false, data: t.days || []},
          yAxis: {type: 'value', minInterval: 1},
          series: [
            {
              name: '问答', type: 'line', smooth: true, showSymbol: false,
              lineStyle: {width: 2.5},
              areaStyle: {color: areaFill('rgba(5,122,85,0.22)', 'rgba(52,211,153,0.26)')},
              data: t.qa || [],
            },
            {
              name: '发帖', type: 'line', smooth: true, showSymbol: false,
              lineStyle: {width: 2.5},
              areaStyle: {color: areaFill('rgba(16,185,129,0.16)', 'rgba(56,189,248,0.22)')},
              data: t.posts || [],
            },
            {
              name: '上传', type: 'line', smooth: true, showSymbol: false,
              lineStyle: {width: 2.5},
              areaStyle: {color: areaFill('rgba(194,120,3,0.16)', 'rgba(245,183,79,0.20)')},
              data: t.uploads || [],
            },
          ],
        });
      },
    };
  }

  window.adminTabs = adminTabs;
  window.adminOverview = adminOverview;
  window.majorImport = majorImport;
  window.adminMajors = adminMajors;
  window.adminCourses = adminCourses;
  window.createCourse = createCourse;
  window.adminUsers = adminUsers;
  window.userRow = userRow;
  window.adminConfig = adminConfig;
  window.adminReports = adminReports;
  window.adminDashboard = adminDashboard;
})();
