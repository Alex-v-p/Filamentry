import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideLocationMocks } from '@angular/common/testing';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { PRINTER_STATUS_SOURCE } from '../../../core/shell/shell-sources';
import { DEVICE_STORAGE } from '../data/device-storage';
import { memoryStorage, model } from '../data/library-testing';
import { libraryRoutes } from '../library.routes';
import type { FitRow } from './fit-results';

function fitRow(id: string, verdict: Partial<FitRow['verdict']>): FitRow {
  return {
    model: {
      id,
      name: id,
      is_demo: false,
      favourite: false,
      preview_state: 'no_file',
      preview_file_id: null,
      needed_parts: 1,
      good_prints: 0,
      has_file: true,
    },
    verdict: {
      model_id: id,
      state: 'cannot_judge',
      plates_total: 1,
      plates_fitting: null,
      left_out_optional: [],
      other_spool_has_enough: false,
      colour_change_waste_missing: false,
      ...verdict,
    },
  };
}

const late = { reason: { code: 'check_ran_out' as const, is_only_spool: false } };

describe('Fits filament on hand', () => {
  afterEach(() => localStorage.clear());

  async function open(url: string) {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter(libraryRoutes),
        provideLocationMocks(),
        { provide: DEVICE_STORAGE, useValue: memoryStorage().storage },
        { provide: PRINTER_STATUS_SOURCE, useValue: () => undefined },
      ],
    });

    const harness = await RouterTestingHarness.create(url);
    const http = TestBed.inject(HttpTestingController);

    TestBed.inject(Router).setUpLocationChangeListener();

    const answer = async (path: string, body: object) => {
      const request = await vi.waitFor(() => {
        const [found] = http.match((sent) => sent.url === path);

        expect(found).toBeDefined();

        return found;
      });

      request.flush(body);
      harness.detectChanges();

      return request.request;
    };

    const list = (items: ReturnType<typeof model>[]) =>
      answer('/api/v1/catalogue/models', {
        items,
        total: items.length,
        limit: 24,
        offset: 0,
        search: null,
      });

    const names = (section: string) =>
      [
        ...harness.routeNativeElement!.querySelectorAll(
          `[data-section="${section}"] [data-model-link]`,
        ),
      ].map((link) => link.textContent?.trim());

    const button = (words: string) =>
      [...harness.routeNativeElement!.querySelectorAll('button')].find(
        (found) => found.textContent?.trim() === words,
      );

    return { harness, answer, list, names, button };
  }

  it('keeps what can’t be told and what doesn’t fit apart from the fitting ones', async () => {
    const { answer, list, names } = await open('/?fits=free');

    await list([model({ id: 'comb', name: 'comb' })]);
    await answer('/api/v1/catalogue/fits', {
      fits: [fitRow('comb', { state: 'fits' })],
      cannot_judge: [fitRow('hook', late)],
      does_not_fit: [fitRow('tray', { state: 'does_not_fit' })],
    });

    await vi.waitFor(() => expect(names('fits')).toEqual(['comb']));
    expect(names('cannot-judge')).toEqual(['hook']);
    expect(names('does-not-fit')).toEqual(['tray']);
  });

  it('checks every model that ran out of time, and moves each to its section', async () => {
    const { answer, list, names, button } = await open('/?fits=free&loaded=1');

    await list([]);
    await answer('/api/v1/catalogue/fits', {
      fits: [],
      cannot_judge: [fitRow('hook', late), fitRow('tray', late)],
      does_not_fit: [],
    });
    await vi.waitFor(() => expect(button('Check again')).toBeDefined());
    button('Check again')!.click();

    const request = await answer('/api/v1/catalogue/fits/check-again', {
      verdicts: [
        fitRow('hook', { state: 'fits' }).verdict,
        fitRow('tray', { state: 'does_not_fit' }).verdict,
      ],
    });

    expect(request.body).toEqual({ model_ids: ['hook', 'tray'], loaded_only: true });
    expect(request.headers.get('Idempotency-Key')).toBeTruthy();
    expect(names('fits')).toEqual(['hook']);
    expect(names('does-not-fit')).toEqual(['tray']);
    expect(names('cannot-judge')).toEqual([]);
  });

  it('offers to take a filter off when nothing is left at all', async () => {
    const { answer, list, harness } = await open('/?fits=free&colour=Red');

    await list([]);
    await answer('/api/v1/catalogue/fits', { fits: [], cannot_judge: [], does_not_fit: [] });

    await vi.waitFor(() =>
      expect(harness.routeNativeElement!.querySelector('app-filter-no-match')).not.toBeNull(),
    );
  });
});
