const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

const root = path.resolve(__dirname, '..');

function readJs(rel) {
  return fs.readFileSync(path.join(root, 'app/web/static/js', rel), 'utf8');
}

function makeFakeElement(tag = 'div', attrs = {}) {
  const listeners = {};
  const classSet = new Set();
  const el = {
    tagName: tag.toUpperCase(),
    attributes: {...attrs},
    children: [],
    parentNode: null,
    parentElement: null,
    dataset: {},
    style: {setProperty(k, v) { this[k] = v; }},
    textContent: '',
    innerHTML: '',
    value: '',
    classList: {
      add(...names) { names.forEach(n => classSet.add(n)); },
      remove(...names) { names.forEach(n => classSet.delete(n)); },
      contains(n) { return classSet.has(n); },
    },
    get className() {
      return el.attributes.class || Array.from(classSet).join(' ');
    },
    set className(val) {
      el.attributes.class = val;
      classSet.clear();
      String(val || '').split(/\s+/).filter(Boolean).forEach(n => classSet.add(n));
    },
    setAttribute(k, v) {
      el.attributes[k] = String(v);
      if (k === 'class') el.className = v;
    },
    getAttribute(k) { return el.attributes[k] ?? null; },
    hasAttribute(k) { return k in el.attributes; },
    removeAttribute(k) { delete el.attributes[k]; },
    addEventListener(type, fn) { (listeners[type] ||= []).push(fn); },
    click() { (listeners.click || []).forEach(fn => fn()); },
    appendChild(child) {
      child.parentNode = el;
      child.parentElement = el;
      el.children.push(child);
      return child;
    },
    insertBefore(newNode, refNode) {
      newNode.parentNode = el;
      newNode.parentElement = el;
      const idx = el.children.indexOf(refNode);
      if (idx === -1) el.children.push(newNode);
      else el.children.splice(idx, 0, newNode);
      return newNode;
    },
    querySelector(sel) {
      if (sel === 'code') return el.children.find(c => c.tagName === 'CODE') || null;
      return null;
    },
    remove() {},
    select() {},
  };
  if (attrs.class) el.className = attrs.class;
  return el;
}

test('theme-init sets light by default, restores dark, and ignores invalid values', () => {
  function runWith(stored) {
    const htmlEl = {dataset: {}};
    const ctx = vm.createContext({
      document: {documentElement: htmlEl},
      localStorage: {getItem: () => stored},
    });
    vm.runInContext(readJs('theme-init.js'), ctx);
    return htmlEl.dataset.theme;
  }
  assert.equal(runWith(null), 'light');
  assert.equal(runWith('dark'), 'dark');
  assert.equal(runWith('sepia'), 'light');
});

test('components registers theme control, themeSwitcher, and navDropdown cleanly', async () => {
  const components = {};
  const dispatched = [];
  const docEl = {
    dataset: {theme: 'light'},
    classList: {classes: new Set(), add(c) { this.classes.add(c); }, remove(c) { this.classes.delete(c); }},
  };
  const window = {
    document: {
      documentElement: docEl,
      addEventListener(evt, fn) { if (evt === 'alpine:init') fn(); },
      getElementById() { return null; },
    },
    addEventListener() {},
    dispatchEvent(ev) { dispatched.push(ev); },
    location: {href: ''},
    ZY: {},
    localStorage: {data: {}, getItem(k) { return this.data[k] || null; }, setItem(k, v) { this.data[k] = v; }},
    Alpine: {data(name, fn) { components[name] = fn; }},
    CustomEvent: class { constructor(type, opts) { this.type = type; this.detail = opts && opts.detail; } },
    setTimeout, clearTimeout, Date,
  };
  window.window = window;
  window.globalThis = window;
  const ctx = vm.createContext(window);
  vm.runInContext(readJs('components.js'), ctx);

  assert.equal(ctx.ZY.theme.get(), 'light');
  assert.equal(ctx.ZY.theme.toggle(), 'dark');
  assert.equal(docEl.dataset.theme, 'dark');
  assert.equal(ctx.localStorage.data['zhiyu:theme'], 'dark');
  assert.equal(dispatched.at(-1).type, 'zy:theme-change');
  assert.equal(dispatched.at(-1).detail.theme, 'dark');

  const switcher = components.themeSwitcher();
  assert.equal(switcher.theme, 'dark');
  switcher.toggle();
  assert.equal(switcher.theme, 'light');

  const dropdown = components.navDropdown();
  let focused = false;
  dropdown.$refs = {panel: {querySelector: () => ({focus() { focused = true; }})}};
  dropdown.$nextTick = fn => fn();
  dropdown.openFocusFirst();
  assert.equal(dropdown.open, true);
  assert.equal(focused, true);
  dropdown.close();
  assert.equal(dropdown.open, false);

  // 鼠标移出后不立即关闭：延迟期间仍可移入菜单；返回触发器则取消关闭。
  dropdown.closeDelay = 25;
  dropdown.hoverOpen();
  assert.equal(dropdown.open, true);
  dropdown.scheduleClose();
  assert.equal(dropdown.open, true);
  dropdown.hoverOpen();
  await new Promise(resolve => setTimeout(resolve, 45));
  assert.equal(dropdown.open, true);
  dropdown.scheduleClose();
  await new Promise(resolve => setTimeout(resolve, 55));
  assert.equal(dropdown.open, false);

  // 悬停展开后点击触发器保持展开；移出整个菜单区域后仍会自动收回（不永久固定）。
  dropdown.hoverOpen();
  dropdown.toggle();
  assert.equal(dropdown.open, true);
  dropdown.scheduleClose();
  await new Promise(resolve => setTimeout(resolve, 45));
  assert.equal(dropdown.open, false);

  // 非悬停状态（键盘/点击）下触发器仍可正常开关。
  dropdown.toggle();
  assert.equal(dropdown.open, true);
  dropdown.toggle();
  assert.equal(dropdown.open, false);
  dropdown.close();
  assert.equal(dropdown.open, false);
});

