const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

const root = path.resolve(__dirname, '..');

function makeNode(nodeType, opts = {}) {
  const node = {
    nodeType,
    tagName: (opts.tagName || '').toUpperCase(),
    nodeValue: opts.nodeValue || '',
    childNodes: [],
    parentNode: null,
    attributes: {},
    dataset: {},
    classSet: new Set(opts.classes || []),
    get className() {
      return Array.from(this.classSet).join(' ');
    },
    set className(val) {
      this.classSet = new Set(String(val || '').split(/\s+/).filter(Boolean));
    },
    classList: null,
    setAttribute(k, v) {
      this.attributes[k] = String(v);
      if (k === 'class') this.className = v;
    },
    getAttribute(k) {
      return this.attributes[k] ?? null;
    },
    appendChild(child) {
      child.parentNode = this;
      this.childNodes.push(child);
      return child;
    },
    replaceChild(newNode, oldNode) {
      const idx = this.childNodes.indexOf(oldNode);
      if (idx === -1) return oldNode;
      const inserted = newNode.nodeType === 11 ? newNode.childNodes.slice() : [newNode];
      inserted.forEach((n) => { n.parentNode = this; });
      this.childNodes.splice(idx, 1, ...inserted);
      oldNode.parentNode = null;
      return oldNode;
    },
    scrollIntoView(optsArg) {
      this.scrolledWith = optsArg;
    },
    closest(sel) {
      if (sel === '.cite-pill' && this.classSet.has('cite-pill')) return this;
      return this.parentNode && this.parentNode.closest ? this.parentNode.closest(sel) : null;
    },
  };
  node.classList = {
    contains(name) { return node.classSet.has(name); },
    add(...names) { names.forEach((n) => node.classSet.add(n)); },
    remove(...names) { names.forEach((n) => node.classSet.delete(n)); },
    toggle(name, force) {
      const shouldAdd = force === undefined ? !node.classSet.has(name) : Boolean(force);
      if (shouldAdd) node.classSet.add(name);
      else node.classSet.delete(name);
      return shouldAdd;
    },
  };
  return node;
}

function makePageContext(url = '/', extra = {}) {
  const parsed = new URL(url, 'http://local');
  const factories = {};
  const elements = {};
  const listeners = {};
  const motionCalls = [];

  const document = {
    readyState: 'complete',
    elements,
    addEventListener(name, fn) {
      (listeners['doc:' + name] ||= []).push(fn);
      if (name === 'alpine:init') fn();
    },
    getElementById(id) {
      return elements[id] || null;
    },
    createElement(tag) {
      return makeNode(1, {tagName: tag});
    },
    createTextNode(text) {
      return makeNode(3, {nodeValue: text});
    },
    createDocumentFragment() {
      return makeNode(11);
    },
    body: makeNode(1, {tagName: 'body'}),
  };

  const window = {
    innerWidth: 1280,
    location: {pathname: parsed.pathname, search: parsed.search, hash: '', href: ''},
    document,
    addEventListener(name, fn) { (listeners[name] ||= []).push(fn); },
    dispatchEvent() {},
    localStorage: {
      data: {},
      getItem(k) { return this.data[k] ?? null; },
      setItem(k, v) { this.data[k] = String(v); },
      removeItem(k) { delete this.data[k]; },
    },
    Alpine: {
      data(name, fn) { factories[name] = fn; },
    },
    ZY: {
      api: {
        calls: [],
        async get(u) { this.calls.push(['GET', u]); return {items: [], total: 0}; },
        async post(u, b) { this.calls.push(['POST', u, b]); return {}; },
      },
      drafts: {
        store: {},
        load(k) { return this.store[k] || null; },
        save(k, v) { this.store[k] = v; },
        remove(k) { delete this.store[k]; },
      },
      md: {
        renderInto(el, text) {
          el.renderedText = text;
        },
      },
      motion: {
        reduced() { return false; },
        hero(el) { motionCalls.push(['hero', el]); },
        update(el) { motionCalls.push(['update', el]); },
        tabs(el) { motionCalls.push(['tabs', el]); },
        highlight(el) { motionCalls.push(['highlight', el]); },
        celebrate(opts) {
          motionCalls.push(['celebrate', opts]);
          return Promise.resolve(true);
        },
        flipLayout(targets, mutateFn, opts) {
          motionCalls.push(['flipLayout', targets, opts]);
          if (typeof mutateFn === 'function') mutateFn();
          return Promise.resolve(true);
        },
      },
      toast() {},
      relTime(iso) { return iso ? '刚刚' : ''; },
      setBusy() {},
    },
    CustomEvent: class { constructor(type, opts) { this.type = type; this.detail = opts && opts.detail; } },
    setTimeout,
    clearTimeout,
    setInterval,
    clearInterval,
    URL,
    URLSearchParams,
    Date,
    JSON,
    Math,
    Number,
    String,
    Object,
    Array,
    Promise,
    Error,
    RegExp,
    encodeURIComponent,
    decodeURIComponent,
    console,
    ...extra,
  };
  window.window = window;
  window.globalThis = window;
  const ctx = vm.createContext(window);
  return {ctx, factories, elements, motionCalls, listeners};
}

