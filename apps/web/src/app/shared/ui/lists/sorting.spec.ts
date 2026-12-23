import { Location } from '@angular/common';
import { provideLocationMocks } from '@angular/common/testing';
import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter, withRouterConfig } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { urlFilters } from '../../../core/data/url-filters';
import { SortState, nextSort, sortAnnouncement, sortFilter, sortRows } from './sorting';

interface Model {
  name: string;
  seconds: number | null;
}

const MODELS: Model[] = [
  { name: 'Hook', seconds: null },
  { name: 'Comb', seconds: 5040 },
  { name: 'Hub', seconds: 11_100 },
  { name: 'Adapter', seconds: 5040 },
];

const sorted = (direction: 'asc' | 'desc') =>
  sortRows(
    MODELS,
    (model) => model.seconds,
    (model) => model.name,
    direction,
  ).map((model) => model.name);

describe('sorting', () => {
  it('keeps unknown last in both directions and equal values by name', () => {
    expect(sorted('asc')).toEqual(['Adapter', 'Comb', 'Hub', 'Hook']);
    expect(sorted('desc')).toEqual(['Hub', 'Adapter', 'Comb', 'Hook']);
  });

  it('starts names A to Z and the rest at the large end, then turns round', () => {
    expect(nextSort(null, 'name', 'name').direction).toBe('asc');
    expect(nextSort(null, 'printed', 'date').direction).toBe('desc');
    expect(nextSort({ key: 'printed', direction: 'desc' }, 'printed', 'date').direction).toBe(
      'asc',
    );
  });

  it('reads out the order', () => {
    expect(sortAnnouncement('Print time', 'duration', 'desc')).toBe(
      'Sorted by print time, longest first',
    );
  });

  it('leaves the default order out of the address', () => {
    const codec = sortFilter(['name', 'time'], { key: 'name', direction: 'asc' });

    expect(codec.write({ key: 'name', direction: 'asc' })).toEqual([]);
    expect(codec.write({ key: 'time', direction: 'desc' })).toEqual(['-time']);
    expect(codec.read(['-time'])).toEqual({ key: 'time', direction: 'desc' });
    expect(codec.read(['nonsense'])).toEqual({ key: 'name', direction: 'asc' });
  });

  it('writes the default while this browser remembers another order', () => {
    const fallback = { key: 'name', direction: 'asc' } as const;
    const saved = { key: 'time', direction: 'desc' } as const;
    const codec = sortFilter(['name', 'time'], fallback, () => saved);

    expect(codec.read([])).toEqual(saved);
    expect(codec.write(fallback)).toEqual(['name']);
  });
});

describe('a remembered sort in the address', () => {
  const byName: SortState = { key: 'name', direction: 'asc' };
  const byTime: SortState = { key: 'time', direction: 'desc' };
  let saved: SortState | null = null;

  @Component({ template: '' })
  class Listing {
    readonly filters = urlFilters({ sort: sortFilter(['name', 'time'], byName, () => saved) });
  }

  it('is undone by Back, also when it is remembered at the click', async () => {
    saved = null;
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

    router.setUpLocationChangeListener();
    expect(filters.values().sort).toEqual(byName);

    saved = byTime;
    await filters.set({ sort: byTime });
    expect(filters.values().sort).toEqual(byTime);

    TestBed.inject(Location).back();
    await vi.waitFor(() => expect(filters.values().sort).toEqual(byName));
  });
});