test('commandPalette handles Ctrl+K, guards anonymous /api/search, and fetches when logged in', async () => {
  function setupPalette(userId) {
    const components = {};
    const docListeners = {};
    const apiCalls = [];
    const window = {
      document: {
        addEventListener(name, fn) {
          if (name === 'alpine:init') fn();
          else (docListeners[name] ||= []).push(fn);
        },
        querySelector(sel) {
          if (sel === 'meta[name="zy-user-id"]') return {content: userId};
          return null;
        },
      },
      location: {href: ''},
      ZY: {
        theme: {get: () => 'light', toggle: () => 'dark'},
        bindModalA11y: () => ({sync() {}}),
        api: {
          async get(url) {
            apiCalls.push(url);
            return {
              posts: {items: [{id: 11, title: '二叉树遍历', board_name: '知屿问答'}]},
              resources: {items: [{id: 22, title: 'TCP 课件', course_name: '计算机网络'}]},
            };
          },
        },
      },
      Alpine: {data(name, fn) { components[name] = fn; }},
      setTimeout, clearTimeout, encodeURIComponent,
    };
    window.window = window;
    window.globalThis = window;
    const ctx = vm.createContext(window);
    vm.runInContext(readJs('command-palette.js'), ctx);
    const palette = components.commandPalette();
    palette.$refs = {dialog: {}, input: {focus() {}}};
    palette.$root = {};
    palette.$watch = () => {};
    palette.$nextTick = fn => fn();
    palette.init();
    return {palette, docListeners, apiCalls, ctx};
  }

  const anon = setupPalette('anonymous');
  anon.docListeners.keydown[0]({ctrlKey: true, key: 'k', preventDefault() {}});
  assert.equal(anon.palette.open, true);
  anon.palette.query = '二叉树';
  anon.palette.onInput();
  assert.equal(anon.apiCalls.length, 0);
  const anonItems = anon.palette.flatItems();
  assert.match(anonItems.at(-1).href, /^\/search\?q=/);

  const logged = setupPalette('7');
  logged.palette.query = '二叉树';
  await logged.palette.fetchResults('二叉树', 0);
  assert.deepEqual(logged.apiCalls, ['/api/search?q=%E4%BA%8C%E5%8F%89%E6%A0%91&size=5']);
  const items = logged.palette.flatItems();
  assert.equal(items.some(i => i.href === '/posts/11'), true);
  assert.equal(items.some(i => i.href === '/resources/22'), true);
  logged.palette.move(1);
  assert.equal(logged.palette.activeIndex, 1);
  logged.palette.activate({href: '/posts/11'});
  assert.equal(logged.ctx.window.location.href, '/posts/11');
});