function runScript(rel, ctx) {
  const code = fs.readFileSync(path.join(root, 'app/web/static/js/pages', rel), 'utf8');
  vm.runInContext(code, ctx, {filename: rel});
}

test('index homeFeed tracks hot_fallback and heroShowcase switches tabs cleanly', async () => {
  const env = makePageContext('/');
  env.elements['hero-stage'] = makeNode(1, {tagName: 'section'});
  env.ctx.ZY.api.get = async (url) => {
    assert.equal(url, '/api/feed');
    return {
      new_resources: [{id: 1, title: 'OS 讲义', course_id: 5, course_name: '操作系统', url: '/resources/1'}],
      hot_posts: [{id: 2, title: '精选讨论', board: 'qa', board_name: '知屿问答', url: '/posts/2', score: 8, comment_count: 3}],
      hot_fallback: true,
    };
  };
  runScript('index.js', env.ctx);
  assert.ok(env.motionCalls.some(([kind]) => kind === 'hero'));

  const feed = env.factories.homeFeed();
  feed.$el = makeNode(1, {tagName: 'section'});
  feed.$nextTick = (fn) => fn();
  await feed.init();
  assert.equal(feed.loading, false);
  assert.equal(feed.hotFallback, true);
  assert.equal(feed.newResources.length, 1);
  assert.equal(feed.hotPosts.length, 1);

  const hero = env.factories.heroShowcase();
  hero.$refs = {panel: makeNode(1, {tagName: 'div'})};
  hero.$nextTick = (fn) => fn();
  hero.setTab('math');
  assert.equal(hero.tab, 'math');
  hero.focusCite(2);
  assert.equal(hero.selectedCite, 2);
});

