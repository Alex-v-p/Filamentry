import { Location } from '@angular/common';
import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { of, throwError } from 'rxjs';

import { ApiProblem } from '../../../core/api/problem';
import { createResource } from '../../../core/data/resource';
import { pageFilter, textFilter, urlFilters } from '../../../core/data/url-filters';
import { LoadContent } from '../feedback/load-slots';
import { LoadState } from '../feedback/load-state';
import { Surfaces } from '../surface';
import {
  TestForm,
  cleanUpPage,
  openPanes,
  setUpSurfaces,
  settle,
} from '../surface/surface-testing';
import { SortState, sortFilter } from './sorting';

/* A list as a screen builds it: filters in the address, a remembered sort, and LoadState. */

const BY_NAME: SortState = { key: 'name', direction: 'asc' };

const BY_TIME: SortState = { key: 'time', direction: 'desc' };

const BROKEN = new ApiProblem({ kind: 'problem', status: 503, code: 'broken', detail: '' });

let remembered: SortState | null = null;

@Component({
  imports: [LoadContent, LoadState],
  template: `
    <app-load-state
      failedTitle="Failed"
      safeText="Safe"
      [resource]="rows"
      (loaded)="filters.rowsLoaded()"
      (stepFailed)="undo()"
    >
      <ng-template appLoadContent let-text>{{ text }}</ng-template>
    </app-load-state>
  `,
})
class Listing {
  isBroken = false;

  readonly loads: string[] = [];

  toasts = 0;

  readonly filters = urlFilters({
    sort: sortFilter(['name', 'time'], BY_NAME, () => remembered),
    q: textFilter(),
    page: pageFilter(),
  });

  readonly rows = createResource<object, string>({
    params: () => this.filters.values(),
    load: () => {
      const { sort, q, page } = this.filters.values();
      const asked = `${sort.key} ${q} ${page}`;

      this.loads.push(asked);

      return this.isBroken ? throwError(() => BROKEN) : of(asked);
    },
    keepPrevious: true,
  });

  sortByTime(): Promise<boolean> {
    // As the lists do: remembered at the click, before the address changes.
    remembered = BY_TIME;

    return this.filters.set({ sort: BY_TIME });
  }

  protected undo(): void {
    this.filters.undoStep();
    this.toasts += 1;
  }
}

async function openList(options: { phone?: boolean } = {}) {
  remembered = null;

  const page = await setUpSurfaces({ ...options, routes: [{ path: 'list', component: Listing }] });
  const harness = await RouterTestingHarness.create();
  const list = await harness.navigateByUrl('/list', Listing);
  const location = TestBed.inject(Location);

  TestBed.inject(Router).setUpLocationChangeListener();
  await settle();

  const back = async () => {
    location.back();
    await settle();
  };

  return { ...page, list, location, back };
}

afterEach(cleanUpPage);

describe('the steps of a list', () => {
  it.each([
    ['filter', { q: 'comb' }, 'name comb 1'],
    ['page', { page: 2 }, 'name  2'],
  ])('gives each entry its own sort back after a %s and a sort', async (_, change, before) => {
    const { list, back } = await openList();

    await list.filters.set(change);
    await settle();
    await list.sortByTime();
    await settle();

    await back();
    expect(list.rows.data()).toBe(before);

    await back();
    expect(list.rows.data()).toBe('name  1');
  });

  it('undoes two changes that fail together at once, with one toast and no load', async () => {
    const { list, location } = await openList();

    list.isBroken = true;
    void list.filters.set({ q: 'comb' });
    await list.sortByTime();
    await settle();

    expect(location.path()).toBe('/list?sort=name');
    expect(list.rows.outdated()).toBe(false);
    expect(list.toasts).toBe(1);
    expect(list.loads.filter((asked) => asked === 'name  1')).toHaveLength(1);
  });

  it('undoes one failed change after the other', async () => {
    const { list, location } = await openList();

    list.isBroken = true;
    await list.filters.set({ q: 'comb' });
    await settle();
    await list.filters.set({ q: 'hook' });
    await settle();

    expect(location.path()).toBe('/list?sort=name');
    expect(list.toasts).toBe(2);
    expect(list.loads).toHaveLength(3);
  });
});

describe('the steps of a list under a sheet on a phone', () => {
  async function openSheet() {
    const page = await openList({ phone: true });

    TestBed.inject(Surfaces).open(TestForm, {
      kind: 'popover',
      title: 'Filters',
      origin: page.opener,
    });
    await settle();

    return page;
  }

  it('makes one step, and the entry below keeps its sort', async () => {
    const { list, back } = await openSheet();

    await list.sortByTime();
    await settle();
    expect(openPanes()).toHaveLength(1);
    expect(list.rows.data()).toBe('time  1');

    await back();
    expect(openPanes()).toHaveLength(0);
    expect(list.rows.data()).toBe('time  1');

    await back();
    expect(list.rows.data()).toBe('name  1');
  });

  it('undoes a failed change and leaves the sheet open', async () => {
    const { list, back, location } = await openSheet();

    list.isBroken = true;
    await list.filters.set({ q: 'comb' });
    await settle();
    await settle();

    expect(location.path()).toBe('/list?sort=name');
    expect(list.rows.outdated()).toBe(false);
    expect(openPanes()).toHaveLength(1);

    await back();
    expect(openPanes()).toHaveLength(0);
    expect(location.path()).toBe('/list?sort=name');
  });
});
