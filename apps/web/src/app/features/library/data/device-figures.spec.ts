import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { SessionCache } from '../../../core/data/session-cache';
import { DeviceCopy } from './device-copy';
import { DeviceFigures, FIGURES_AFTER_MS } from './device-figures';
import { DEVICE_STORAGE } from './device-storage';
import { ANY_FILAMENT } from './kept-facts';
import { memoryStorage } from './library-testing';

const gramRow = (id: string) => ({ model: { id, name: id }, grams: '5' });

const answer = (...ids: string[]) => ({
  matches: ids.map(gramRow),
  no_estimate: [],
  material_unknown: [],
});

describe('the figures kept for filtering offline', () => {
  afterEach(() => vi.useRealTimers());

  function setUp() {
    vi.useFakeTimers();

    const memory = memoryStorage();

    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: DEVICE_STORAGE, useValue: memory.storage },
      ],
    });

    const http = TestBed.inject(HttpTestingController);
    const figures = TestBed.inject(DeviceFigures);
    const deviceCopy = TestBed.inject(DeviceCopy);
    const sent = () => http.match((request) => request.url === '/api/v1/catalogue/grams');

    return { figures, deviceCopy, sent, stored: memory.stored };
  }

  it('reads a little later, and keeps every row with its limit and the estimate choices', async () => {
    const { figures, sent, stored } = setUp();

    figures.read();
    expect(sent()).toEqual([]);
    await vi.advanceTimersByTimeAsync(FIGURES_AFTER_MS);

    for (const request of sent()) {
      const choice = request.request.params.get('estimates');

      request.flush(choice ? answer(choice) : answer('comb'));
    }

    await vi.advanceTimersByTimeAsync(0);

    expect(stored()?.facts?.grams?.[ANY_FILAMENT]['comb'].limit).toBe('10000');
    expect(stored()?.facts?.estimates).toEqual({
      slicer: ['slicer'],
      entered: ['entered'],
      none: ['none'],
    });
  });

  it('replaces a read that didn’t finish', async () => {
    const { figures, sent } = setUp();

    figures.read();
    await vi.advanceTimersByTimeAsync(FIGURES_AFTER_MS);
    const first = sent();

    figures.read();

    expect(first.every((request) => request.cancelled)).toBe(true);
  });

  it('writes nothing for an answer that arrives after signing out', async () => {
    const { figures, deviceCopy, sent, stored } = setUp();

    figures.read();
    await vi.advanceTimersByTimeAsync(FIGURES_AFTER_MS);
    const asked = sent();

    TestBed.inject(SessionCache).clear();
    await vi.advanceTimersByTimeAsync(0);

    expect(asked.every((request) => request.cancelled)).toBe(true);
    expect(stored()).toBeNull();
    expect(deviceCopy.library()).toBeNull();
  });
});
