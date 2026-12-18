import Lenis from 'lenis';

let instance = null;
let tickerCallback = null;
let rafId = 0;

function isReducedMotion() {
  return Boolean(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
}

export function initSmoothScroll() {
  if (isReducedMotion()) return null;
  if (instance) return instance;

  instance = new Lenis({
    duration: 1.05,
    easing: (t) => Math.min(1, 1.001 - Math.pow(2, -10 * t)),
    smoothWheel: true,
    wheelMultiplier: 0.95,
    prevent: (node) => Boolean(node && node.closest && node.closest('[data-lenis-prevent]')),
  });

  instance.on('scroll', () => {
    if (window.ScrollTrigger && typeof window.ScrollTrigger.update === 'function') {
      window.ScrollTrigger.update();
    }
  });

  if (window.gsap && window.gsap.ticker) {
    tickerCallback = (time) => {
      if (instance) instance.raf(time * 1000);
    };
    window.gsap.ticker.add(tickerCallback);
    window.gsap.ticker.lagSmoothing(0);
  } else {
    const raf = (time) => {
      if (!instance) return;
      instance.raf(time);
      rafId = window.requestAnimationFrame(raf);
    };
    rafId = window.requestAnimationFrame(raf);
  }

  return instance;
}

export function stopScroll() {
  if (instance && typeof instance.stop === 'function') instance.stop();
}

export function startScroll() {
  if (instance && typeof instance.start === 'function') instance.start();
}

export function getLenis() {
  return instance;
}

export function destroySmoothScroll() {
  if (tickerCallback && window.gsap && window.gsap.ticker) {
    window.gsap.ticker.remove(tickerCallback);
    tickerCallback = null;
  }
  if (rafId) {
    window.cancelAnimationFrame(rafId);
    rafId = 0;
  }
  if (instance && typeof instance.destroy === 'function') {
    instance.destroy();
  }
  instance = null;
}
