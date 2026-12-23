import { Location } from '@angular/common';
import { provideLocationMocks } from '@angular/common/testing';
import { Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter, withRouterConfig } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { Subject, throwError } from 'rxjs';

import { ApiProblem } from '../api/problem';
import { Page, createListResource } from './list-resource';
import { createResource } from './resource';
import { createSaveState } from './save-state';
import { SessionCache } from './session-cache';
import { flagFilter, pageFilter, textFilter, urlFilters } from './url-filters';

function problem(status: number, code: string, context: Record<string, unknown> = {}) {
  return new ApiProblem({ kind: 'problem', status, code, detail: code, context });
}

function setup() {
  const id = signal<string | undefined>('a');
  const calls: { id: string; answer: Subject<string> }[] = [];
  const resource = TestBed.runInInjectionContext(() =>
    createResource<string, string>({
      params: id,
      load: (value) => {
        const answer = new Subject<string>();

        calls.push({ id: value, answer });
        return answer;
      },
      isEmpty: (value) => value === '',
    }),
  );

  TestBed.tick();

  const answer = (text: string) => calls.at(-1)!.answer.next(text);
  const fail = (status = 500) => calls.at(-1)!.answer.error(problem(status, 'broken'));
  const show = (value: string) => {
    id.set(value);
    TestBed.tick();
  };

  return { resource, calls, answer, fail, show };
}

describe('createResource', () => {
  it('keeps loading, empty, failed and ready apart', () => {
    const { resource, answer, fail } = setup();

    expect(resource.status()).toBe('loading');

    fail();
    expect(resource.status()).toBe('failed');

    resource.reload();
    answer('');
    expect(resource.status()).toBe('empty');
    expect(resource.problem()).toBeNull();
  });

  it('keeps the last data and its age when a refresh fails', () => {
    vi.useFakeTimers();

    const { resource, answer, fail } = setup();

    answer('model a');
    resource.reload();
    expect(resource.refreshing()).toBe(true);

    fail();
    vi.advanceTimersByTime(90_000);

    expect(resource.status()).toBe('ready');
    expect(resource.data()).toBe('model a');
    expect(resource.refreshFailed()).toBe(true);
    expect(resource.ageSeconds()).toBe(90);

    vi.useRealTimers();
  });

  it('drops data of something that no longer exists', () => {
    const { resource, answer, fail } = setup();

    answer('model a');
    resource.reload();
    fail(404);

    expect(resource.status()).toBe('failed');
  });

  it('cancels an outdated request and never shows one item as another', () => {
    const { resource, calls, answer, show } = setup();

    answer('model a');
    show('b');
    expect(resource.data()).toBeUndefined();

    const second = calls.at(-1)!.answer;

    show('c');

    expect(second.observed).toBe(false);
  });

  it('forgets everything on sign-out', () => {
    const { resource, answer } = setup();

    answer('model a');
    TestBed.inject(SessionCache).clear();

    expect(resource.data()).toBeUndefined();
    expect(resource.status()).toBe('idle');

    TestBed.inject(SessionCache).restore();
    TestBed.tick();

    expect(resource.status()).toBe('loading');
  });

  it('takes the answer of a save only for what was saved', () => {
    const { resource, answer, show } = setup();

    answer('model a');

    const storeA = resource.setter();

    storeA('model a, saved');
    expect(resource.data()).toBe('model a, saved');

    show('b');
    storeA('model a, late');

    expect(resource.data()).toBeUndefined();
    expect(resource.status()).toBe('loading');
  });
});

describe('createListResource', () => {
  it('pages, keeps the old page while the next loads and knows an empty list', () => {
    const page = signal(1);
    const answers: Subject<Page<number>>[] = [];
    const requests: number[] = [];
    const list = TestBed.runInInjectionContext(() =>
      createListResource<string, number>({
        params: () => '',
        page,
        pageSize: 2,
        load: (_, { offset }) => {
          requests.push(offset);
          answers.push(new Subject());
          return answers.at(-1)!;
        },
      }),
    );

    TestBed.tick();
    expect(list.total()).toBeNull();

    answers[0].next({ items: [1, 2], total: 3, limit: 2, offset: 0 });
    expect(list.pageCount()).toBe(2);
    expect(list.hasNextPage()).toBe(true);

    page.set(2);
    TestBed.tick();
    expect(requests).toEqual([0, 2]);
    expect(list.items()).toEqual([1, 2]);
    expect(list.outdated()).toBe(true);

    answers[1].next({ items: [], total: 2, limit: 2, offset: 2 });
    expect(list.beyondEnd()).toBe(true);

    list.reload();
    answers[2].next({ items: [], total: 0, limit: 2, offset: 2 });
    expect(list.status()).toBe('empty');
  });
});

describe('a list whose other page fails', () => {
  it('keeps the old rows, and going back to them loads nothing', () => {
    const page = signal(1);
    const answers: Subject<Page<number>>[] = [];
    const list = TestBed.runInInjectionContext(() =>
      createListResource<string, number>({
        params: () => '',
        page,
        pageSize: 2,
        load: () => {
          answers.push(new Subject());
          return answers.at(-1)!;
        },
      }),
    );

    TestBed.tick();
    answers[0].next({ items: [1, 2], total: 3, limit: 2, offset: 0 });
    page.set(2);
    TestBed.tick();
    answers[1].error(problem(500, 'broken'));

    expect(list.items()).toEqual([1, 2]);
    expect(list.outdated()).toBe(true);

    page.set(1);
    TestBed.tick();

    expect(answers).toHaveLength(2);
    expect(list.problem()).toBeNull();
    expect(list.outdated()).toBe(false);
  });
});

