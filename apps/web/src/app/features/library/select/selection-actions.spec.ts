import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideLocationMocks } from '@angular/common/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { PRINTER_STATUS_SOURCE } from '../../../core/shell/shell-sources';
import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { DEVICE_STORAGE } from '../data/device-storage';
import { facts, memoryStorage, model } from '../data/library-testing';
import { libraryRoutes } from '../library.routes';
import { bulkAnswer, button, dialogText, press } from './organise-testing';

const models = ['comb', 'hook'].map((id) => model({ id, name: id }));

/** `printing` are the models that the printer is busy with. */
async function openAndSelectAll(printing: string[] = []) {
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

  const list = { items: models, total: models.length, limit: 24, offset: 0, search: null };

  await answer('/api/v1/catalogue/models', list);
  await vi.waitFor(() => expect(page().querySelector('[data-model-link]')).not.toBeNull());
  await answer(
    '/api/v1/catalogue/facts',
    models.map((one) => {
      const state = facts(printing.includes(one.id) ? { running: 24 } : {});

      return state.state === 'ready' ? { ...state.facts, model_id: one.id } : null;
    }),
  );

  page().querySelector<HTMLInputElement>('input[type=checkbox]')!.click();
  harness.detectChanges();
  await press('Select all 2');
  // "Select all" reads the whole list, also what the page doesn't show.
  await answer('/api/v1/catalogue/models', list);
  await settle();

  return { http, harness };
}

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
});