test('markdown.js isolates code from math, renders KaTeX safely, and adds copy button', () => {
  const katexCalls = [];
  const copied = [];
  const hlCalls = [];
  let sanitizeHook = null;

  const pre = makeFakeElement('pre');
  const code = makeFakeElement('code', {class: 'language-python'});
  code.textContent = 'print("$not_math")';
  pre.appendChild(code);
  const rootEl = makeFakeElement('div');
  rootEl.appendChild(pre);
  rootEl.querySelectorAll = sel => {
    if (sel === 'pre code') return [code];
    if (sel === 'pre') return [pre];
    return [];
  };

  const ctx = vm.createContext({
    window: {},
    document: {createElement: tag => makeFakeElement(tag), body: {appendChild() {}}},
    navigator: {clipboard: {writeText: async text => { copied.push(text); }}},
    marked: {
      parse(text) {
        return '<p><a href="https://example.com" class="bad-cls">link</a> ' + text + '</p>';
      },
    },
    DOMPurify: {
      addHook(name, fn) { if (name === 'afterSanitizeAttributes') sanitizeHook = fn; },
      sanitize(html) {
        const fakeA = makeFakeElement('a', {href: 'https://example.com', class: 'evil'});
        const fakeCode = makeFakeElement('code', {class: 'language-python inject-evil'});
        if (sanitizeHook) {
          sanitizeHook(fakeA);
          sanitizeHook(fakeCode);
        }
        assert.equal(fakeA.getAttribute('target'), '_blank');
        assert.equal(fakeA.getAttribute('rel'), 'noopener');
        assert.equal(fakeA.hasAttribute('class'), false);
        assert.equal(fakeCode.getAttribute('class'), 'language-python');
        return html;
      },
    },
    katex: {
      renderToString(tex, opts) {
        katexCalls.push({tex, opts});
        return '<span class="katex">' + tex + '</span>';
      },
    },
    hljs: {highlightElement(block) { hlCalls.push(block); }},
    setTimeout,
  });
  ctx.window = ctx;
  vm.runInContext(readJs('markdown.js'), ctx);

  const md = [
    '行内公式 $O(n)$ 与价格 $100 和 $200，以及代码 `$x$`。',
    '',
    '$$E = mc^2$$',
    '',
    '```python',
    'cost = "$100 + $200"',
    '```',
  ].join('\n');
  const out = ctx.ZY.md.render(md);
  assert.equal(katexCalls.length, 2);
  assert.equal(katexCalls[0].tex, 'O(n)');
  assert.equal(katexCalls[0].opts.displayMode, false);
  assert.equal(katexCalls[0].opts.trust, false);
  assert.equal(katexCalls[1].tex, 'E = mc^2');
  assert.equal(katexCalls[1].opts.displayMode, true);
  assert.match(out, /cost = "\$100 \+ \$200"/);

  ctx.ZY.md.highlight(rootEl);
  ctx.ZY.md.highlight(rootEl); // 幂等不重复包裹
  assert.equal(hlCalls.length, 1);
  assert.equal(rootEl.children[0].className, 'code-block-wrap');
  const header = rootEl.children[0].children[0];
  assert.equal(header.children[0].textContent, 'PYTHON');
  header.children[1].click();
  assert.deepEqual(copied, ['print("$not_math")']);
});

test('motion.js skips GSAP under reduced-motion and loads local GSAP otherwise', async () => {
  function setupMotion(isReduced) {
    const scripts = [];
    const registered = [];
    const countNode = {dataset: {countUp: '42'}, textContent: '0'};
    const ctx = vm.createContext({
      window: {
        matchMedia: () => ({matches: isReduced}),
        requestAnimationFrame: fn => fn(),
      },
      document: {
        head: {
          appendChild(script) {
            scripts.push(script.src);
            if (script.src.includes('gsap.min.js')) {
              ctx.window.gsap = {registerPlugin: p => registered.push(p)};
            }
            if (script.src.includes('ScrollTrigger.min.js')) {
              ctx.window.ScrollTrigger = {name: 'ScrollTrigger'};
            }
            if (script.onload) script.onload();
          },
        },
        createElement: tag => makeFakeElement(tag),
        querySelectorAll: sel => (sel === '[data-count-up]' ? [countNode] : []),
        addEventListener() {},
      },
      Promise,
    });
    ctx.window.document = ctx.document;
    vm.runInContext(readJs('motion.js'), ctx);
    return {ctx, scripts, registered, countNode};
  }

  const reducedEnv = setupMotion(true);
  assert.equal(reducedEnv.ctx.window.ZY.motion.reduced(), true);
  assert.equal(await reducedEnv.ctx.window.ZY.motion.load(), false);
  assert.equal(reducedEnv.scripts.length, 0);
  await reducedEnv.ctx.window.ZY.motion.countUp(reducedEnv.ctx.document);
  assert.equal(reducedEnv.countNode.textContent, '42');

  const normalEnv = setupMotion(false);
  assert.equal(await normalEnv.ctx.window.ZY.motion.load(), true);
  assert.deepEqual(normalEnv.scripts, [
    '/static/vendor/gsap/gsap.min.js',
    '/static/vendor/gsap/ScrollTrigger.min.js',
  ]);
  assert.equal(normalEnv.registered.length, 1);
});
