import type { Page } from '@playwright/test';

export async function holdAnimationFrames(page: Page, hash: string) {
  const releaseEvent = 'cloudforge-test-release-frames';
  await page.evaluate(({ hash, releaseEvent }) => {
    const request = window.requestAnimationFrame;
    const cancel = window.cancelAnimationFrame;
    const pending = new Map<number, FrameRequestCallback>();
    let nextId = 0;
    window.requestAnimationFrame = (callback) => {
      if (location.hash !== hash) return request.call(window, callback);
      const id = --nextId;
      pending.set(id, callback);
      return id;
    };
    window.cancelAnimationFrame = (id) => {
      if (id < 0) pending.delete(id);
      else cancel.call(window, id);
    };
    window.addEventListener(releaseEvent, () => {
      window.requestAnimationFrame = request;
      window.cancelAnimationFrame = cancel;
      for (const callback of pending.values()) request.call(window, callback);
    }, { once: true });
  }, { hash, releaseEvent });

  return () => page.evaluate(event => new Promise<void>(resolve => {
    window.dispatchEvent(new Event(event));
    window.requestAnimationFrame(() => resolve());
  }), releaseEvent);
}