test('library_chat prefills ?q=, loads history replay, links inline [chunk_id] pills and clears on newChat', async () => {
  const env = makePageContext('/library/chat?course_id=5&q=%E4%BB%80%E4%B9%88%E6%98%AF%E7%BD%AE%E6%8D%A2');
  env.elements['page-data'] = {textContent: JSON.stringify({course_id: 5, course_name: '操作系统', default_scope: 'public'})};
  env.ctx.ZY.drafts.save('chat:5', {question: '旧草稿问题'});
  env.ctx.ZY.api.get = async (url) => {
    env.ctx.ZY.api.calls.push(['GET', url]);
    if (url === '/api/users/me/quota') return {remaining_free: 18, bonus_balance: 2, custom_key: false};
    if (url.startsWith('/api/chat/history')) {
      return {
        total: 1,
        page: 1,
        size: 20,
        items: [{
          id: 91,
          course_id: 5,
          search_scope: 'public',
          question: '什么是缺页中断？',
          answer: '当页表有效位为 0 时触发[pub_d5_0001]，详见代码块。',
          citations: [{chunk_id: 'pub_d5_0001', document_id: 12, snippet: '缺页异常处理'}],
          token_usage: 120,
          latency_ms: 450,
          created_at: '2026-12-10T10:00:00Z',
        }],
      };
    }
    return {};
  };

  runScript('library_chat.js', env.ctx);
  const page = env.ctx.chatPage();
  page.$watch = () => {};
  page.$nextTick = (fn) => fn();
  page.$refs = {questionInput: {focus() {}}, msgBox: {scrollTop: 0, scrollHeight: 400, clientHeight: 400}};
  page.init();
  await new Promise((r) => setTimeout(r, 10));

  assert.equal(page.question, '什么是置换');
  assert.equal(page.historyItems.length, 1);
  assert.equal(page.historyTotal, 1);
  assert.match(page.quotaText(), /今日剩余 20 次/);

  page.selectHistory(page.historyItems[0]);
  assert.equal(page.activeHistoryId, 91);
  assert.equal(page.messages.length, 2);
  assert.equal(page.messages[1].historical, true);

  const aiMsg = page.messages[1];
  const rootEl = makeNode(1, {tagName: 'div'});
  const p = makeNode(1, {tagName: 'p'});
  p.appendChild(makeNode(3, {nodeValue: '请参考[pub_d5_0001]与未收录[pub_d5_9999]。'}));
  const code = makeNode(1, {tagName: 'code'});
  code.appendChild(makeNode(3, {nodeValue: '[pub_d5_0001]'}));
  rootEl.appendChild(p);
  rootEl.appendChild(code);

  page.linkCitations(rootEl, aiMsg);
  const pill = p.childNodes.find((n) => n.tagName === 'BUTTON');
  assert.ok(pill);
  assert.equal(pill.textContent, '[1]');
  assert.equal(pill.classList.contains('cite-pill'), true);
  // 代码块中的 [chunk_id] 应保持原文不替换
  assert.equal(code.childNodes[0].nodeValue, '[pub_d5_0001]');
  // 未命中的 chunk_id 应保留原文本
  assert.ok(p.childNodes.some((n) => n.nodeType === 3 && n.nodeValue.includes('[pub_d5_9999]')));

  const citeCard = makeNode(1, {tagName: 'a'});
  env.elements['cite-' + aiMsg.id + '-pub_d5_0001'] = citeCard;
  page.onMessageClick({target: pill});
  assert.deepEqual({...citeCard.scrolledWith}, {behavior: 'smooth', block: 'center'});
  assert.equal(env.motionCalls.some(([kind, target]) => kind === 'highlight' && target === citeCard), true);

  page.newChat();
  assert.equal(page.activeHistoryId, null);
  assert.equal(page.messages.length, 0);
});

