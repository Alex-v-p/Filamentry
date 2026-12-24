import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Routes, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { PRINTER_STATUS_SOURCE } from '../../../core/shell/shell-sources';
import { DEVICE_STORAGE } from '../data/device-storage';
import { memoryStorage, model } from '../data/library-testing';
import { libraryRoutes } from '../library.routes';

@Component({ template: '' })
class ModelPage {}

const routes: Routes = [...libraryRoutes, { path: 'models/:id', component: ModelPage }];

describe('the results of a search', () => {
  afterEach(() => localStorage.clear());

  async function open(url: string) {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter(routes),
        { provide: DEVICE_STORAGE, useValue: memoryStorage(null).storage },
        { provide: PRINTER_STATUS_SOURCE, useValue: () => undefined },
      ],
    });

    const harness = await RouterTestingHarness.create(url);
    const http = TestBed.inject(HttpTestingController);
    const page = () => harness.routeNativeElement!;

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

    const list = (items: ReturnType<typeof model>[], layout: string) =>
      answer('/api/v1/catalogue/models', {
        items,
        total: items.length,
        limit: 24,
        offset: 0,
        search: { layout, corrections: [], matched_fields: ['name'] },
      });

    const button = (label: string) =>
      [...page().querySelectorAll('button')].find((one) => one.textContent?.trim() === label);

    return { http, page, answer, list, button };
  }

  const names = (page: HTMLElement) =>
    [...page.querySelectorAll('[data-model-link]')].map((link) => link.textContent?.trim());

  it('tells the server which search led to the opened model', async () => {
    const { page, list, http } = await open('/?q=sleeve');

    await list([model({ id: 'a', name: 'Sleeve A' }), model({ id: 'b' })], 'several');

    await vi.waitFor(() => expect(names(page())).toHaveLength(2));

    page().querySelector<HTMLElement>('[data-model-link="a"]')!.click();

    const request = http.expectOne('/api/v1/library/models/a/opened');

    expect(request.request.body).toEqual({ search_text: 'sleeve' });
  });

  it('offers to remove the filter that hides every match, and removes it', async () => {
    const { answer, list, button } = await open('/?q=bracket&colour=Black');

    await list([], 'none');
    await answer('/api/v1/library/near-misses', {
      without_filters: [{ filter: 'colours', value: null, models: 1 }],
      without_any_filter: 1,
      suggested_tags: [],
      archived: [],
    });
    await answer('/api/v1/library/choices', {
      colours: [{ value: 'Black', label: 'Black', count: 0 }],
    });

    await vi.waitFor(() => expect(button('Remove “Black”')).toBeDefined());

    button('Remove “Black”')!.click();

    const request = await list([model()], 'several');

    expect(request.params.has('colours')).toBe(false);
    expect(request.params.get('text')).toBe('bracket');
  });
});
