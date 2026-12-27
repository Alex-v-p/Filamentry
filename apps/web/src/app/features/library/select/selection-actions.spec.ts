import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideLocationMocks } from '@angular/common/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { Router } from '@angular/router';

import { PRINTER_STATUS_SOURCE } from '../../../core/shell/shell-sources';
import { cleanUpPage, press as pressKey, settle } from '../../../shared/ui/surface/surface-testing';
import { DEVICE_STORAGE } from '../data/device-storage';
import { facts, memoryStorage, model } from '../data/library-testing';
import { libraryRoutes } from '../library.routes';
import { bulkAnswer, button, dialogText, press } from './organise-testing';

const models = ['comb', 'hook'].map((id) => model({ id, name: id }));

/** The library with both models on the page. `total` is how many the list has in all. */
async function openLibrary(printing: string[] = [], total = models.length, planned: string[] = []) {
  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(),
      provideHttpClientTesting(),
      provideRouter(libraryRoutes),
      provideLocationMocks(),
      { provide: DEVICE_STORAGE, useValue: memoryStorage(null).storage },
      { provide: PRINTER_STATUS_SOURCE, useValue: () => undefined },
    ],
  });

  const harness = await RouterTestingHarness.create('/');
  const http = TestBed.inject(HttpTestingController);
  const page = () => harness.routeNativeElement!;

  document.querySelector('body')!.append(page());

  const answer = async (path: string, body: object | null) => {
    const request = await vi.waitFor(() => {
      const [found] = http.match((sent) => sent.url === path);

      expect(found).toBeDefined();

      return found;
    });

    request.flush(body);
    harness.detectChanges();
  };

  const list = { items: models, total, limit: 24, offset: 0, search: null };

  await answer('/api/v1/catalogue/models', list);
  await vi.waitFor(() => expect(page().querySelector('[data-model-link]')).not.toBeNull());
  await answer(
    '/api/v1/catalogue/facts',
    models.map((one) => {
      const state = facts({
        ...(printing.includes(one.id) ? { running: 24 } : {}),
        ...(planned.includes(one.id) ? { plan: {} } : {}),
      });

      return state.state === 'ready' ? { ...state.facts, model_id: one.id } : null;
    }),
  );

  page().querySelector<HTMLInputElement>('input[type=checkbox]')!.click();
  harness.detectChanges();

  const go = async (url: string) => {
    await TestBed.inject(Router).navigateByUrl(url);
    await settle();
  };

  return { http, harness, answer, go, list };
}

/** `printing` are the models that the printer is busy with. */
async function openAndSelectAll(printing: string[] = [], planned: string[] = []) {
  const library = await openLibrary(printing, models.length, planned);

  await press('Select all 2');
  // "Select all" reads the whole list, also what the page doesn't show.
  await library.answer('/api/v1/catalogue/models', library.list);
  await settle();

  return library;
}

const bar = () => document.querySelector('app-selection-bar');

const barText = () => bar()?.textContent ?? '';

describe('the bar while selecting', () => {
  afterEach(() => {
    cleanUpPage();
    document.querySelectorAll('body > app-library-page').forEach((element) => element.remove());
    localStorage.clear();
    sessionStorage.clear();
  });

  it('gives every selected model a star in one request', async () => {
    const { http } = await openAndSelectAll();

    await press('Favourite');

    const request = http.expectOne('/api/v1/library/bulk/favourites');

    expect(request.request.body).toEqual({ model_ids: ['comb', 'hook'], favourite: true });
    request.flush(bulkAnswer([{ id: 'comb' }, { id: 'hook' }]));
  });

  it('asks first when one of them is printing, and archives only the other', async () => {
    const { http } = await openAndSelectAll(['hook']);

    await press('Archive');

    expect(dialogText()).toContain('1 of 2 can’t be archived');
    http.expectNone('/api/v1/catalogue/archive');

    await press('Archive the other 1');

    const request = http.expectOne('/api/v1/catalogue/archive');

    expect(request.request.body).toEqual({ model_ids: ['comb'], archived: true });
  });

  it('keeps a planned model out of the archive and offers the way to the plan', async () => {
    const { http } = await openAndSelectAll([], ['hook']);

    await press('Archive');

    expect(dialogText()).toContain('is in your plan');
    expect(dialogText()).toContain('Open the planner');

    await press('Archive the other 1');

    const request = http.expectOne('/api/v1/catalogue/archive');

    expect(request.request.body).toEqual({ model_ids: ['comb'], archived: true });
  });

  it('greys Archive with its reason when none can be archived', async () => {
    const { http } = await openAndSelectAll(['comb', 'hook']);
    const archive = button('Archive');

    expect(archive.getAttribute('aria-disabled')).toBe('true');
    expect(document.querySelector('app-selection-bar')!.textContent).toContain(
      'None of these can be archived',
    );

    await press('Archive');

    http.expectNone('/api/v1/catalogue/archive');
  });

  it('ends on a new filter but not on another sort order', async () => {
    const { go } = await openAndSelectAll();

    await go('/?sort=name');
    expect(barText()).toContain('2 selected');

    await go('/?sort=name&tag=workshop');
    expect(bar()).toBeNull();
  });

  it.each(['a new filter', 'Escape'])('ticks nothing that arrives after %s', async (how) => {
    const { http, go } = await openLibrary();

    await press('Select all 2');

    const reading = http.match((request) => request.url === '/api/v1/catalogue/models')[0];

    if (how === 'Escape') {
      pressKey('Escape');
      await settle();
    } else {
      await go('/?tag=workshop');
    }

    expect(bar()).toBeNull();
    expect(reading.cancelled).toBe(true);
  });

  it('reads the models beyond the page again after a change', async () => {
    const { answer, list } = await openLibrary([], 3);
    const beyond = model({ id: 'rail', name: 'rail' });

    await press('Select all 3');
    await answer('/api/v1/catalogue/models', { ...list, items: [...models, beyond] });
    await settle();
    await press('Favourite');
    await answer(
      '/api/v1/library/bulk/favourites',
      bulkAnswer([{ id: 'comb' }, { id: 'hook' }, { id: 'rail' }]),
    );
    await settle();

    const starred = [...models, beyond].map((one) => ({ ...one, favourite: true }));

    // The page's own refresh, and the read for the model that isn't on it.
    const http = TestBed.inject(HttpTestingController);

    for (const request of http.match((sent) => sent.url === '/api/v1/catalogue/models')) {
      request.flush({ ...list, items: starred });
    }

    await settle();

    expect(button('Remove star')).toBeTruthy();
  });
});