describe('urlFilters', () => {
  @Component({ template: '' })
  class Listing {
    readonly filters = urlFilters({ q: textFilter(), proven: flagFilter(), page: pageFilter() });
  }

  async function setupWithHistory() {
    TestBed.configureTestingModule({
      providers: [
        provideRouter(
          [{ path: 'list', component: Listing }],
          withRouterConfig({ canceledNavigationResolution: 'computed' }),
        ),
        provideLocationMocks(),
      ],
    });

    const harness = await RouterTestingHarness.create();
    const { filters } = await harness.navigateByUrl('/list', Listing);
    const router = TestBed.inject(Router);
    const location = TestBed.inject(Location);
    const at = (url: string) => vi.waitFor(() => expect(router.url).toBe(url));

    router.setUpLocationChangeListener();

    return { filters, location, at };
  }

  it('undoes a failed step by going back, and tries it again', async () => {
    const { filters, at } = await setupWithHistory();

    await filters.set({ page: 2 });

    const retry = filters.undoStep()!;

    await at('/list');
    retry();
    await at('/list?page=2');
  });

  it('goes forward again when the failed step was Back', async () => {
    const { filters, location, at } = await setupWithHistory();

    await filters.set({ page: 2 });
    location.back();
    await at('/list');

    filters.undoStep();
    await at('/list?page=2');
  });

  it('goes on back when the entry an undo lands on fails too', async () => {
    const { filters, at } = await setupWithHistory();

    // Two changes while the server is down: the first never loaded.
    await filters.set({ q: 'comb' });
    await filters.set({ q: 'hook' });

    filters.undoStep();
    await at('/list?q=comb');

    const retry = filters.undoStep()!;

    await at('/list');
    retry();
    await at('/list?q=hook');
  });

  it('goes on forward when both failed steps were Back', async () => {
    const { filters, location, at } = await setupWithHistory();

    await filters.set({ page: 2 });
    await filters.set({ page: 3 });
    location.back();
    await at('/list?page=2');
    location.back();
    await at('/list');

    filters.undoStep();
    await at('/list?page=2');

    const retry = filters.undoStep()!;

    await at('/list?page=3');
    retry();
    await at('/list');
  });

  it('writes without a step, which leaves nothing to undo', async () => {
    const { filters, location, at } = await setupWithHistory();

    await filters.set({ q: 'sleeve' });
    await filters.replace({ proven: true });

    expect(filters.undoStep()).toBeNull();

    location.back();
    await at('/list');
  });

  it('forgets a change that was refused', async () => {
    let allow = true;

    TestBed.configureTestingModule({
      providers: [
        provideRouter([
          {
            path: 'list',
            component: Listing,
            canActivate: [() => allow],
            runGuardsAndResolvers: 'always',
          },
        ]),
      ],
    });

    const harness = await RouterTestingHarness.create();
    const { filters } = await harness.navigateByUrl('/list', Listing);

    allow = false;
    expect(await filters.set({ q: 'refused' })).toBe(false);

    allow = true;
    await filters.set({ proven: true });

    expect(TestBed.inject(Router).url).toBe('/list?proven=true');
  });

  it('makes every change a step that Back undoes', async () => {
    TestBed.configureTestingModule({
      providers: [provideRouter([{ path: 'list', component: Listing }]), provideLocationMocks()],
    });

    const harness = await RouterTestingHarness.create();
    const { filters } = await harness.navigateByUrl('/list', Listing);

    TestBed.inject(Router).setUpLocationChangeListener();
    await filters.set({ q: 'sleeve' });
    await filters.set({ proven: true });

    TestBed.inject(Location).back();
    await vi.waitFor(() => expect(filters.values().proven).toBe(false));
    expect(filters.values().q).toBe('sleeve');
  });

  it('reads the URL, resets the page on a new filter and drops defaults', async () => {
    TestBed.configureTestingModule({
      providers: [provideRouter([{ path: 'list', component: Listing }])],
    });

    const harness = await RouterTestingHarness.create();
    const { filters } = await harness.navigateByUrl('/list?q=sleeve&page=3', Listing);

    expect(filters.values()).toEqual({ q: 'sleeve', proven: false, page: 3 });
    expect(filters.isFiltered()).toBe(true);

    // Two changes in a row, before the first navigation finished.
    void filters.set({ q: 'rail' });
    await filters.set({ proven: true });

    expect(TestBed.inject(Router).url).toBe('/list?q=rail&proven=true');

    await filters.clear();

    expect(TestBed.inject(Router).url).toBe('/list');
    expect(filters.isFiltered()).toBe(false);
  });
});

describe('createSaveState', () => {
  it('exposes a stale edit as its own state with the current version', async () => {
    const state = createSaveState();

    await state.save(throwError(() => problem(409, 'changed_elsewhere', { current_version: 4 })));

    expect(state.status()).toBe('changed_elsewhere');
    expect(state.currentVersion()).toBe(4);

    await state.save(throwError(() => problem(409, 'conflict')));

    expect(state.status()).toBe('failed');
  });

  it('ignores a second tap while saving', async () => {
    const state = createSaveState();
    const request = new Subject<string>();
    const first = state.save(request);
    const second = state.save(request);

    request.next('saved');
    request.complete();

    expect(await second).toBeUndefined();
    expect(await first).toBe('saved');
  });
});
