import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { FreshnessOptions, keepFresh } from './freshness';

function setup(options?: FreshnessOptions) {
  const reload = vi.fn();
  const busy = signal(false);

  TestBed.runInInjectionContext(() => keepFresh({ reload, busy }, options));

  const show = (state: 'visible' | 'hidden') => {
    vi.spyOn(document, 'visibilityState', 'get').mockReturnValue(state);
    document.dispatchEvent(new Event('visibilitychange'));
  };

  return { reload, busy, show };
}

describe('keepFresh', () => {
  beforeEach(() => vi.useFakeTimers());

  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it('loads every 30 s while visible, never while hidden, and on coming back', () => {
    const { reload, show } = setup();

    vi.advanceTimersByTime(30_000);
    expect(reload).toHaveBeenCalledTimes(1);

    show('hidden');
    vi.advanceTimersByTime(120_000);
    expect(reload).toHaveBeenCalledTimes(1);

    show('visible');
    expect(reload).toHaveBeenCalledTimes(2);
  });

  it('can wait for a longer absence and skip the interval', () => {
    const { reload, show } = setup({ everyMs: null, awayMs: 60_000 });

    show('hidden');
    vi.advanceTimersByTime(59_000);
    show('visible');
    vi.advanceTimersByTime(90_000);
    expect(reload).not.toHaveBeenCalled();

    show('hidden');
    vi.advanceTimersByTime(61_000);
    show('visible');
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it('leaves a request that is under way alone', () => {
    const { reload, busy } = setup();

    busy.set(true);
    vi.advanceTimersByTime(30_000);

    expect(reload).not.toHaveBeenCalled();
  });
});
