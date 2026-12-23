import { DOCUMENT } from '@angular/common';
import { DestroyRef, inject } from '@angular/core';

import { Resource } from './resource';

export interface FreshnessOptions {
  /** How often while the page is visible; null for only on coming back. */
  everyMs?: number | null;

  /**
   * How long the tab has to be away before coming back refreshes it. The Library uses 60 s and no
   * interval, so that tiles don't move while the owner looks.
   */
  awayMs?: number;
}

const EVERY_MS = 30_000;

/**
 * Keeps a page's data fresh (D0, "Freshness"): it loads again when the tab comes back and every
 * 30 s while visible, never while hidden. Call in an injection context.
 */
export function keepFresh(
  resource: Pick<Resource<unknown>, 'busy' | 'reload'>,
  { everyMs = EVERY_MS, awayMs = 0 }: FreshnessOptions = {},
): void {
  const document = inject(DOCUMENT);
  let timer: ReturnType<typeof setInterval> | undefined;
  let hiddenSince: number | null = null;

  const refresh = () => {
    // Loading again would drop a slow request that is still under way.
    if (!resource.busy()) {
      resource.reload();
    }
  };

  const startTimer = () => {
    if (everyMs !== null && document.visibilityState !== 'hidden') {
      timer = setInterval(refresh, everyMs);
    }
  };

  const onVisibility = () => {
    clearInterval(timer);

    if (document.visibilityState === 'hidden') {
      hiddenSince = Date.now();
      return;
    }

    if (hiddenSince !== null && Date.now() - hiddenSince >= awayMs) {
      refresh();
    }

    hiddenSince = null;
    startTimer();
  };

  document.addEventListener('visibilitychange', onVisibility);
  startTimer();

  inject(DestroyRef).onDestroy(() => {
    clearInterval(timer);
    document.removeEventListener('visibilitychange', onVisibility);
  });
}