test('library_review grades interactive single-choice quiz, computes accuracy and enforces 10-chapter limit', async () => {
  const env = makePageContext('/library/review');
  runScript('library_review.js', env.ctx);
  const page = env.ctx.reviewPage(null);

  page.chapters = Array.from({length: 12}, (_, idx) => ({id: idx + 1, label: 'Ch ' + (idx + 1)}));
  page.selectAll();
  assert.equal(page.selectedChapters.length, 10);
  assert.match(page.selectionError, /前 10 个/);

  page.clearChapters();
  for (let id = 1; id <= 10; id++) page.toggleChapter(id);
  page.toggleChapter(11);
  assert.equal(page.selectedChapters.length, 10);
  assert.match(page.selectionError, /最多选择 10 个/);

  page.quizChapterId = '1';
  page.courseKey = 'personal:5';
  env.ctx.ZY.api.post = async () => ({
    questions: [
      {type: 'single_choice', question: 'Q1', options: ['opt0', 'opt1', 'opt2', 'opt3'], answer: 'B', explanation: '选 B', chunk_id: 'per_d1_0001', document_id: 2},
      {type: 'single_choice', question: 'Q2', options: ['optA', 'optB', 'optC', 'optD'], answer: 'C', explanation: '选 C', chunk_id: 'per_d1_0002', document_id: 2},
      {type: 'short_answer', question: '简述进程状态', options: [], answer: '就绪运行阻塞', explanation: '', chunk_id: 'per_d1_0003', document_id: 2},
    ],
  });
  await page.generateQuiz();
  assert.equal(page.quizState, 'done');
  assert.equal(page.questions.length, 3);

  // Q1 选对 B (index 1) 并单题提交
  page.pick(0, 1);
  page.checkQuestion(0);
  assert.equal(page.isCorrect(page.questions[0], 0), true);
  assert.equal(page.optionState(page.questions[0], 0, 1), 'correct');
  assert.equal(page.expanded[0], true);

  // Q2 选错 A (index 0) 并一键交卷
  page.pick(1, 0);
  page.submitAll();
  assert.equal(page.isCorrect(page.questions[1], 1), false);
  assert.equal(page.optionState(page.questions[1], 1, 0), 'wrong');
  assert.equal(page.optionState(page.questions[1], 1, 2), 'correct');

  assert.deepEqual({...page.quizStats()}, {totalChoice: 2, answered: 2, graded: 2, correct: 1, accuracy: 50});

  page.resetQuiz();
  assert.deepEqual({...page.quizStats()}, {totalChoice: 2, answered: 0, graded: 0, correct: 0, accuracy: 0});
});

test('login validates safe next URL and advances through sendCode and need_profile steps', async () => {
  const timers = [];
  const envUnsafe = makePageContext('/login?next=//evil.com', {
    setInterval() { timers.push(1); return 1; },
    clearInterval() {},
  });
  runScript('login.js', envUnsafe.ctx);
  assert.equal(envUnsafe.factories.loginForm().next, '/');

  const env = makePageContext('/login?next=%2Fcourses%2F5%3Ftab%3Dqa', {
    setInterval() { timers.push(1); return 99; },
    clearInterval() {},
  });
  env.elements['login-stage'] = makeNode(1, {tagName: 'div'});
  env.ctx.ZY.api.post = async (url) => {
    if (url === '/api/auth/email/code') return {dev_code: '123456'};
    if (url === '/api/auth/email/verify') return {need_profile: true};
    return {};
  };
  env.ctx.ZY.api.get = async (url) => {
    if (url === '/api/majors') return {items: [{id: 1, name: '计算机科学与技术'}]};
    return {};
  };
  runScript('login.js', env.ctx);

  const form = env.factories.loginForm();
  form.$nextTick = (fn) => fn();
  assert.equal(form.next, '/courses/5?tab=qa');

  form.student_no = '20230001';
  form.email = '20230001@school.edu.cn';
  await form.sendCode();
  assert.equal(form.step, 2);
  assert.equal(form.cooldown, 60);
  assert.match(form.hint, /123456/);

  form.code = '123456';
  await form.verify();
  assert.equal(form.step, 3);
  assert.equal(form.majors.length, 1);
  assert.equal(form.majors[0].name, '计算机科学与技术');
});

test('Phase 4 templates and page scripts maintain dual-theme semantic tokens and CSP rules', () => {
  const legacyColorRe = /(?:text|bg|border|divide|ring|from|to|via|hover:bg|hover:text)-(?:slate|gray|zinc|neutral|red|emerald|amber|green|blue|indigo|sky|rose|orange|yellow|teal|cyan)-\d{2,3}/;
  const templates = ['index.html', 'library_chat.html', 'library_review.html', 'login.html', '404.html'];
  for (const name of templates) {
    const html = fs.readFileSync(path.join(root, 'app/web/templates', name), 'utf8');
    assert.equal(legacyColorRe.test(html), false, name + ' contains legacy color class');
    assert.equal(html.includes('bg-white'), false, name + ' contains bg-white');
    assert.equal(html.includes('style='), false, name + ' contains style=');
  }
  const indexHtml = fs.readFileSync(path.join(root, 'app/web/templates/index.html'), 'utf8');
  assert.equal(indexHtml.includes('v0.'), false);

  const chatHtml = fs.readFileSync(path.join(root, 'app/web/templates/library_chat.html'), 'utf8');
  assert.equal(chatHtml.includes('今日剩余'), false);

  for (const file of ['index.js', 'library_chat.js', 'library_review.js', 'login.js']) {
    const js = fs.readFileSync(path.join(root, 'app/web/static/js/pages', file), 'utf8');
    assert.equal(legacyColorRe.test(js), false, file + ' contains legacy color class');
  }
});

