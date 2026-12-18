/* L2 玻璃高光边界折射 + L3 核心按钮微磁吸 (±4px) + L4 首页展台极轻 3D 倾角 (±2.2°) */
let globalBound = false;
const boundMagnetic = new WeakSet();
const boundTilt = new WeakSet();

function isFineDesktop() {
  if (!window.matchMedia) return false;
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return false;
  return window.matchMedia('(hover: hover) and (pointer: fine)').matches;
}

function clamp(val, min, max) {
  return Math.max(min, Math.min(max, val));
}

function bindGlobalSpotlight() {
  if (globalBound) return;
  globalBound = true;
  let pending = false;
  let lastEvent = null;

  document.addEventListener(
    'pointermove',
    (e) => {
      lastEvent = e;
      if (pending) return;
      pending = true;
      window.requestAnimationFrame(() => {
        pending = false;
        if (!lastEvent || !lastEvent.target || !lastEvent.target.closest) return;
        const card = lastEvent.target.closest('.glass-card, .bento-card, .showcase-stage, [data-spotlight]');
        if (!card || !card.getBoundingClientRect) return;
        const rect = card.getBoundingClientRect();
        card.style.setProperty('--mx', `${(lastEvent.clientX - rect.left).toFixed(1)}px`);
        card.style.setProperty('--my', `${(lastEvent.clientY - rect.top).toFixed(1)}px`);
      });
    },
    { passive: true }
  );
}

function bindMagnetic(el) {
  if (!el || boundMagnetic.has(el)) return;
  boundMagnetic.add(el);

  const hasGsap = Boolean(window.gsap && typeof window.gsap.quickTo === 'function');
  const qx = hasGsap ? window.gsap.quickTo(el, 'x', { duration: 0.28, ease: 'power3.out' }) : null;
  const qy = hasGsap ? window.gsap.quickTo(el, 'y', { duration: 0.28, ease: 'power3.out' }) : null;

  el.addEventListener('pointermove', (e) => {
    const rect = el.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const dx = clamp(((e.clientX - rect.left) / rect.width - 0.5) * 8, -4, 4);
    const dy = clamp(((e.clientY - rect.top) / rect.height - 0.5) * 8, -4, 4);
    if (qx && qy) {
      qx(dx);
      qy(dy);
    } else {
      el.style.transform = `translate3d(${dx.toFixed(2)}px, ${dy.toFixed(2)}px, 0)`;
    }
  });

  el.addEventListener('pointerleave', () => {
    if (window.gsap && typeof window.gsap.to === 'function') {
      window.gsap.to(el, {
        x: 0,
        y: 0,
        duration: 0.42,
        ease: 'elastic.out(1, 0.55)',
        clearProps: 'transform',
      });
    } else {
      el.style.transform = '';
    }
  });
}

function bindShowcaseTilt(el) {
  if (!el || boundTilt.has(el)) return;
  boundTilt.add(el);

  const hasGsap = Boolean(window.gsap && typeof window.gsap.quickTo === 'function');
  if (hasGsap) {
    window.gsap.set(el, { transformPerspective: 1200, transformStyle: 'preserve-3d' });
  }
  const qRx = hasGsap ? window.gsap.quickTo(el, 'rotationX', { duration: 0.35, ease: 'power2.out' }) : null;
  const qRy = hasGsap ? window.gsap.quickTo(el, 'rotationY', { duration: 0.35, ease: 'power2.out' }) : null;

  el.addEventListener('pointermove', (e) => {
    const rect = el.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const nx = (e.clientX - rect.left) / rect.width - 0.5;
    const ny = (e.clientY - rect.top) / rect.height - 0.5;
    const rx = clamp(-ny * 4.4, -2.2, 2.2);
    const ry = clamp(nx * 4.4, -2.2, 2.2);
    if (qRx && qRy) {
      qRx(rx);
      qRy(ry);
    } else {
      el.style.transform = `perspective(1200px) rotateX(${rx.toFixed(2)}deg) rotateY(${ry.toFixed(2)}deg)`;
    }
  });

  el.addEventListener('pointerleave', () => {
    if (window.gsap && typeof window.gsap.to === 'function') {
      window.gsap.to(el, {
        rotationX: 0,
        rotationY: 0,
        duration: 0.5,
        ease: 'power3.out',
        clearProps: 'transform',
      });
    } else {
      el.style.transform = '';
    }
  });
}

export function initPointerFx(root) {
  if (!isFineDesktop()) return false;
  const scope = root || document;
  bindGlobalSpotlight();
  scope.querySelectorAll('[data-magnetic]').forEach(bindMagnetic);
  scope.querySelectorAll('.showcase-stage').forEach(bindShowcaseTilt);
  return true;
}
