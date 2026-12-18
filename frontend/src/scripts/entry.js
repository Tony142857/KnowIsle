import { autoUpdate, computePosition, flip, offset, shift } from '@floating-ui/dom';
import { destroyAurora, initAurora } from './aurora-canvas.js';
import { initPointerFx } from './pointer-fx.js';
import { destroySmoothScroll, getLenis, initSmoothScroll, startScroll, stopScroll } from './smooth-scroll.js';

export function positionDropdown(reference, floating, placement = 'bottom-start') {
  if (!reference || !floating || typeof reference.getBoundingClientRect !== 'function') {
    return () => {};
  }
  const update = () => {
    if (!reference.isConnected || !floating.isConnected) return;
    computePosition(reference, floating, {
      placement,
      middleware: [offset(8), flip({ padding: 12 }), shift({ padding: 12 })],
    })
      .then(({ x, y }) => {
        if (!floating.style) return;
        floating.style.left = `${Math.round(x)}px`;
        floating.style.top = `${Math.round(y)}px`;
        floating.style.right = 'auto';
      })
      .catch(() => {});
  };
  return autoUpdate(reference, floating, update);
}

window.ZY = window.ZY || {};
window.ZY.fx = {
  initAurora,
  destroyAurora,
  initPointerFx,
  initSmoothScroll,
  destroySmoothScroll,
  stopScroll,
  startScroll,
  getLenis,
  positionDropdown,
  floatingUI: {
    computePosition,
    offset,
    flip,
    shift,
    autoUpdate,
  },
};
