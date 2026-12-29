import { useEffect, useRef, type RefObject } from 'react';

interface UseSwipeBackOptions {
  enabled: boolean;
  onBack: () => void;
  indicatorRef?: RefObject<HTMLDivElement | null>;
}

const SLOP_PX = 12;
const HORIZONTAL_RATIO = 1.4;
const MIN_FLICK_PX = 40;
const MIN_FLICK_VELOCITY = 0.45; // px per ms

function shouldIgnoreSwipeTarget(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) return true;
  if (target.closest('input, textarea, select, [contenteditable="true"]')) {
    return true;
  }
  let el: Element | null = target;
  while (el && el !== document.body && el !== document.documentElement) {
    if (el.scrollWidth > el.clientWidth + 1) {
      const overflowX = window.getComputedStyle(el).overflowX;
      if (overflowX === 'auto' || overflowX === 'scroll') {
        return true;
      }
    }
    el = el.parentElement;
  }
  return false;
}

function getTriggerThreshold(): number {
  return Math.max(64, Math.min(96, window.innerWidth * 0.25));
}

export function useSwipeBack({ enabled, onBack, indicatorRef }: UseSwipeBackOptions): void {
  const onBackRef = useRef(onBack);

  useEffect(() => {
    onBackRef.current = onBack;
  }, [onBack]);

  useEffect(() => {
    const resetIndicator = () => {
      const el = indicatorRef?.current;
      if (!el) return;
      el.dataset.dragging = 'false';
      el.dataset.ready = 'false';
      el.style.transform = '';
      el.style.opacity = '';
    };

    if (!enabled) {
      resetIndicator();
      return;
    }

    let tracking = false;
    let locked: 'none' | 'horizontal' | 'vertical' = 'none';
    let startX = 0;
    let startY = 0;
    let startTime = 0;
    let lastDx = 0;

    const updateIndicator = (dx: number, threshold: number) => {
      const el = indicatorRef?.current;
      if (!el) return;
      const progress = Math.min(1, dx / threshold);
      const ready = dx >= threshold;
      const extra = ready ? Math.min(14, (dx - threshold) * 0.15) : 0;
      const translateX = -56 + progress * 72 + extra;
      const scale = 0.85 + progress * 0.15 + (ready ? 0.05 : 0);
      el.dataset.dragging = 'true';
      el.dataset.ready = ready ? 'true' : 'false';
      el.style.transform = `translate3d(${translateX}px, -50%, 0) scale(${scale})`;
      el.style.opacity = String(Math.min(1, progress * 1.25));
    };

    const resetGesture = () => {
      tracking = false;
      locked = 'none';
      lastDx = 0;
      resetIndicator();
    };

    const onTouchStart = (e: TouchEvent) => {
      if (e.touches.length !== 1 || shouldIgnoreSwipeTarget(e.target)) {
        resetGesture();
        return;
      }
      const touch = e.touches[0];
      tracking = true;
      locked = 'none';
      startX = touch.clientX;
      startY = touch.clientY;
      startTime = performance.now();
      lastDx = 0;
    };

    const onTouchMove = (e: TouchEvent) => {
      if (!tracking) return;
      if (e.touches.length !== 1) {
        resetGesture();
        return;
      }

      const touch = e.touches[0];
      const dx = touch.clientX - startX;
      const dy = touch.clientY - startY;

      if (locked === 'none') {
        if (Math.abs(dx) < SLOP_PX && Math.abs(dy) < SLOP_PX) return;
        if (dx > 0 && dx > Math.abs(dy) * HORIZONTAL_RATIO) {
          locked = 'horizontal';
        } else {
          locked = 'vertical';
          tracking = false;
          return;
        }
      }

      if (locked === 'horizontal') {
        if (e.cancelable) {
          e.preventDefault();
        }
        lastDx = Math.max(0, dx);
        updateIndicator(lastDx, getTriggerThreshold());
      }
    };

    const onTouchEnd = () => {
      if (!tracking) return;
      const wasHorizontal = locked === 'horizontal';
      const finalDx = lastDx;
      const elapsed = Math.max(1, performance.now() - startTime);
      resetGesture();

      if (!wasHorizontal) return;
      const threshold = getTriggerThreshold();
      const velocity = finalDx / elapsed;
      if (finalDx >= threshold || (finalDx >= MIN_FLICK_PX && velocity >= MIN_FLICK_VELOCITY)) {
        onBackRef.current();
      }
    };

    const onTouchCancel = () => {
      if (!tracking) return;
      resetGesture();
    };

    window.addEventListener('touchstart', onTouchStart, { passive: true });
    window.addEventListener('touchmove', onTouchMove, { passive: false });
    window.addEventListener('touchend', onTouchEnd, { passive: true });
    window.addEventListener('touchcancel', onTouchCancel, { passive: true });

    return () => {
      window.removeEventListener('touchstart', onTouchStart);
      window.removeEventListener('touchmove', onTouchMove);
      window.removeEventListener('touchend', onTouchEnd);
      window.removeEventListener('touchcancel', onTouchCancel);
      resetIndicator();
    };
  }, [enabled, indicatorRef]);
}
