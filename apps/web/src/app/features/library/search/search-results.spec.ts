import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, Routes, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { AiState } from '../../../core/ai/ai-state';
import { PRINTER_STATUS_SOURCE } from '../../../core/shell/shell-sources';
import { ToastQueue } from '../../../shared/ui/toast/toast-queue';
import { DEVICE_STORAGE } from '../data/device-storage';
import { memoryStorage, model } from '../data/library-testing';
import { libraryRoutes } from '../library.routes';

@Component({ template: '' })
class ModelPage {}

const routes: Routes = [...libraryRoutes, { path: 'models/:id', component: ModelPage }];

describe('the results of a search', () => {
  afterEach(() => localStorage.clear());

  async function open(url: string, meaning = signal(false), tags = false, unreachable = false) {
    const settings = signal(
      unreachable
        ? {
            ai_on: true,
            meaning_on: true,
            node: { state: 'unreachable' },
            parts: [{ part: 'meaning', is_on: true, blocked_by: 'no_answer' }],
          }
        : undefined,
    );
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter(routes),
        {
          provide: AiState,
          useValue: {
            answers: signal(false),
            sample: signal(false),
            meaning,
            tags: signal(tags),
            settings: { data: settings },
            refresh: () => {
              settings.set(undefined);
              meaning.set(true);
            },
          },
        },
        { provide: DEVICE_STORAGE, useValue: memoryStorage(null).storage },
        { provide: PRINTER_STATUS_SOURCE, useValue: () => undefined },
      ],
    });

    const harness = await RouterTestingHarness.create(url);
    const http = TestBed.inject(HttpTestingController);
    const page = () => harness.routeNativeElement!;

    const answer = async (path: string, body: object) => {
      const request = await vi.waitFor(() => {
        const found = http
          .match((sent) => sent.url === path)
          .filter((request) => !request.cancelled)
          .at(-1);

        expect(found).toBeDefined();

        return found!;
      });

      request.flush(body);
      harness.detectChanges();

      return request.request;
    };

    const list = (items: ReturnType<typeof model>[], layout: string, corrections: object[] = []) =>
      answer('/api/v1/catalogue/models', {
        items,
        total: items.length,
        limit: 24,
        offset: 0,
        search: { layout, corrections, matched_fields: ['name'] },
      });

    const button = (label: string) =>
      [...page().querySelectorAll('button')].find((one) => one.textContent?.trim() === label);

    return { http, page, answer, list, button, harness };
  }

  const names = (page: HTMLElement) =>
    [...page.querySelectorAll('[data-model-link]')].map((link) => link.textContent?.trim());

  const meaningUrl = '/api/v1/ai/meaning';

  const close = (id: string, name: string) => ({
    model_id: id,
    name,
    reason: { field: 'name', word: 'wires', text: 'cable' },
    sample: true,
  });

  it('appends marked meaning results below the word matches', async () => {
    const { answer, page, list } = await open('/?q=wires', signal(true));

    const request = await answer(meaningUrl, {
      state: 'ready',
      items: [close('word-match', 'Word match'), close('comb', 'Cable comb')],
      is_first_clearly_closest: false,
      models_ready: 2,
      models_total: 2,
    });

    expect(request.method).toBe('POST');
    expect(request.urlWithParams).toBe(meaningUrl);
    expect(request.body).toEqual({ question: 'wires' });

    await list([model({ id: 'word-match', name: 'Word match' })], 'all_words');

    const text = page().textContent ?? '';
    const closeResults = page().querySelector('app-meaning-results')!;
    expect(text.indexOf('Word match')).toBeLessThan(text.indexOf('Close in meaning'));
    expect(closeResults.textContent).not.toContain('Word match');
    expect(closeResults.textContent).toContain('Cable comb');
    expect(closeResults.textContent).toContain('Sample');
    expect(closeResults.textContent).toContain('“wires” is close to “cable”');
  });

  it('offers to retry a known outage and rechecks the node before asking for meaning', async () => {
    const { answer, http, page, list, button } = await open(
      '/?q=wires',
      signal(false),
      false,
      true,
    );

    await list([model({ id: 'word-match', name: 'Word match' })], 'all_words');

    expect(page().textContent).toContain('Search by meaning didn’t answer');
    http.expectNone(meaningUrl);
    expect(names(page())).toContain('Word match');

    button('Try again')!.click();
    const check = http.expectOne({ method: 'POST', url: '/api/v1/ai/status/check' });
    expect(check.request.body).toBeNull();
    check.flush({ state: 'ready' });

    await answer(meaningUrl, {
      state: 'ready',
      items: [close('comb', 'Cable comb')],
      is_first_clearly_closest: true,
      models_ready: 2,
      models_total: 2,
    });
    expect(page().textContent).toContain('Cable comb');
  });

  it('keeps word results when meaning is unavailable', async () => {
    const { http, list, page } = await open('/?q=wires');

    await list([model({ id: 'word-match', name: 'Word match' })], 'all_words');

    expect(names(page())).toContain('Word match');
    expect(page().textContent).not.toContain('Close in meaning');
    http.expectNone(meaningUrl);
  });

  it('retries meaning without requesting the word results again', async () => {
    const { http, list, page, button } = await open('/?q=wires', signal(true));

    await list([model({ id: 'word-match', name: 'Word match' })], 'all_words');

    const first = await vi.waitFor(() => http.expectOne(meaningUrl));
    first.flush(null, { status: 503, statusText: 'Unavailable' });

    const retry = await vi.waitFor(() => {
      const offer = button('Try again');

      expect(offer).toBeDefined();

      return offer!;
    });

    retry.click();

    http.expectOne(meaningUrl).flush({
      state: 'ready',
      items: [close('comb', 'Cable comb')],
      is_first_clearly_closest: true,
      models_ready: 2,
      models_total: 2,
    });
    http.expectNone('/api/v1/catalogue/models');
    await vi.waitFor(() => expect(page().textContent).toContain('Cable comb'));
    expect(names(page())).toContain('Word match');
  });

  it('drops the meaning request for earlier words', async () => {
    const { http } = await open('/?q=wires', signal(true));
    const first = await vi.waitFor(() => http.expectOne(meaningUrl));

    await TestBed.inject(Router).navigateByUrl('/?q=fastener');

    const next = await vi.waitFor(() => http.expectOne(meaningUrl));

    expect(first.cancelled).toBe(true);
    expect(next.request.body).toEqual({ question: 'fastener' });
  });

  it('offers to save the search once', async () => {
    const { page, list } = await open('/?q=comb');

    await list([model()], 'all_words');

    const offers = [...page().querySelectorAll('button')].filter(
      (one) => one.textContent?.trim() === 'Save this search',
    );

    expect(offers).toHaveLength(1);
    expect(offers[0].parentElement?.querySelector('app-filter-chips')).not.toBeNull();
  });

  it('does not offer to save an empty search', async () => {
    const { list, button } = await open('/?q=missing');

    await list([], 'none');

    expect(button('Save this search')).toBeUndefined();
    const save = button('Save for future matches');
    expect(save).toBeDefined();
    save!.click();
    await vi.waitFor(() => expect(document.querySelector('app-name-dialog')).not.toBeNull());
  });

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

  const tiles = (page: HTMLElement) => page.querySelectorAll('[data-model-link]');

  const nothing = {
    without_filters: [],
    without_any_filter: 0,
    suggested_tags: [],
    archived: [],
  };

  it('shows none of the earlier models under the new words while they load', async () => {
    const { page, list } = await open('/?q=sleeve');

    await list([model({ id: 'a' }), model({ id: 'b' })], 'several');
    await vi.waitFor(() => expect(tiles(page())).toHaveLength(2));

    await TestBed.inject(Router).navigateByUrl('/?q=petg');
    TestBed.tick();

    expect(page().textContent).toContain('Searching for “petg”');
    expect(tiles(page())).toHaveLength(0);

    await list([model({ id: 'c' })], 'several');

    await vi.waitFor(() => expect(tiles(page())).toHaveLength(1));
  });

  it('records a model that was opened by the picture of a large match', async () => {
    const { page, list, http } = await open('/?q=sleeve');

    await list([model({ id: 'a' })], 'one');
    await vi.waitFor(() => expect(tiles(page()).length).toBeGreaterThan(0));

    page().querySelector<HTMLElement>('[data-opens-model="a"]')!.click();

    http.expectOne('/api/v1/library/models/a/opened');
  });

  it('claims no count while an estimate filter is on, and offers to take it off', async () => {
    const { answer, list, button, page } = await open('/?q=bracket&colour=Black&estimate=none');

    await list([], 'none');
    await answer('/api/v1/library/near-misses', {
      ...nothing,
      without_filters: [{ filter: 'colours', value: null, models: 2 }],
      without_any_filter: 2,
    });
    await answer('/api/v1/library/choices', {
      colours: [{ value: 'Black', label: 'Black', count: 0 }],
    });
    await vi.waitFor(() => expect(button('Remove the estimate filter')).toBeDefined());

    expect(page().textContent).not.toContain('2 models');
    expect(button('Remove “Black”')).toBeUndefined();
    expect(button('Remove all filters')).toBeDefined();
  });

  it('offers a way out when the estimate filter is the only one', async () => {
    const { answer, list, button } = await open('/?q=bracket&estimate=none');

    await list([], 'none');
    await answer('/api/v1/library/near-misses', nothing);
    await answer('/api/v1/library/choices', {});
    await vi.waitFor(() => expect(button('Remove the estimate filter')).toBeDefined());

    button('Remove the estimate filter')!.click();

    const request = await list([model()], 'several');

    expect(request.params.has('estimates')).toBe(false);
  });

  it('looks for near misses as typed after “Search for … anyway”', async () => {
    const { list, button, http } = await open('/?q=ethernt');
    const corrected = [{ typed: 'ethernt', used: 'ethernet' }];
    const nearRequests = () => http.match((sent) => sent.url === '/api/v1/library/near-misses');

    await list([model()], 'several', corrected);
    await vi.waitFor(() => expect(button('Search for “ethernt” anyway')).toBeDefined());

    button('Search for “ethernt” anyway')!.click();
    await list([], 'none');

    const request = await vi.waitFor(() => {
      const found = nearRequests().at(-1);

      expect(found).toBeDefined();

      return found!;
    });

    expect(request.request.params.get('exact')).toBe('true');
  });

  async function acceptSuggestedTag(beforeClick?: (control: HTMLButtonElement) => void) {
    const view = await open('/?q=bracket&colour=Black', signal(false), true);
    const { answer, list, button, http } = view;

    await list([], 'none');
    await answer('/api/v1/library/near-misses', {
      ...nothing,
      suggested_tags: [
        {
          proposal_id: 'p1',
          model_id: 'a',
          model_name: 'NAS drive rail',
          is_demo: false,
          is_sample: false,
          origin: 'ai',
          tag: 'bracket',
        },
      ],
    });
    await answer('/api/v1/library/choices', {});
    await vi.waitFor(() => expect(button('Accept tag')).toBeDefined());

    const accept = button('Accept tag')!;

    if (beforeClick) {
      document.body.append(view.harness.fixture.nativeElement);
      beforeClick(accept);
    }
    accept.click();

    const undo = async () => {
      const toasts = TestBed.inject(ToastQueue);
      const action = await vi.waitFor(() => {
        const found = toasts.current()?.action;

        expect(found).toBeDefined();

        return found!;
      });

      action.run();
      http.expectOne('/api/v1/library/undo/event-1').flush({ id: 'a' });
    };
    const decide = () =>
      http
        .expectOne('/api/v1/library/tag-proposals/p1/decision')
        .flush({ id: 'a', event_id: 'event-1' });

    return { ...view, decide, undo };
  }

  it('keeps focus in the results after returning to Accept tag during the save', async () => {
    const view = await acceptSuggestedTag((accept) => accept.focus());
    const { button, decide, list, page } = view;
    const accept = button('Accept tag')!;

    expect(document.activeElement).toBe(accept);
    button('Clear search')!.focus();
    accept.focus();
    decide();
    await vi.waitFor(() => expect(TestBed.inject(Router).url).toBe('/?q=bracket'));
    await list([model({ id: 'a' })], 'several');

    await vi.waitFor(() => {
      expect(button('Accept tag')).toBeUndefined();
      expect(document.activeElement).toBe(page().querySelector('[data-page-title]'));
    });
  });

  it('keeps focus after returning to Put back between the reply and the refreshed results', async () => {
    const { answer, button, harness, list, page } = await open('/?q=bracket');

    await list([], 'none');
    await answer('/api/v1/library/near-misses', {
      ...nothing,
      archived: [{ model_id: 'a', model_name: 'NAS drive rail', is_demo: false }],
    });
    await answer('/api/v1/library/choices', {});
    await vi.waitFor(() => expect(button('Put back')).toBeDefined());

    const restore = button('Put back')!;

    document.body.append(harness.fixture.nativeElement);
    restore.focus();
    restore.click();
    button('Clear search')!.focus();
    await answer('/api/v1/catalogue/archive', {
      changed: 1,
      event_id: null,
      items: [{ id: 'a', name: 'NAS drive rail', state: 'done', problem: null }],
    });
    await vi.waitFor(() =>
      expect(TestBed.inject(ToastQueue).current()?.text).toContain('back in the library'),
    );
    restore.focus();
    expect(document.activeElement).toBe(restore);
    await list([model({ id: 'a' })], 'several');

    await vi.waitFor(() => {
      expect(button('Put back')).toBeUndefined();
      expect(page().contains(document.activeElement)).toBe(true);
    });
  });

  it('brings back the filters when an accepted tag is undone', async () => {
    const { decide, undo } = await acceptSuggestedTag();
    const router = TestBed.inject(Router);

    decide();
    await vi.waitFor(() => expect(router.url).toBe('/?q=bracket'));

    await undo();

    await vi.waitFor(() => expect(router.url).toContain('colour=Black'));
  });

  it('leaves the owner where they went when the tag is undone later', async () => {
    const { decide, undo } = await acceptSuggestedTag();
    const router = TestBed.inject(Router);

    decide();
    await vi.waitFor(() => expect(router.url).toBe('/?q=bracket'));
    await router.navigateByUrl('/models/a');

    await undo();
    await new Promise((resolve) => setTimeout(resolve, 20));

    expect(router.url).toBe('/models/a');
  });
});