test('course_detail filters chapter tree, slices rank podium and redirects quick ask', async () => {
  const chapterLi1 = makeNode(1, {tagName: 'li'});
  const chapterTitle1 = makeNode(1, {tagName: 'button'});
  chapterTitle1.dataset.chapterTitle = '第 1 章 概述';
  const chapterTitleChild = makeNode(1, {tagName: 'button'});
  chapterTitleChild.dataset.chapterTitle = '1.1 进程调度';
  chapterLi1.querySelectorAll = (sel) => (sel === '[data-chapter-title]' ? [chapterTitle1, chapterTitleChild] : []);

  const chapterLi2 = makeNode(1, {tagName: 'li'});
  const chapterTitle2 = makeNode(1, {tagName: 'button'});
  chapterTitle2.dataset.chapterTitle = '第 2 章 内存管理';
  chapterLi2.querySelectorAll = (sel) => (sel === '[data-chapter-title]' ? [chapterTitle2] : []);

  const env = makePageContext('/courses/5');
  env.ctx.history = {replaceState() {}, pushState() {}};
  const resourceGrid = makeNode(1, {tagName: 'div', classes: ['mt-4', 'grid', 'gap-3.5', 'sm:grid-cols-2']});
  const flipCard = makeNode(1, {tagName: 'a'});
  resourceGrid.querySelectorAll = (sel) => (sel === '[data-flip-card]' ? [flipCard] : []);
  env.elements['course-resource-grid'] = resourceGrid;
  env.elements['chapter-tree'] = {
    querySelectorAll(sel) {
      return sel === 'li[data-chapter-id]' ? [chapterLi1, chapterLi2] : [];
    },
  };
  env.ctx.document.querySelectorAll = () => [];
  env.ctx.document.querySelector = () => null;
  env.ctx.ZY.api.get = async (url) => {
    if (url.includes('leaderboard')) {
      return {
        items: [
          {user_id: 1, rank: 1, nickname: 'A', score: 100},
          {user_id: 2, rank: 2, nickname: 'B', score: 90},
          {user_id: 3, rank: 3, nickname: 'C', score: 80},
          {user_id: 4, rank: 4, nickname: 'D', score: 70},
        ],
      };
    }
    return {items: [], total: 0};
  };

  runScript('course_detail.js', env.ctx);
  const page = env.ctx.courseTabs(5, true);
  page.chapterFilter = '进程';
  page.filterChapters();
  assert.equal(chapterLi1.classList.contains('hidden'), false);
  assert.equal(chapterLi2.classList.contains('hidden'), true);

  page.chapterFilter = '';
  page.filterChapters();
  assert.equal(chapterLi2.classList.contains('hidden'), false);

  page.setViewMode('list');
  assert.equal(page.viewMode, 'list');
  assert.equal(resourceGrid.classList.contains('grid-cols-1'), true);
  assert.equal(resourceGrid.classList.contains('sm:grid-cols-2'), false);
  assert.ok(env.motionCalls.some(([fn]) => fn === 'flipLayout'));

  page.setViewMode('grid');
  assert.equal(page.viewMode, 'grid');
  assert.equal(resourceGrid.classList.contains('grid-cols-1'), false);
  assert.equal(resourceGrid.classList.contains('sm:grid-cols-2'), true);

  await page.loadRank();
  assert.equal(page.rankPodium.length, 3);
  assert.equal(page.rankRest.length, 1);
  assert.equal(page.rankRest[0].rank, 4);

  page.quickAsk = '页表置换算法';
  page.submitQuickAsk();
  assert.equal(env.ctx.location.href, '/library/chat?course_id=5&q=%E9%A1%B5%E8%A1%A8%E7%BD%AE%E6%8D%A2%E7%AE%97%E6%B3%95');
});

