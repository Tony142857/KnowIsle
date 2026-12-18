const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

const root = path.resolve(__dirname, '..');

function readStatic(rel) {
  return fs.readFileSync(path.join(root, 'app/web/static', rel), 'utf8');
}

function makeFakeElement(tag = 'div', attrs = {}) {
  const listeners = {};
  const classSet = new Set();
  const el = {
    tagName: tag.toUpperCase(),
    nodeType: 1,
    isConnected: true,
    attributes: {...attrs},
    className: attrs.class || '',
    children: [],
    parentNode: null,
    parentElement: null,
    dataset: {},
    style: {
      setProperty(k, v) { this[k] = v; },
      removeProperty(k) { delete this[k]; },
    },
    classList: {
      add(...names) { names.forEach(n => classSet.add(n)); },
      remove(...names) { names.forEach(n => classSet.delete(n)); },
      contains(n) { return classSet.has(n); },
    },
    addEventListener(type, fn) { (listeners[type] ||= []).push(fn); },
    removeEventListener(type, fn) {
      listeners[type] = (listeners[type] || []).filter(item => item !== fn);
    },
    dispatchPointer(type, event) {
      (listeners[type] || []).forEach(fn => fn(event));
    },
    closest() { return null; },
    getBoundingClientRect() { return {left: 0, top: 0, width: 200, height: 100}; },
  };
  return el;
}

function setupMotion(isReduced) {
  const scripts = [];
  const registered = [];
  const flipCalls = [];
  const fxCalls = [];
  const confettiCalls = [];
  const ctx = vm.createContext({
    window: {
      matchMedia: () => ({matches: isReduced}),
      requestAnimationFrame: fn => fn(),
      ZY: {},
    },
    document: {
      head: {
        appendChild(script) {
          scripts.push(script.src);
          if (script.src.includes('gsap.min.js')) {
            ctx.window.gsap = {registerPlugin: p => registered.push(p)};
          } else if (script.src.includes('ScrollTrigger.min.js')) {
            ctx.window.ScrollTrigger = {name: 'ScrollTrigger'};
          } else if (script.src.includes('Flip.min.js')) {
            ctx.window.Flip = {
              name: 'Flip',
              getState: els => ({count: els.length}),
              from: (state, opts) => flipCalls.push({state, opts}),
            };
          } else if (script.src.includes('fx.min.js')) {
            ctx.window.ZY.fx = {
              initAurora: () => { fxCalls.push('aurora'); return true; },
              initPointerFx: () => { fxCalls.push('pointer'); return true; },
              initSmoothScroll: () => { fxCalls.push('scroll'); return {}; },
              stopScroll: () => fxCalls.push('stop'),
              startScroll: () => fxCalls.push('start'),
            };
          } else if (script.src.includes('confetti.browser.min.js')) {
            ctx.window.confetti = opts => confettiCalls.push(opts);
          }
          if (script.onload) script.onload();
        },
      },
      createElement: tag => makeFakeElement(tag),
      querySelectorAll: () => [],
    },
    Promise,
  });
  ctx.window.document = ctx.document;
  ctx.window.Promise = Promise;
  vm.runInContext(readStatic('js/motion.js'), ctx);
  return {ctx, scripts, registered, flipCalls, fxCalls, confettiCalls};
}

test('motion.js v1.6 skips heavy FX under reduced-motion while keeping flipLayout functional', async () => {
  const env = setupMotion(true);
  const m = env.ctx.window.ZY.motion;

  assert.equal(await m.loadFlip(), false);
  assert.equal(await m.loadFx(), false);
  assert.equal(await m.initFx(), false);
  assert.equal(await m.celebrate(), false);
  assert.equal(env.scripts.length, 0);

  let mutated = false;
  const flipResult = await m.flipLayout([makeFakeElement('div')], () => {
    mutated = true;
  });
  assert.equal(flipResult, false);
  assert.equal(mutated, true);
  assert.equal(env.scripts.length, 0);
});

test('motion.js v1.6 loads Flip, fx.min.js, scroll guards, and confetti cleanly', async () => {
  const env = setupMotion(false);
  const m = env.ctx.window.ZY.motion;

  assert.equal(await m.initFx(), true);
  assert.equal(env.scripts.includes('/static/vendor/gsap/gsap.min.js'), true);
  assert.equal(env.scripts.includes('/static/dist/fx.min.js'), true);
  assert.deepEqual(env.fxCalls, ['aurora', 'pointer', 'scroll']);

  m.stopScroll();
  m.startScroll();
  assert.deepEqual(env.fxCalls.slice(-2), ['stop', 'start']);

  const card = makeFakeElement('div');
  let mutated = false;
  assert.equal(await m.flipLayout([card], () => { mutated = true; }, {duration: 0.36}), true);
  assert.equal(mutated, true);
  assert.equal(env.scripts.includes('/static/vendor/gsap/Flip.min.js'), true);
  assert.equal(env.flipCalls.length, 1);
  assert.equal(env.flipCalls[0].state.count, 1);
  assert.equal(env.flipCalls[0].opts.clearProps, 'transform');

  assert.equal(await m.celebrate({particleCount: 30}), true);
  assert.equal(env.scripts.includes('/static/vendor/confetti/confetti.browser.min.js'), true);
  assert.equal(env.confettiCalls.length, 1);
  assert.equal(env.confettiCalls[0].disableForReducedMotion, true);
});

