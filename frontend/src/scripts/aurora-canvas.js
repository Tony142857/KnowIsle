/* L1 全局极光流体阻尼背景引擎：低分辨率 Canvas 2D + lerp 指针跟随 + 双主题平滑插值 */
let state = null;

function isReducedMotion() {
  return Boolean(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
}

function getTargetPalette(theme) {
  if (theme === 'dark') {
    return [
      [16, 185, 129, 0.18],
      [14, 165, 233, 0.14],
      [245, 183, 79, 0.10],
      [52, 211, 153, 0.12],
    ];
  }
  return [
    [16, 185, 129, 0.13],
    [56, 189, 248, 0.11],
    [245, 183, 79, 0.09],
    [52, 211, 153, 0.10],
  ];
}

function clonePalette(palette) {
  return palette.map((c) => c.slice());
}

export function initAurora() {
  if (isReducedMotion()) return false;
  const canvas = document.getElementById('zy-aurora-canvas');
  if (!canvas || !canvas.getContext) return false;
  const ctx = canvas.getContext('2d', { alpha: true });
  if (!ctx) return false;

  if (state && state.canvas === canvas) return true;
  destroyAurora();

  const SCALE = 0.35;
  const currentTheme = document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
  let width = 0;
  let height = 0;

  const orbs = [
    { bx: 0.18, by: 0.16, r: 0.44, speed: 0.00028, phase: 0.2, follow: 0.055 },
    { bx: 0.82, by: 0.22, r: 0.42, speed: 0.00023, phase: 1.9, follow: -0.045 },
    { bx: 0.52, by: 0.78, r: 0.46, speed: 0.00019, phase: 3.4, follow: 0.04 },
    { bx: 0.24, by: 0.72, r: 0.36, speed: 0.00025, phase: 4.8, follow: -0.035 },
  ];

  const palette = clonePalette(getTargetPalette(currentTheme));
  let targetPalette = getTargetPalette(currentTheme);

  const pointer = { tx: 0.5, ty: 0.35, x: 0.5, y: 0.35 };
  let rafId = 0;
  let paused = document.visibilityState === 'hidden';

  function resize() {
    width = Math.max(180, Math.round(window.innerWidth * SCALE));
    height = Math.max(180, Math.round(window.innerHeight * SCALE));
    canvas.width = width;
    canvas.height = height;
  }

  function onPointerMove(e) {
    if (!window.innerWidth || !window.innerHeight) return;
    pointer.tx = Math.max(0, Math.min(1, e.clientX / window.innerWidth));
    pointer.ty = Math.max(0, Math.min(1, e.clientY / window.innerHeight));
  }

  function onThemeChange(e) {
    const next = e && e.detail && e.detail.theme === 'dark' ? 'dark' : 'light';
    targetPalette = getTargetPalette(next);
  }

  function step(now) {
    if (paused || isReducedMotion()) {
      rafId = 0;
      return;
    }
    pointer.x += (pointer.tx - pointer.x) * 0.035;
    pointer.y += (pointer.ty - pointer.y) * 0.035;

    for (let i = 0; i < palette.length; i++) {
      for (let c = 0; c < 4; c++) {
        palette[i][c] += (targetPalette[i][c] - palette[i][c]) * 0.08;
      }
    }

    ctx.clearRect(0, 0, width, height);
    const minDim = Math.min(width, height);
    const dx = pointer.x - 0.5;
    const dy = pointer.y - 0.5;

    for (let i = 0; i < orbs.length; i++) {
      const orb = orbs[i];
      const t = now * orb.speed + orb.phase;
      const cx = (orb.bx + Math.sin(t) * 0.065 + dx * orb.follow) * width;
      const cy = (orb.by + Math.cos(t * 0.85) * 0.065 + dy * orb.follow) * height;
      const radius = Math.max(80, orb.r * Math.max(width, height) * 0.65 + minDim * 0.08);
      const [r, g, b, a] = palette[i];

      const grad = ctx.createRadialGradient(cx, cy, 0, cx, cy, radius);
      grad.addColorStop(0, `rgba(${Math.round(r)}, ${Math.round(g)}, ${Math.round(b)}, ${a.toFixed(3)})`);
      grad.addColorStop(0.55, `rgba(${Math.round(r)}, ${Math.round(g)}, ${Math.round(b)}, ${(a * 0.36).toFixed(3)})`);
      grad.addColorStop(1, `rgba(${Math.round(r)}, ${Math.round(g)}, ${Math.round(b)}, 0)`);

      ctx.fillStyle = grad;
      ctx.beginPath();
      ctx.arc(cx, cy, radius, 0, Math.PI * 2);
      ctx.fill();
    }

    rafId = window.requestAnimationFrame(step);
  }

  function onVisibilityChange() {
    paused = document.visibilityState === 'hidden';
    if (!paused && !rafId) {
      rafId = window.requestAnimationFrame(step);
    }
  }

  resize();
  window.addEventListener('resize', resize, { passive: true });
  window.addEventListener('pointermove', onPointerMove, { passive: true });
  window.addEventListener('zy:theme-change', onThemeChange);
  document.addEventListener('visibilitychange', onVisibilityChange);

  rafId = window.requestAnimationFrame(step);

  state = {
    canvas,
    cleanup() {
      if (rafId) window.cancelAnimationFrame(rafId);
      window.removeEventListener('resize', resize);
      window.removeEventListener('pointermove', onPointerMove);
      window.removeEventListener('zy:theme-change', onThemeChange);
      document.removeEventListener('visibilitychange', onVisibilityChange);
    },
  };
  return true;
}

export function destroyAurora() {
  if (!state) return;
  state.cleanup();
  state = null;
}