test('me supports single-arg fallback, profile PATCH navbar sync, content lazy-loading and hash tabs', async () => {
  const topNick = makeNode(1, {tagName: 'span'});
  const topAvatar = makeNode(1, {tagName: 'span'});
  topAvatar.replaceWith = (nextNode) => { env.replacedAvatar = nextNode; };

  const env = makePageContext('/me#notifications');
  env.ctx.location.hash = '#notifications';
  env.elements['me-page-data'] = {
    textContent: JSON.stringify({
      nickname: '初始同学',
      avatar_url: '',
      grade: '2024级',
      major_id: 3,
      major_name: '计算机科学',
    }),
  };
  env.ctx.document.querySelectorAll = (sel) => {
    if (sel === '[data-top-nickname]') return [topNick];
    if (sel === '[data-top-avatar]') return [topAvatar];
    return [];
  };
  env.ctx.ZY.api.get = async (url) => {
    env.ctx.ZY.api.calls.push(['GET', url]);
    if (url.startsWith('/api/users/me/posts')) return {items: [{id: 11, title: '我的帖子', board: 'qa', url: '/posts/11'}], total: 1};
    if (url.startsWith('/api/users/me/resources')) return {items: [{id: 22, title: '我的课件', review_status: 'approved', url: '/resources/22'}], total: 1};
    if (url.startsWith('/api/chat/history')) return {items: [{id: 33, course_id: 5, course_name: '操作系统', question: '什么是信号量'}], total: 1};
    return {items: [], total: 0};
  };
  env.ctx.ZY.api.patch = async (url, body) => {
    env.ctx.ZY.api.calls.push(['PATCH', url, body]);
    return {
      id: 1,
      nickname: body.nickname,
      avatar_url: body.avatar_url,
      grade: body.grade,
      major: {id: 3, name: '计算机科学'},
    };
  };

  runScript('me.js', env.ctx);
  // 兼容旧单参调用
  const plain = env.ctx.mePage(100);
  plain.$nextTick = (fn) => fn();
  plain.syncTabFromHash();
  assert.equal(plain.tab, 'notifications');
  assert.equal(plain.profile.nickname, '初始同学');

  // 切换到我的内容 Tab 触发三接口懒加载
  plain.setTab('content');
  await new Promise((r) => setTimeout(r, 15));
  assert.equal(plain.myPosts.length, 1);
  assert.equal(plain.myResources.length, 1);
  assert.equal(plain.myChats.length, 1);

  // 编辑资料与预设头像保存后实时更新页面与顶栏
  plain.profileForm = {
    nickname: '知屿学长',
    avatar_url: '/static/avatars/island-3.svg',
    grade: '2023级',
    major_id: '3',
  };
  plain.profileOpen = true;
  await plain.saveProfile();
  assert.equal(plain.profileOpen, false);
  assert.equal(plain.profile.nickname, '知屿学长');
  assert.equal(plain.profile.avatar_url, '/static/avatars/island-3.svg');
  assert.equal(topNick.textContent, '知屿学长');
  assert.ok(env.replacedAvatar);
  assert.equal(env.replacedAvatar.src, '/static/avatars/island-3.svg');
});