test('dist/fx.min.js respects reduced-motion and activates aurora/pointer/lenis on desktop', () => {
  function runBundle({reduced}) {
    let rafCount = 0;
    const docListeners = {};
    const winListeners = {};
    const glassCard = makeFakeElement('div');
    const magBtn = makeFakeElement('a');
    const stage = makeFakeElement('div');
    const grad = {addColorStop() {}};
    const canvasCtx = {
      clearRect() {},
      createRadialGradient: () => grad,
      beginPath() {},
      arc() {},
      fill() {},
    };
    const canvasEl = makeFakeElement('canvas');
    canvasEl.getContext = () => canvasCtx;

    class FakeWindow {}
    const fakeDocEl = Object.assign(makeFakeElement('html'), {
      dataset: {theme: 'light'},
      scrollHeight: 2000,
      scrollWidth: 1200,
      clientWidth: 1280,
      clientHeight: 800,
    });
    const fakeDoc = {
      documentElement: fakeDocEl,
      body: makeFakeElement('body'),
      visibilityState: 'visible',
      getElementById: id => (id === 'zy-aurora-canvas' ? canvasEl : null),
      querySelectorAll(sel) {
        if (sel === '[data-magnetic]') return [magBtn];
        if (sel === '.showcase-stage') return [stage];
        return [];
      },
      addEventListener(t, fn) { (docListeners[t] ||= []).push(fn); },
      removeEventListener(t, fn) {
        docListeners[t] = (docListeners[t] || []).filter(i => i !== fn);
      },
    };
    glassCard.closest = sel => (sel.includes('.glass-card') ? glassCard : null);

    const sandbox = {
      Window: FakeWindow,
      HTMLElement: FakeWindow,
      ResizeObserver: class { observe() {} disconnect() {} unobserve() {} },
      innerWidth: 1280,
      innerHeight: 800,
      devicePixelRatio: 1,
      scrollX: 0,
      scrollY: 0,
      pageXOffset: 0,
      pageYOffset: 0,
      scrollTo() {},
      document: fakeDoc,
      matchMedia(query) {
        if (query.includes('prefers-reduced-motion')) return {matches: reduced};
        if (query.includes('hover: hover')) return {matches: !reduced};
        return {matches: false};
      },
      requestAnimationFrame() {
        rafCount += 1;
        return rafCount;
      },
      cancelAnimationFrame() {},
      addEventListener(t, fn) { (winListeners[t] ||= []).push(fn); },
      removeEventListener(t, fn) {
        winListeners[t] = (winListeners[t] || []).filter(i => i !== fn);
      },
      dispatchEvent(ev) {
        (winListeners[ev.type] || []).forEach(fn => fn(ev));
      },
      getComputedStyle: () => ({overflowX: 'visible', overflowY: 'visible', display: 'block', position: 'relative'}),
      CustomEvent: class { constructor(type, opts) { this.type = type; this.detail = opts && opts.detail; } },
      Event: class { constructor(type) { this.type = type; } },
      Math,
      Number,
      String,
      Boolean,
      Array,
      Object,
      Map,
      Set,
      WeakSet,
      Promise,
      Date,
      setTimeout,
      clearTimeout,
    };
    sandbox.window = sandbox;
    sandbox.self = sandbox;
    sandbox.globalThis = sandbox;

    vm.runInNewContext(readStatic('dist/fx.min.js'), sandbox);
    return {sandbox, docListeners, glassCard, magBtn, stage, canvasEl, getRaf: () => rafCount};
  }

  const reducedEnv = runBundle({reduced: true});
  const fxR = reducedEnv.sandbox.ZY.fx;
  assert.equal(typeof fxR.initAurora, 'function');
  assert.equal(fxR.initAurora(), false);
  assert.equal(fxR.initPointerFx(), false);
  assert.equal(fxR.initSmoothScroll(), null);
  assert.equal(reducedEnv.getRaf(), 0);
  fxR.stopScroll();
  fxR.startScroll();

  const desktopEnv = runBundle({reduced: false});
  const fxD = desktopEnv.sandbox.ZY.fx;
  assert.equal(fxD.initAurora(), true);
  assert.equal(desktopEnv.canvasEl.width > 0, true);
  assert.equal(desktopEnv.getRaf() > 0, true);

  assert.equal(fxD.initPointerFx(), true);
  const target = desktopEnv.glassCard;
  (desktopEnv.docListeners.pointermove || []).forEach(fn => fn({
    clientX: 48,
    clientY: 24,
    target,
  }));

  desktopEnv.magBtn.dispatchPointer('pointermove', {clientX: 190, clientY: 95});
  assert.match(desktopEnv.magBtn.style.transform, /translate3d\(3\.60px, 3\.60px, 0\)/);
  desktopEnv.magBtn.dispatchPointer('pointermove', {clientX: 250, clientY: 150});
  assert.match(desktopEnv.magBtn.style.transform, /translate3d\(4\.00px, 4\.00px, 0\)/);
  desktopEnv.magBtn.dispatchPointer('pointerleave', {});
  assert.equal(desktopEnv.magBtn.style.transform, '');

  desktopEnv.stage.dispatchPointer('pointermove', {clientX: 200, clientY: 0});
  assert.match(desktopEnv.stage.style.transform, /rotateX\(2\.20deg\) rotateY\(2\.20deg\)/);
  desktopEnv.stage.dispatchPointer('pointerleave', {});
  assert.equal(desktopEnv.stage.style.transform, '');

  assert.notEqual(fxD.initSmoothScroll(), null);
  fxD.stopScroll();
  fxD.startScroll();
  fxD.destroySmoothScroll();
  fxD.destroyAurora();
});
