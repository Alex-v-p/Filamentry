import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Injector, runInInjectionContext, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { SessionCache } from '../../../core/data/session-cache';
import { Connection } from '../../../core/shell/connection';
import { FilamentStore, REFRESH_MS, SLOT_IN_USE_REFRESH_MS } from './filament-store';
import type { FilamentView } from './filament-types';

const LIST = '/api/v1/filament';

const SLOTS = '/api/v1/filament/slots';

const slotsAnswer = (inUse: boolean) => ({
  slots: [{ channel: 1, in_use: inUse }],
  holder: { channel: null, in_use: false },
});

describe('FilamentStore', () => {
  let store: FilamentStore;

  let http: HttpTestingController;

  let injector: Injector;

  beforeEach(() => {
    vi.useFakeTimers();
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    store = TestBed.inject(FilamentStore);
    http = TestBed.inject(HttpTestingController);
    injector = TestBed.inject(Injector);
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  function watch(run: () => void): void {
    runInInjectionContext(injector, run);
    TestBed.tick();
  }

  const asked = (url: string) => http.match((request) => request.url === url);

  function answer(url: string, body: object): void {
    for (const request of asked(url)) {
      request.flush(body);
    }

    TestBed.tick();
  }

  async function pass(milliseconds: number): Promise<void> {
    await vi.advanceTimersByTimeAsync(milliseconds);
    TestBed.tick();
  }

  it('asks for the view, and again when the view changes', () => {
    const view = signal<FilamentView>({ q: 'b05' });

    watch(() => store.watchList(() => view()));

    expect(asked(LIST).at(-1)!.request.params.get('q')).toBe('b05');

    view.set({ sort: 'name' });
    TestBed.tick();

    expect(asked(LIST).at(-1)!.request.params.get('sort')).toBe('name');
  });

  it('refreshes the list every 30 s and keeps the rows when that fails', async () => {
    watch(() => store.watchList(() => ({})));
    answer(LIST, { total: 1, items: [] });

    await pass(REFRESH_MS);
    asked(LIST)[0].flush(null, { status: 500, statusText: 'Server error' });
    TestBed.tick();

    expect(store.list.data()).toEqual({ total: 1, items: [] });
    expect(store.list.refreshFailed()).toBe(true);
  });

  it('asks for the list without filters only while one is on', () => {
    const view = signal<FilamentView | undefined>(undefined);

    watch(() => store.watchEverything(() => view()));

    expect(asked(LIST)).toHaveLength(0);

    view.set({ q: 'black' });
    TestBed.tick();

    expect(asked(LIST)).toHaveLength(1);
  });

  it('asks again for the list without filters on coming back to the page', () => {
    watch(() => store.watchEverything(() => ({ q: 'black' })));
    answer(LIST, { total: 1, items: [] });

    watch(() => store.watchEverything(() => ({ q: 'black' })));

    expect(asked(LIST).length).toBeGreaterThan(0);
  });

  it('asks again for the list without filters when the connection is back', () => {
    watch(() => store.watchEverything(() => ({ q: 'black' })));
    answer(LIST, { total: 1, items: [] });
    const connection = TestBed.inject(Connection);

    connection.missed();
    connection.missed();
    connection.answered(false);
    TestBed.tick();

    expect(asked(LIST)).toHaveLength(1);
  });

  it('knows which question each answer came from', () => {
    const view = signal<FilamentView>({ q: 'b05' });

    watch(() => store.watchList(() => view()));
    answer(LIST, { total: 1, items: [] });
    view.set({ sort: 'name' });
    TestBed.tick();

    expect(store.questionOf(store.list.data()!)).toEqual({ q: 'b05' });
  });

  it('reads the slots every 5 s only while one of them is in use', async () => {
    watch(() => store.watchSlots());
    await pass(0);
    answer(SLOTS, slotsAnswer(false));

    await pass(SLOT_IN_USE_REFRESH_MS);

    expect(asked(SLOTS)).toHaveLength(0);

    await pass(REFRESH_MS);
    answer(SLOTS, slotsAnswer(true));
    await pass(SLOT_IN_USE_REFRESH_MS);

    expect(asked(SLOTS)).toHaveLength(1);
  });

  it('remembers when the slots arrived, for "In use at" without a connection', async () => {
    vi.setSystemTime(new Date('2026-01-15T17:16:00Z'));
    watch(() => store.watchSlots());
    await pass(0);
    answer(SLOTS, slotsAnswer(false));

    expect(store.slotsReceivedAt()).toBe(Date.parse('2026-01-15T17:16:00Z'));
  });

  it('forgets the slots on signing out', async () => {
    watch(() => store.watchSlots());
    await pass(0);
    answer(SLOTS, slotsAnswer(false));

    TestBed.inject(SessionCache).clear();

    expect(store.slots()).toBeUndefined();
  });

  it('asks for everything that is watched after a save', async () => {
    watch(() => {
      store.watchList(() => ({}));
      store.watchSlots();
    });
    await pass(0);
    answer(LIST, { total: 1, items: [] });
    answer(SLOTS, slotsAnswer(false));

    store.reload();
    await pass(0);

    expect(asked(LIST)).toHaveLength(1);
    expect(asked(SLOTS)).toHaveLength(1);
  });

  it('forgets the answers from before a save', () => {
    watch(() => store.watchList(() => ({ material: ['PETG'] })));
    answer(LIST, { total: 0, items: [] });

    expect(store.loadedLists()).toHaveLength(1);

    store.reload();

    expect(store.loadedLists()).toHaveLength(0);
  });
});