test('Phase 5 templates and scripts maintain dual-theme semantic tokens and CSP rules', () => {
  const legacyColorRe = /(?:text|bg|border|divide|ring|from|to|via|hover:bg|hover:text)-(?:slate|gray|zinc|neutral|red|emerald|amber|green|blue|indigo|sky|rose|orange|yellow|teal|cyan)-\d{2,3}/;
  const templates = [
    'majors.html', 'major_detail.html', 'course_detail.html',
    'resource_detail.html', 'document_source.html', 'library.html', 'me.html',
  ];
  for (const name of templates) {
    const html = fs.readFileSync(path.join(root, 'app/web/templates', name), 'utf8');
    assert.equal(legacyColorRe.test(html), false, name + ' contains legacy color class');
    assert.equal(html.includes('bg-white'), false, name + ' contains bg-white');
    assert.equal(html.includes('style='), false, name + ' contains style=');
  }
  const scripts = [
    'pages/majors.js', 'pages/major_detail.js', 'pages/course_detail.js',
    'pages/resource_detail.js', 'pages/document_source.js', 'pages/library.js',
    'pages/me.js', 'render.js',
  ];
  for (const file of scripts) {
    const js = fs.readFileSync(path.join(root, 'app/web/static/js', file), 'utf8');
    assert.equal(legacyColorRe.test(js), false, file + ' contains legacy color class');
    assert.equal(js.includes('bg-white'), false, file + ' contains bg-white');
    assert.equal(js.includes('{{'), false, file + ' contains Jinja brace');
  }
});

test('Phase 6 adminOverview aggregates governance KPIs and adminDashboard switches light/dark ECharts themes', async () => {
  const registeredThemes = [];
  const registeredConfigs = {};
  const initThemes = [];
  let disposed = 0;
  let lastOption = null;

  const env = makePageContext('/admin', {
    echarts: {
      registerTheme(name, cfg) {
        registeredThemes.push(name);
        registeredConfigs[name] = cfg;
      },
      graphic: {
        LinearGradient: class {
          constructor(x0, y0, x1, y1, stops) { this.stops = stops; }
        },
      },
      init(_el, theme) {
        initThemes.push(theme);
        return {
          setOption(opt) { lastOption = opt; },
          resize() {},
          dispose() { disposed += 1; },
        };
      },
    },
  });
  env.ctx.document.documentElement = {dataset: {theme: 'light'}};
  env.ctx.ZY.api.get = async (url) => {
    env.ctx.ZY.api.calls.push(['GET', url]);
    if (url === '/api/admin/review/tasks') {
      return {items: [{task_id: 1, stage: 'final'}, {task_id: 2, stage: 'final'}, {task_id: 3, stage: 'co_review'}]};
    }
    if (url.startsWith('/api/admin/courses')) return {items: [], total: 4};
    if (url.startsWith('/api/admin/reports')) return {items: [], total: 2};
    if (url === '/api/admin/dashboard') {
      return {
        users: {total: 100, new_today: 5, active_today: 42},
        content: {resources_total: 60, resources_pending: 2, posts_total: 80, comments_total: 240, reports_open: 2},
        ai: {qa_today: 18, qa_total: 320, tokens_today: 12500, avg_latency_ms_today: 1450},
        trend: {days: ['01', '02'], qa: [3, 5], posts: [2, 4], uploads: [1, 2]},
      };
    }
    return {};
  };

  runScript('admin.js', env.ctx);

  const overview = env.ctx.adminOverview();
  overview.onTab('space');
  assert.equal(overview.loaded, false);
  overview.onTab('review');
  await new Promise((r) => setTimeout(r, 15));
  assert.equal(overview.loaded, true);
  assert.equal(overview.finalPending, 2);
  assert.equal(overview.coPending, 1);
  assert.equal(overview.coursesPending, 4);
  assert.equal(overview.reportsOpen, 2);

  const dash = env.ctx.adminDashboard();
  dash.$refs = {trendChart: makeNode(1, {tagName: 'div'})};
  dash.$nextTick = (fn) => fn();
  dash.init();
  dash.onTab('dashboard');
  await new Promise((r) => setTimeout(r, 15));
  assert.deepEqual(registeredThemes.sort(), ['knowisle-dark', 'knowisle-light']);
  assert.match(registeredConfigs['knowisle-light'].tooltip.extraCssText, /backdrop-filter/);
  assert.match(registeredConfigs['knowisle-dark'].tooltip.extraCssText, /backdrop-filter/);
  assert.equal(initThemes[0], 'knowisle-light');
  assert.equal(lastOption.series.length, 3);
  assert.ok(lastOption.series[0].areaStyle);

  env.ctx.document.documentElement.dataset.theme = 'dark';
  for (const fn of env.listeners['zy:theme-change'] || []) fn();
  assert.equal(disposed, 1);
  assert.equal(initThemes[1], 'knowisle-dark');
});

