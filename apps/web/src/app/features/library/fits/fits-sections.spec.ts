import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideLocationMocks } from '@angular/common/testing';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { Connection } from '../../../core/shell/connection';
import { PRINTER_STATUS_SOURCE } from '../../../core/shell/shell-sources';
import { DEVICE_STORAGE } from '../data/device-storage';
import { LibraryStore } from '../data/library-store';
import { memoryStorage, model, savedFilters } from '../data/library-testing';
import { onPhone, openFilteredPage, removeOverlays } from '../filters/filtered-page-testing';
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
      distinct_plates: 1,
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
  afterEach(() => {
    localStorage.clear();
    removeOverlays();
  });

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

  it('links fit reasons to the existing forms and pages', async () => {
    const { answer, list, harness } = await open('/?fits=free&loaded=1');

    await list([]);
    await answer('/api/v1/catalogue/fits', {
      fits: [],
      cannot_judge: [
        fitRow('file', { reason: { code: 'no_file', is_only_spool: false } }),
        fitRow('weigh', {
          reason: {
            code: 'never_weighed',
            is_only_spool: true,
            spool: { spool_id: 'sage', label: 'Sage 1', code: 'S-01' },
          },
        }),
        fitRow('slot', {
          reason: {
            code: 'slot_unknown',
            is_only_spool: false,
            slot: { slot_kind: 'feeder', channel: 4 },
          },
        }),
        fitRow('holder', {
          reason: {
            code: 'slot_unknown',
            is_only_spool: false,
            slot: { slot_kind: 'external', channel: null },
          },
        }),
        fitRow('confirm', {
          reason: {
            code: 'spool_in_use',
            is_only_spool: false,
            print: { attempt_id: 'label', end: 'ended', name: 'Label' },
          },
        }),
      ],
      does_not_fit: [
        fitRow('change', { state: 'does_not_fit', other_spool_has_enough: true }),
        fitRow('add', { state: 'does_not_fit' }),
      ],
    });

    const link = (words: string) =>
      [...harness.routeNativeElement!.querySelectorAll('a')]
        .find((one) => one.textContent?.trim() === words)
        ?.getAttribute('href');

    await vi.waitFor(() => expect(link('Add file')).toBe('/models/file/files/new'));
    expect(link('Weigh Sage 1')).toBe('/filament/weigh?spool=sage');
    expect(link('Set slot 4')).toBe('/filament/slots/4');
    expect(link('Set the spool holder')).toBe('/filament/slots/holder');
    expect(link('Confirm print')).toBe('/printer/confirm/label');
    expect(link('Change slots')).toBe('/filament');
    expect(link('Add spool')).toBe('/filament/add');
  });

  it.each([false, true])(
    'opens the estimate form with ambiguous figures: %s',
    async (ambiguous) => {
      const page = await openFilteredPage('/?fits=free');
      const plate = { plate_id: 'plate-2', name: 'Cover', number: '2' };

      await page.list([]);
      await page.answer('/api/v1/catalogue/fits', {
        fits: [],
        cannot_judge: [
          fitRow('cover', { reason: { code: 'incomplete_estimate', is_only_spool: false, plate } }),
          fitRow('base', { reason: { code: 'no_estimate', is_only_spool: false } }),
        ],
        does_not_fit: [],
      });

      const buttons = () =>
        [...document.querySelectorAll('button')].filter(
          (one) => one.textContent?.trim() === 'Add estimate',
        );

      await vi.waitFor(() => expect(buttons()).toHaveLength(1));
      buttons()[0].click();
      const figures = {
        summary: { place: 'in_use', state: 'incomplete', for_filaments: null },
        channels: [{ channel: 1, grams: '12.50', material: 'PLA', colour_name: 'Sage' }],
        duration_s: null,
        not_used: [],
        grams_include_waste: null,
      };
      const petg = {
        ...figures,
        summary: {
          ...figures.summary,
          for_filaments: [{ material: 'PETG', colour_name: 'Black' }],
        },
        channels: [{ channel: 1, grams: '20.00', material: 'PETG', colour_name: 'Black' }],
      };
      await page.answer(
        '/api/v1/imports/plates/plate-2/figures',
        ambiguous ? [petg, figures] : [figures],
      );

      await vi.waitFor(() => {
        const field = document.querySelector<HTMLInputElement>('input[aria-label^="Grams of"]');

        expect(field?.value).toBe(ambiguous ? '' : '12.50');
      });
    },
  );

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

  it('sets a missing colour from the row, and has the list checked again', async () => {
    const page = await openFilteredPage('/?fits=free');
    const plate = { plate_id: 'plate-1', name: 'Plate 1', number: '1' };
    const noColour = { reason: { code: 'no_colour' as const, is_only_spool: false, plate } };
    const fits = { fits: [], cannot_judge: [fitRow('hook', noColour)], does_not_fit: [] };
    const button = (words: string) =>
      [...document.querySelectorAll('button')].find((one) => one.textContent?.trim() === words);

    await page.list([]);
    await page.contents();
    await page.answer('/api/v1/catalogue/fits', fits);
    await vi.waitFor(() => expect(button('Set colour')).toBeDefined());
    button('Set colour')!.click();
    await page.answer('/api/v1/imports/plates/plate-1', {
      total_grams: '12.50',
      channels: [],
    });
    await vi.waitFor(() => expect(document.querySelector('[role=radio]')).not.toBeNull());
    document.querySelector<HTMLElement>('[role=radio]:nth-child(2)')!.click();
    page.harness.detectChanges();
    button('Save')!.click();
    await page.answer('/api/v1/imports/plates/plate-1/filament-names', {});

    await page.list([]);
    await page.contents();
    await page.sent('/api/v1/catalogue/fits');
  });

  it('has no "Set colour" without a connection', async () => {
    const isOffline = signal(false);
    const page = await openFilteredPage('/?fits=free', [
      { provide: Connection, useValue: { isOffline, restored: signal(0) } },
    ]);
    const plate = { plate_id: 'plate-1', name: 'Plate 1', number: '1' };
    const noColour = { reason: { code: 'no_colour' as const, is_only_spool: false, plate } };

    await page.list([]);
    await page.contents();
    await page.answer('/api/v1/catalogue/fits', {
      fits: [],
      cannot_judge: [fitRow('hook', noColour)],
      does_not_fit: [],
    });
    await vi.waitFor(() => expect(page.text()).toContain('Set colour'));
    isOffline.set(true);
    page.harness.detectChanges();

    await vi.waitFor(() => expect(page.text()).not.toContain('Set colour'));
  });

  it('offers to take a filter off when nothing is left at all', async () => {
    const { answer, list, harness } = await open('/?fits=free&colour=Red');

    await list([]);
    await answer('/api/v1/catalogue/fits', { fits: [], cannot_judge: [], does_not_fit: [] });

    await vi.waitFor(() =>
      expect(harness.routeNativeElement!.querySelector('app-filter-no-match')).not.toBeNull(),
    );
  });

  it('goes back to the rows on screen when the next question fails', async () => {
    const page = await openFilteredPage('/?fits=free');
    const fits = { fits: [], cannot_judge: [fitRow('hook', late)], does_not_fit: [] };

    await page.list([]);
    await page.answer('/api/v1/catalogue/fits', fits);
    await vi.waitFor(() => expect(page.names('cannot-judge')).toEqual(['hook']));

    await page.router.navigateByUrl('/?fits=free&colour=Red');
    await page.fail('/api/v1/catalogue/fits');

    await vi.waitFor(() => expect(page.address()).not.toContain('Red'));
    expect(page.text()).toContain('The list didn’t load.');
    expect(page.names('cannot-judge')).toEqual(['hook']);
  });

  it('keeps the newer answer when a late check arrives after it', async () => {
    const page = await openFilteredPage('/?fits=free');

    await page.list([]);
    await page.contents();
    await page.answer('/api/v1/catalogue/fits', {
      fits: [],
      cannot_judge: [fitRow('hook', late), fitRow('tray', late)],
      does_not_fit: [],
    });
    await vi.waitFor(() => expect(page.names('cannot-judge')).toEqual(['hook', 'tray']));
    [...page.harness.routeNativeElement!.querySelectorAll('button')]
      .find((button) => button.textContent?.trim() === 'Check again')!
      .click();

    const check = await page.sent('/api/v1/catalogue/fits/check-again');

    // "tray" was archived in the meantime.
    TestBed.inject(LibraryStore).refreshContents();
    await page.contents();
    await page.answer('/api/v1/catalogue/fits', {
      fits: [],
      cannot_judge: [fitRow('hook', late)],
      does_not_fit: [],
    });
    check.flush({
      verdicts: [
        fitRow('hook', { state: 'fits' }).verdict,
        fitRow('tray', { state: 'does_not_fit' }).verdict,
      ],
    });
    page.harness.detectChanges();

    await vi.waitFor(() => expect(page.names('fits')).toEqual(['hook']));
    expect(page.names('does-not-fit')).toEqual([]);
  });

  it('shows the fitting models while their grams are on the way', async () => {
    const page = await openFilteredPage('/?fits=free', [onPhone]);

    await page.list([]);
    await page.answer('/api/v1/catalogue/fits', {
      fits: [fitRow('comb', { state: 'fits' })],
      cannot_judge: [],
      does_not_fit: [],
    });
    await vi.waitFor(() => expect(page.names('fits')).toEqual(['comb']));

    await page.router.navigateByUrl('/?fits=free&maxg=50');
    const grams = await page.sent('/api/v1/catalogue/grams');

    expect(page.names('fits')).toEqual(['comb']);

    grams.flush({}, { status: 500, statusText: 'Server Error' });
    page.harness.detectChanges();

    await vi.waitFor(() => expect(page.address()).not.toContain('maxg'));
    expect(page.text()).toContain('The list didn’t load.');
  });

  it('moves the focus to the first row that "Show all" brings', async () => {
    const { answer, list, names, button, harness } = await open('/?fits=free');
    const unknown = ['one', 'two', 'three', 'four', 'five', 'six'];

    await list([]);
    await answer('/api/v1/catalogue/fits', {
      fits: [],
      cannot_judge: unknown.map((id) => fitRow(id, late)),
      does_not_fit: [],
    });
    await vi.waitFor(() => expect(names('cannot-judge')).toHaveLength(5));
    document.body.append(harness.routeNativeElement!);
    button('Show all 6')!.click();
    harness.detectChanges();

    await vi.waitFor(() => expect(document.activeElement?.textContent?.trim()).toBe('six'));
    harness.routeNativeElement!.remove();
  });

  it('drops the answer of another list, and offers to try again when its own fails', async () => {
    const page = await openFilteredPage('/?fits=free');
    const saved = {
      id: 's1',
      name: 'What fits',
      filters: savedFilters({ fits_on_hand: 'free' }),
      lost_filters: [],
      models: 1,
      version: 1,
    };

    await page.list([]);
    await page.answer('/api/v1/library/saved-searches', [saved]);
    await page.answer('/api/v1/catalogue/fits', {
      fits: [],
      cannot_judge: [fitRow('hook', late)],
      does_not_fit: [],
    });
    await vi.waitFor(() => expect(page.names('cannot-judge')).toEqual(['hook']));

    await page.router.navigateByUrl('/searches/s1');
    await page.fail('/api/v1/catalogue/fits');

    await vi.waitFor(() => expect(page.text()).toContain('Try again'));
    expect(page.names('cannot-judge')).toEqual([]);
  });
});
