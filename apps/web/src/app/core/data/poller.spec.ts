import { Component, inject } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Observable, Subject } from 'rxjs';

import { Poller, Polling } from './poller';
import { SessionCache } from './session-cache';

function setVisibility(state: 'visible' | 'hidden') {
  vi.spyOn(document, 'visibilityState', 'get').mockReturnValue(state);
  document.dispatchEvent(new Event('visibilitychange'));
}

function setup() {
  const requests: Subject<number>[] = [];
  const load = (): Observable<number> => {
    requests.push(new Subject());
    return requests.at(-1)!;
  };
  const poller = new Poller({ load, intervalMs: 1000, maxBackoffMs: 4000 }, document);
  const succeed = (value: number) => {
    requests.at(-1)!.next(value);
    requests.at(-1)!.complete();
  };
  const fail = () => requests.at(-1)!.error(new Error('down'));

  return { poller, requests, load, succeed, fail };
}

describe('Poller', () => {
  beforeEach(() => vi.useFakeTimers());

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('never overlaps and waits for the answer before planning the next request', () => {
    const { poller, requests, succeed } = setup();

    poller.watch();
    vi.advanceTimersByTime(5000);
    poller.refresh();
    expect(requests).toHaveLength(1);

    succeed(1);
    vi.advanceTimersByTime(1000);
    expect(requests).toHaveLength(2);
  });

  it('backs off on errors up to a limit and keeps the last data', () => {
    const { poller, requests, succeed, fail } = setup();

    poller.watch();
    succeed(7);

    for (const wait of [1000, 2000, 4000, 4000]) {
      vi.advanceTimersByTime(wait - 1);

      const before = requests.length;

      vi.advanceTimersByTime(1);
      expect(requests.length).toBe(before + 1);
      fail();
    }

    expect(poller.data()).toBe(7);
    expect(poller.problem()).not.toBeNull();
  });

  it('gives up on a request that never answers', () => {
    const { poller, requests } = setup();

    poller.watch();
    vi.advanceTimersByTime(30_000);
    expect(poller.problem()?.kind).toBe('unreachable');

    vi.advanceTimersByTime(2000);
    expect(requests).toHaveLength(2);
  });

  it('pauses while hidden and asks at once when shown again', () => {
    const { poller, requests, succeed } = setup();

    poller.watch();
    succeed(1);
    setVisibility('hidden');
    vi.advanceTimersByTime(60_000);
    expect(requests).toHaveLength(1);

    setVisibility('visible');
    expect(requests).toHaveLength(2);
  });

  it('is shared, stops with its last watcher and is emptied on sign-out', () => {
    const { load, requests, succeed } = setup();

    @Component({ template: '' })
    class Watcher {
      readonly poller = inject(Polling).watch('status', { load, intervalMs: 1000 });
    }

    const first = TestBed.createComponent(Watcher);
    const second = TestBed.createComponent(Watcher);

    expect(second.componentInstance.poller).toBe(first.componentInstance.poller);
    expect(requests).toHaveLength(1);

    succeed(5);
    TestBed.inject(SessionCache).clear();
    expect(first.componentInstance.poller.data()).toBeUndefined();

    first.destroy();
    vi.advanceTimersByTime(1000);
    expect(requests).toHaveLength(2);

    second.destroy();
    expect(requests[1].observed).toBe(false);
  });
});
