import { Location } from '@angular/common';
import { provideLocationMocks } from '@angular/common/testing';
import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { NavigationEnd, Router, provideRouter, withRouterConfig } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import {
  flagFilter,
  oneFlag,
  pageFilter,
  shownFilter,
  textFilter,
  urlFilters,
} from './url-filters';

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

    /** Every address that the list was at. */
    const visited: string[] = [];

    router.setUpLocationChangeListener();
    router.events.subscribe((event) => {
      if (event instanceof NavigationEnd) {
        visited.push(event.urlAfterRedirects);
      }
    });

    return { filters, location, visited, at };
  }

  it('undoes a failed step by going back, and tries it again', async () => {
    const { filters, at } = await setupWithHistory();

    filters.rowsLoaded();
    await filters.set({ page: 2 });

    const retry = filters.undoStep()!;

    await at('/list');
    retry();
    await at('/list?page=2');
  });

  it('goes forward again when the failed step was Back', async () => {
    const { filters, location, at } = await setupWithHistory();

    await filters.set({ page: 2 });
    filters.rowsLoaded();
    location.back();
    await at('/list');

    const retry = filters.undoStep()!;

    await at('/list?page=2');
    retry();
    await at('/list');
  });

  it('jumps over an entry that never loaded, in one move', async () => {
    const { filters, visited, at } = await setupWithHistory();

    filters.rowsLoaded();
    await filters.set({ q: 'comb' });
    await filters.set({ q: 'hook' });
    visited.length = 0;

    const retry = filters.undoStep()!;

    await at('/list');
    expect(visited).toEqual(['/list']);

    retry();
    await at('/list?q=hook');
  });

  it('finds the rows after a quick Back between two failed changes', async () => {
    const { filters, location, visited, at } = await setupWithHistory();

    filters.rowsLoaded();
    await filters.set({ q: 'comb' });
    await filters.set({ q: 'hook' });
    location.back();
    await at('/list?q=comb');
    visited.length = 0;

    filters.undoStep();
    await at('/list');
    expect(visited).toEqual(['/list']);
  });

  it('shows the address of the rows when a newer step took the place of their entry', async () => {
    const { filters, location, at } = await setupWithHistory();

    await filters.set({ page: 2 });
    filters.rowsLoaded();
    location.back();
    await at('/list');
    await filters.set({ q: 'comb' });

    const retry = filters.undoStep()!;

    await at('/list?page=2');
    retry();
    await at('/list?q=comb');
  });

  it('has nothing to undo before any rows were loaded', async () => {
    const { filters } = await setupWithHistory();

    await filters.set({ page: 2 });

    expect(filters.undoStep()).toBeNull();
  });

  it('writes without a step, which leaves nothing to undo', async () => {
    const { filters, location, at } = await setupWithHistory();

    await filters.set({ q: 'sleeve' });
    filters.rowsLoaded();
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

describe('urlFilters of a list that grows', () => {
  @Component({ template: '' })
  class Grid {
    readonly filters = urlFilters({ proven: oneFlag(), shown: shownFilter(24) });
  }

  async function setup(url: string) {
    TestBed.configureTestingModule({
      providers: [provideRouter([{ path: 'grid', component: Grid }]), provideLocationMocks()],
    });

    const harness = await RouterTestingHarness.create();
    const { filters } = await harness.navigateByUrl(url, Grid);

    return { filters, router: TestBed.inject(Router) };
  }

  it('starts again from the first rows after a step, not after showing more', async () => {
    const { filters, router } = await setup('/grid?shown=48');

    await filters.set({ proven: true });

    expect(router.url).toBe('/grid?proven=1');
  });

  it('takes names and values that say nothing out of the address', async () => {
    const { filters, router } = await setup('/grid?proven=yes&shown=30&colour=red');

    await filters.tidy();

    expect(router.url).toBe('/grid?shown=48');
  });
});
