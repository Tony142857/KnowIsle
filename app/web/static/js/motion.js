/* GSAP 3 + ScrollTrigger + Flip + fx.min.js + Confetti 按需动效编排与无障碍降级；业务代码统一走 ZY.motion。 */
window.ZY = window.ZY || {};
(function () {
  'use strict';
  var loading = null;
  var flipLoading = null;
  var fxLoading = null;
  var confettiLoading = null;
  var spotlightBound = false;

  function reduced() {
    return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  }

  function injectScript(src) {
    return new Promise(function (resolve, reject) {
      var script = document.createElement('script');
      script.src = src;
      script.async = true;
      script.onload = function () { resolve(true); };
      script.onerror = function () { reject(new Error('脚本加载失败：' + src)); };
      document.head.appendChild(script);
    });
  }

  function load() {
    if (reduced()) return Promise.resolve(false);
    if (window.gsap && window.ScrollTrigger) return Promise.resolve(true);
    if (!loading) {
      loading = injectScript('/static/vendor/gsap/gsap.min.js')
        .then(function () {
          if (!window.gsap) return false;
          if (window.ScrollTrigger) {
            window.gsap.registerPlugin(window.ScrollTrigger);
            return true;
          }
          return injectScript('/static/vendor/gsap/ScrollTrigger.min.js')
            .then(function () {
              if (window.ScrollTrigger) window.gsap.registerPlugin(window.ScrollTrigger);
              return true;
            })
            .catch(function () { return true; });
        })
        .catch(function () {
          loading = null;
          return false;
        });
    }
    return loading;
  }

  function loadFlip() {
    if (reduced()) return Promise.resolve(false);
    if (window.gsap && window.Flip) return Promise.resolve(true);
    if (!flipLoading) {
      flipLoading = load()
        .then(function (ready) {
          if (!ready || !window.gsap) return false;
          if (window.Flip) {
            window.gsap.registerPlugin(window.Flip);
            return true;
          }
          return injectScript('/static/vendor/gsap/Flip.min.js')
            .then(function () {
              if (window.Flip && window.gsap) {
                window.gsap.registerPlugin(window.Flip);
                return true;
              }
              return false;
            })
            .catch(function () {
              flipLoading = null;
              return false;
            });
        })
        .catch(function () {
          flipLoading = null;
          return false;
        });
    }
    return flipLoading;
  }

  function loadFx() {
    if (reduced()) return Promise.resolve(false);
    if (window.ZY && window.ZY.fx) return Promise.resolve(true);
    if (!fxLoading) {
      fxLoading = injectScript('/static/dist/fx.min.js')
        .then(function () {
          return !!(window.ZY && window.ZY.fx);
        })
        .catch(function () {
          fxLoading = null;
          return false;
        });
    }
    return fxLoading;
  }

  function initFx(root) {
    if (reduced()) return Promise.resolve(false);
    return Promise.all([load(), loadFx()]).then(function (res) {
      var fxReady = res[1];
      if (!fxReady || !window.ZY || !window.ZY.fx) return false;
      try {
        if (window.ZY.fx.initAurora) window.ZY.fx.initAurora();
        if (window.ZY.fx.initPointerFx) window.ZY.fx.initPointerFx(root || document);
        if (window.ZY.fx.initSmoothScroll) window.ZY.fx.initSmoothScroll();
      } catch (e) { /* 非关键氛围动效异常时静默降级 */ }
      return true;
    });
  }

  function stopScroll() {
    if (window.ZY && window.ZY.fx && window.ZY.fx.stopScroll) {
      window.ZY.fx.stopScroll();
    }
  }

  function startScroll() {
    if (window.ZY && window.ZY.fx && window.ZY.fx.startScroll) {
      window.ZY.fx.startScroll();
    }
  }

  function toList(root, selector) {
    var scope = root || document;
    if (!scope || !scope.querySelectorAll) return [];
    return Array.prototype.slice.call(scope.querySelectorAll(selector));
  }

  function resolveElements(targets) {
    if (!targets) return [];
    if (typeof targets === 'string') return toList(document, targets);
    if (targets.nodeType === 1) return [targets];
    if (typeof targets.length === 'number') {
      return Array.prototype.slice.call(targets).filter(function (el) {
        return el && el.nodeType === 1;
      });
    }
    return [];
  }

  function flipLayout(targets, mutateFn, opts) {
    if (reduced()) {
      if (typeof mutateFn === 'function') mutateFn();
      return Promise.resolve(false);
    }
    return loadFlip().then(function (ready) {
      var elements = resolveElements(targets);
      if (!ready || !window.Flip || !elements.length) {
        if (typeof mutateFn === 'function') mutateFn();
        return false;
      }
      var state = window.Flip.getState(elements);
      if (typeof mutateFn === 'function') mutateFn();
      var options = opts || {};
      window.Flip.from(state, {
        duration: options.duration || 0.36,
        ease: options.ease || 'power3.out',
        absolute: Boolean(options.absolute),
        stagger: options.stagger === undefined ? 0.02 : options.stagger,
        nested: true,
        clearProps: 'transform',
      });
      return true;
    });
  }

  function celebrate(opts) {
    if (reduced()) return Promise.resolve(false);
    var fire = function () {
      if (typeof window.confetti !== 'function') return false;
      var options = opts || {};
      window.confetti({
        particleCount: options.particleCount || 42,
        spread: options.spread || 56,
        origin: options.origin || {y: 0.68},
        colors: options.colors || ['#10b981', '#34d399', '#f5b74f'],
        disableForReducedMotion: true,
      });
      return true;
    };
    if (typeof window.confetti === 'function') {
      return Promise.resolve(fire());
    }
    if (!confettiLoading) {
      confettiLoading = injectScript('/static/vendor/confetti/confetti.browser.min.js')
        .then(function () { return fire(); })
        .catch(function () {
          confettiLoading = null;
          return false;
        });
    }
    return confettiLoading;
  }

  function hero(root) {
    var items = toList(root, '[data-hero-stagger]');
    var arcs = toList(root, '[data-hero-arc]');
    var pulses = toList(root, '[data-hero-pulse]');
    if (!items.length && !arcs.length && !pulses.length) return Promise.resolve(false);
    if (reduced()) return Promise.resolve(false);
    return load().then(function (ready) {
      if (!ready || !window.gsap) return false;
      var tl = window.gsap.timeline({defaults: {ease: 'power3.out'}});
      if (items.length) {
        tl.from(items, {
          y: 16,
          opacity: 0,
          duration: 0.58,
          stagger: 0.06,
          clearProps: 'transform,opacity',
        });
      }
      if (arcs.length) {
        arcs.forEach(function (arc) {
          try {
            var len = arc.getTotalLength ? arc.getTotalLength() : 220;
            window.gsap.set(arc, {strokeDasharray: len, strokeDashoffset: len});
          } catch (e) { /* 非 SVGPathElement 时跳过 */ }
        });
        tl.to(arcs, {
          strokeDashoffset: 0,
          duration: 0.9,
          stagger: 0.14,
          ease: 'power2.inOut',
          clearProps: 'strokeDasharray,strokeDashoffset',
        }, items.length ? '-=0.35' : 0);
      }
      if (pulses.length) {
        window.gsap.to(pulses, {
          scale: 1.12,
          opacity: 0.85,
          duration: 1.8,
          repeat: -1,
          yoyo: true,
          stagger: 0.28,
          ease: 'sine.inOut',
          transformOrigin: 'center center',
        });
      }
      return true;
    });
  }

  function reveal(root) {
    var targets = toList(root, '[data-reveal]').filter(function (el) {
      return !el.dataset.zyRevealed;
    });
    if (!targets.length) return Promise.resolve(false);
    targets.forEach(function (el) { el.dataset.zyRevealed = '1'; });
    if (reduced()) return Promise.resolve(false);
    return load().then(function (ready) {
      if (!ready || !window.gsap) return false;
      if (window.ScrollTrigger) {
        window.ScrollTrigger.batch(targets, {
          start: 'top 90%',
          once: true,
          onEnter: function (batch) {
            window.gsap.from(batch, {
              y: 18,
              opacity: 0,
              duration: 0.52,
              stagger: 0.07,
              ease: 'power3.out',
              clearProps: 'transform,opacity',
            });
          },
        });
      } else {
        window.gsap.from(targets, {
          y: 18,
          opacity: 0,
          duration: 0.52,
          stagger: 0.07,
          ease: 'power3.out',
          clearProps: 'transform,opacity',
        });
      }
      return true;
    });
  }

  function enter(el) {
    if (!el || reduced()) return Promise.resolve(false);
    return load().then(function (ready) {
      if (!ready || !el.isConnected || !window.gsap) return false;
      var isModal = el.classList && (
        el.classList.contains('modal-panel') || el.classList.contains('cmd-palette')
      );
      if (isModal) {
        window.gsap.fromTo(
          el,
          {opacity: 0, y: 8, scale: 0.96},
          {opacity: 1, y: 0, scale: 1, duration: 0.22, ease: 'back.out(1.4)', clearProps: 'transform,opacity'}
        );
      } else {
        window.gsap.fromTo(
          el,
          {opacity: 0, y: 8},
          {opacity: 1, y: 0, duration: 0.24, ease: 'power2.out', clearProps: 'transform,opacity'}
        );
      }
      return true;
    });
  }

  function tabs(el) {
    if (!el || reduced()) return Promise.resolve(false);
    return load().then(function (ready) {
      if (!ready || !el.isConnected || !window.gsap) return false;
      window.gsap.fromTo(
        el,
        {opacity: 0.65, y: 4},
        {opacity: 1, y: 0, duration: 0.18, ease: 'power2.out', clearProps: 'transform,opacity'}
      );
      return true;
    });
  }

  function update(el) {
    if (!el || reduced()) return Promise.resolve(false);
    return load().then(function (ready) {
      if (!ready || !el.isConnected || !window.gsap) return false;
      window.gsap.fromTo(
        el,
        {opacity: 0.55},
        {opacity: 1, duration: 0.2, ease: 'power2.out', clearProps: 'opacity'}
      );
      return true;
    });
  }

  function highlight(el) {
    if (!el || reduced()) return Promise.resolve(false);
    return load().then(function (ready) {
      if (!ready || !el.isConnected || !window.gsap) return false;
      window.gsap.fromTo(
        el,
        {boxShadow: '0 0 0 0 rgba(245, 183, 79, 0)'},
        {
          boxShadow: '0 0 0 4px rgba(245, 183, 79, 0.34)',
          duration: 0.24,
          yoyo: true,
          repeat: 1,
          ease: 'power2.out',
          clearProps: 'boxShadow',
        }
      );
      return true;
    });
  }

  function countUp(root) {
    var nodes = toList(root, '[data-count-up]').filter(function (el) {
      return !el.dataset.zyCounted;
    });
    if (!nodes.length) return Promise.resolve(false);
    nodes.forEach(function (el) { el.dataset.zyCounted = '1'; });
    if (reduced()) {
      nodes.forEach(function (el) {
        var target = Number(el.dataset.countUp);
        if (!isNaN(target)) el.textContent = String(Math.round(target));
      });
      return Promise.resolve(false);
    }
    return load().then(function (ready) {
      if (!ready || !window.gsap) return false;
      nodes.forEach(function (el) {
        var target = Number(el.dataset.countUp);
        if (isNaN(target) || target <= 0) return;
        var state = {val: 0};
        window.gsap.to(state, {
          val: target,
          duration: 0.8,
          ease: 'power2.out',
          onUpdate: function () { el.textContent = String(Math.round(state.val)); },
          onComplete: function () { el.textContent = String(Math.round(target)); },
        });
      });
      return true;
    });
  }

  function bindSpotlight() {
    if (spotlightBound || reduced()) return;
    if (!window.matchMedia || !window.matchMedia('(hover: hover)').matches) return;
    spotlightBound = true;
    var rafPending = false;
    var lastEvent = null;
    document.addEventListener('pointermove', function (e) {
      lastEvent = e;
      if (rafPending) return;
      rafPending = true;
      window.requestAnimationFrame(function () {
        rafPending = false;
        if (!lastEvent || !lastEvent.target || !lastEvent.target.closest) return;
        var card = lastEvent.target.closest('.glass-card, .bento-card, .showcase-stage, [data-spotlight]');
        if (!card || !card.getBoundingClientRect) return;
        var rect = card.getBoundingClientRect();
        card.style.setProperty('--mx', (lastEvent.clientX - rect.left) + 'px');
        card.style.setProperty('--my', (lastEvent.clientY - rect.top) + 'px');
      });
    }, {passive: true});
  }

  window.ZY.motion = {
    load: load,
    loadFlip: loadFlip,
    loadFx: loadFx,
    initFx: initFx,
    stopScroll: stopScroll,
    startScroll: startScroll,
    reduced: reduced,
    hero: hero,
    reveal: reveal,
    enter: enter,
    tabs: tabs,
    update: update,
    highlight: highlight,
    countUp: countUp,
    bindSpotlight: bindSpotlight,
    flipLayout: flipLayout,
    celebrate: celebrate,
  };
})();