test('Phase 6 templates and scripts maintain dual-theme semantic tokens and CSP rules', () => {
  const legacyColorRe = /(?:text|bg|border|divide|ring|from|to|via|hover:bg|hover:text|hover:border)-(?:slate|gray|zinc|neutral|red|emerald|amber|green|blue|indigo|sky|rose|orange|yellow|teal|cyan)-\d{2,3}/;
  const legacyBrandAccentRe = /(?:text|bg|border|ring|hover:bg|hover:text|hover:border)-(?:brand|accent)-(?:50|100|200|300|700|800|900)\b/;
  const templates = [
    'board.html', 'post_new.html', 'post_detail.html', 'search.html',
    '_precheck.html', 'review.html', 'admin_review.html', 'admin.html',
  ];
  for (const name of templates) {
    const html = fs.readFileSync(path.join(root, 'app/web/templates', name), 'utf8');
    assert.equal(legacyColorRe.test(html), false, name + ' contains legacy color class');
    assert.equal(legacyBrandAccentRe.test(html), false, name + ' contains hardcoded brand/accent shade');
    assert.equal(html.includes('bg-white'), false, name + ' contains bg-white');
    assert.equal(html.includes('ring-white'), false, name + ' contains ring-white');
    assert.equal(html.includes('style='), false, name + ' contains style=');
  }
  const adminHtml = fs.readFileSync(path.join(root, 'app/web/templates/admin.html'), 'utf8');
  assert.equal(adminHtml.includes('md:hidden'), false, 'admin.html must use unified responsive-table without md:hidden');

  const scripts = [
    'pages/board.js', 'pages/post_new.js', 'pages/post_detail.js',
    'pages/search.js', 'pages/review.js', 'pages/admin_review.js', 'pages/admin.js',
  ];
  for (const file of scripts) {
    const js = fs.readFileSync(path.join(root, 'app/web/static/js', file), 'utf8');
    assert.equal(legacyColorRe.test(js), false, file + ' contains legacy color class');
    assert.equal(legacyBrandAccentRe.test(js), false, file + ' contains hardcoded brand/accent shade');
    assert.equal(js.includes('bg-white'), false, file + ' contains bg-white');
    assert.equal(js.includes('{{'), false, file + ' contains Jinja brace');
  }
});

test('Phase 6 post_detail commentBox accept triggers celebrate cleanly', async () => {
  const env = makePageContext('/posts/7');
  env.elements['post-page-data'] = {
    textContent: JSON.stringify({post_id: 7, board: 'qa', is_author: true, user: {nickname: '同学'}}),
  };
  env.ctx.CustomEvent = class {
    constructor(type, opts) {
      this.type = type;
      this.detail = opts && opts.detail;
    }
  };
  env.ctx.ZY.api.post = async () => ({score_granted: 10});
  runScript('post_detail.js', env.ctx);

  const badge = {hidden: true};
  const rootNode = makeNode(1, {tagName: 'div'});
  rootNode.querySelector = () => badge;
  const box = env.ctx.commentBox(12, 0, 0, true, true, true);
  box.$root = rootNode;
  await box.accept();
  assert.equal(badge.hidden, false);
  assert.ok(env.motionCalls.some(([fn]) => fn === 'celebrate'));
});
