import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { Connection } from '../../../core/shell/connection';
import { DEVICE_STORAGE, StoredLibrary } from './device-storage';
import { FACTS_REFRESH_MS, LibraryFacts } from './library-facts';
import { memoryStorage } from './library-testing';

/** What a reload without the server finds on the device. */
const kept: StoredLibrary = {
  models: [],
  contents: null,
  tags: {},
  savedAt: 0,
  tiles: {
    'model-1': {
      arrivedAt: { prints: 0, plan: 0, filament: 0, files: 0, pieces: 0 },
      facts: {
        model_id: 'model-1',
        prints: { state: 'ready', value: { running: null, to_confirm: 1 } },
        plan: { state: 'ready', value: null },
        filament: { state: 'ready', value: null },
        files: { state: 'ready', value: null },
        pieces: { state: 'ready', value: null },
      },
    },
  },
};

describe('the facts of a tile', () => {
  it('refreshes a tile that returns after missing a polling tick', async () => {
    vi.useFakeTimers({ toFake: ['Date', 'setInterval', 'clearInterval'] });
    const callbacks: { report?: IntersectionObserverCallback } = {};
    const observer = { observe: vi.fn(), unobserve: vi.fn(), disconnect: vi.fn() };

    vi.stubGlobal(
      'IntersectionObserver',
      vi.fn(function (callback: IntersectionObserverCallback) {
        callbacks.report = callback;
        return observer;
      }),
    );

    try {
      TestBed.configureTestingModule({
        providers: [
          provideHttpClient(),
          provideHttpClientTesting(),
          { provide: DEVICE_STORAGE, useValue: memoryStorage().storage },
        ],
      });

      const store = TestBed.inject(LibraryFacts);
      const http = TestBed.inject(HttpTestingController);
      const tile = document.createElement('div');
      const stop = store.watch('model-1', tile);
      const bounds = tile.getBoundingClientRect();
      const report = (entry: IntersectionObserverEntry) =>
        callbacks.report?.([entry], observer as unknown as IntersectionObserver);
      const entry: IntersectionObserverEntry = {
        target: tile,
        isIntersecting: true,
        intersectionRatio: 1,
        boundingClientRect: bounds,
        intersectionRect: bounds,
        rootBounds: null,
        time: 0,
      };

      await Promise.resolve();
      http.expectNone((request) => request.url === '/api/v1/catalogue/facts');

      vi.advanceTimersByTime(1000);
      report(entry);
      await Promise.resolve();

      http
        .expectOne((request) => request.url === '/api/v1/catalogue/facts')
        .flush([kept.tiles!['model-1'].facts]);

      const away = { ...entry, isIntersecting: false, intersectionRatio: 0 };
      report(away);
      vi.advanceTimersByTime(FACTS_REFRESH_MS - 1000);
      await Promise.resolve();
      http.expectNone((request) => request.url === '/api/v1/catalogue/facts');

      report(entry);
      await Promise.resolve();
      const refresh = http.expectOne((request) => request.url === '/api/v1/catalogue/facts');

      report(away);
      report(entry);
      await Promise.resolve();
      http.expectNone((request) => request.url === '/api/v1/catalogue/facts');
      refresh.flush([]);

      stop();
      expect(observer.unobserve).toHaveBeenCalledWith(tile);
    } finally {
      TestBed.resetTestingModule();
      vi.unstubAllGlobals();
      vi.useRealTimers();
    }
  });

  it('are the last known ones without the server, also after a reload', async () => {
    const { storage } = memoryStorage(kept);

    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: DEVICE_STORAGE, useValue: storage },
      ],
    });

    const facts = TestBed.inject(LibraryFacts).of(signal('model-1'));
    const connection = TestBed.inject(Connection);

    connection.missed();
    connection.missed();

    await vi.waitFor(() => expect(facts()).toMatchObject({ state: 'ready' }));
  });

  it('are unknown when older than the age the banner gives', async () => {
    // The list was saved again long after this tile last had an answer.
    const { storage } = memoryStorage({ ...kept, savedAt: 3_600_000 });

    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: DEVICE_STORAGE, useValue: storage },
      ],
    });

    const facts = TestBed.inject(LibraryFacts).of(signal('model-1'));
    const connection = TestBed.inject(Connection);

    connection.missed();
    connection.missed();

    await vi.waitFor(() =>
      expect(facts()).toMatchObject({
        state: 'ready',
        facts: { prints: { state: 'unavailable', value: null } },
      }),
    );
  });

  it('count as not loaded once the server can’t be reached, instead of loading on', () => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: DEVICE_STORAGE, useValue: memoryStorage().storage },
      ],
    });

    const facts = TestBed.inject(LibraryFacts).of(signal('model-1'));
    const connection = TestBed.inject(Connection);

    expect(facts().state).toBe('loading');

    connection.missed();
    connection.missed();

    expect(facts().state).toBe('failed');
  });
});
