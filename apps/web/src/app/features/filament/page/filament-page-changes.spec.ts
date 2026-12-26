/** What is on screen after the sort, a filter or the search changes, and when that doesn't load. */
import { BreakpointObserver } from '@angular/cdk/layout';
import { Location } from '@angular/common';
import { provideLocationMocks } from '@angular/common/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Component, inputBinding, signal } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import {
  NavigationEnd,
  Router,
  provideRouter,
  withRouterConfig,
  type Params,
} from '@angular/router';
import { of } from 'rxjs';

import { Connection } from '../../../core/shell/connection';
import { Toasts } from '../../../shared/ui/toast';
import type { FilamentList } from '../data/filament-types';
import { FilamentPage } from './filament-page';
import { list, row } from './test-list';

const LIST = '/api/v1/filament';

const THREE = [row('1', 'Black C'), row('2', 'Black B'), row('3', 'Black A')];

const threeSpools = () => list({ items: THREE, total: 3, spools_in_use: 3, matching: 3 });

const only = (changes: Partial<FilamentList>) =>
  list({ total: 1, spools_in_use: 3, matching: 1, ...changes });

@Component({ template: '' })
class Elsewhere {}

describe('the Filament page after a change', () => {
  let fixture: ComponentFixture<FilamentPage>;

  let http: HttpTestingController;

  let router: Router;

  const query = signal<Params>({});

  async function open(answer: FilamentList): Promise<void> {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter(
          [{ path: '**', component: Elsewhere }],
          withRouterConfig({ canceledNavigationResolution: 'computed' }),
        ),
        provideLocationMocks(),
        {
          provide: BreakpointObserver,
          useValue: { observe: () => of({ matches: false, breakpoints: {} }) },
        },
      ],
    });
    http = TestBed.inject(HttpTestingController);
    router = TestBed.inject(Router);

    // The frame's part: the page gets the query of the address.
    query.set({});
    router.events.subscribe((event) => {
      if (event instanceof NavigationEnd) {
        query.set(router.parseUrl(event.urlAfterRedirects).queryParams);
      }
    });
    router.setUpLocationChangeListener();
    await router.navigateByUrl('/filament');

    fixture = TestBed.createComponent(FilamentPage, {
      bindings: [inputBinding('query', query)],
    });
    fixture.detectChanges();
    await answerList(answer);
  }

  async function settle(): Promise<void> {
    await fixture.whenStable();
    fixture.detectChanges();
  }

  /**
   * With a material chosen the page asks twice: the request without it, for the rows that no longer
   * match, gets every spool.
   */
  async function answerList(answer: FilamentList | null): Promise<void> {
    const isMaterialChosen = !!query()['material'];

    for (const request of http.match((one) => one.url === LIST)) {
      if (request.cancelled) {
        continue;
      }

      if (isMaterialChosen && !request.request.params.has('material')) {
        request.flush(threeSpools());
      } else if (answer) {
        request.flush(answer);
      } else {
        request.flush(null, { status: 500, statusText: 'Server error' });
      }
    }

    await settle();
  }

  async function goTo(url: string): Promise<void> {
    await router.navigateByUrl(url);
    await settle();
  }

  const at = (url: string) => vi.waitFor(() => expect(router.url).toBe(url));

  const page = () => fixture.nativeElement as HTMLElement;

  const text = () => page().textContent!.replace(/\s+/g, ' ');

  const labels = () =>
    [...page().querySelectorAll('[data-spool]')].map(
      (one) => one.textContent!.match(/Black [ABC]/)![0],
    );

  const button = (words: string) =>
    [...page().querySelectorAll('button')].find((one) => one.textContent!.includes(words))!;

  it('shows the new order of another sort', async () => {
    await open(threeSpools());

    await goTo('/filament?sort=name');

    expect(labels()).toEqual(['Black C', 'Black B', 'Black A']);

    const byName = [...THREE].reverse();

    await answerList(list({ items: byName, total: 3, spools_in_use: 3, matching: 3 }));

    expect(labels()).toEqual(['Black A', 'Black B', 'Black C']);
  });

  it('drops the rows that a filter leaves out, and brings them back without it', async () => {
    await open(threeSpools());

    await goTo('/filament?material=PETG');
    await answerList(only({ items: [THREE[1]] }));

    expect(labels()).toEqual(['Black B']);

    await goTo('/filament');
    await answerList(threeSpools());

    expect(labels()).toEqual(['Black C', 'Black B', 'Black A']);
  });

  it('says that nothing matches, and only until the cleared list is there', async () => {
    await open(threeSpools());

    await goTo('/filament?q=red');
    await answerList(only({ items: [], total: 0, matching: 0 }));

    expect(labels()).toEqual([]);
    expect(text()).toContain('No spools match');

    await goTo('/filament');

    expect(text()).not.toContain('No spools in use');
  });

  it('goes back to the rows on screen when a step doesn’t load, and tries again', async () => {
    await open(threeSpools());
    const toast = vi.spyOn(TestBed.inject(Toasts), 'error');

    await goTo('/filament?sort=name');
    await answerList(null);

    await at('/filament');
    expect(labels()).toHaveLength(3);

    toast.mock.calls[0][1]!.action!.run();

    await at('/filament?sort=name');
  });

  it('goes forward again when Back doesn’t load', async () => {
    await open(threeSpools());

    await goTo('/filament?material=PETG');
    await answerList(only({ items: [THREE[1]] }));

    TestBed.inject(Location).back();
    await at('/filament');
    await settle();
    await answerList(null);

    await at('/filament?material=PETG');
    expect(labels()).toEqual(['Black B']);
  });

  it('says so when the page opens again at another address and that doesn’t load', async () => {
    await open(threeSpools());
    const toast = vi.spyOn(TestBed.inject(Toasts), 'error');

    fixture.destroy();
    await router.navigateByUrl('/filament?sort=name');
    fixture = TestBed.createComponent(FilamentPage, {
      bindings: [inputBinding('query', query)],
    });
    fixture.detectChanges();
    await answerList(null);

    expect(toast).toHaveBeenCalledOnce();

    toast.mock.calls[0][1]!.action!.run();
    await answerList(list({ items: [THREE[2]], total: 1 }));

    expect(labels()).toEqual(['Black A']);
  });

  it('sorts and searches the loaded rows without a connection', async () => {
    await open(threeSpools());
    const connection = TestBed.inject(Connection);
    const toast = vi.spyOn(TestBed.inject(Toasts), 'error');

    connection.missed();
    connection.missed();
    await goTo('/filament?sort=name');

    expect(labels()).toEqual(['Black A', 'Black B', 'Black C']);

    await goTo('/filament?sort=name&q=b01');

    expect(labels()).toEqual(['Black C']);

    for (const request of http.match((one) => one.url === LIST)) {
      if (!request.cancelled) {
        request.error(new ProgressEvent('error'));
      }
    }

    await settle();

    expect(router.url).toBe('/filament?sort=name&q=b01');
    expect(toast).not.toHaveBeenCalled();
  });

  it('goes back to a search made without a connection when the next step fails', async () => {
    await open(threeSpools());
    const connection = TestBed.inject(Connection);

    connection.missed();
    connection.missed();
    await goTo('/filament?q=b01');
    await answerList(null);

    expect(labels()).toEqual(['Black C']);
    expect(text()).toContain('This was loaded at');

    // The order by when spools were added was never loaded, so the loaded rows can't give it.
    await goTo('/filament?q=b01&sort=added');

    for (const request of http.match((one) => one.url === LIST)) {
      if (!request.cancelled) {
        request.error(new ProgressEvent('error'));
      }
    }

    await settle();

    await at('/filament?q=b01');
    expect(labels()).toEqual(['Black C']);
  });

  it('keeps the rows without a connection, with the buttons that save off', async () => {
    await open(threeSpools());
    const connection = TestBed.inject(Connection);

    connection.missed();
    connection.missed();
    await settle();

    const off = [...page().querySelectorAll('a[aria-disabled="true"]')].map((one) =>
      one.textContent!.trim(),
    );

    expect(labels()).toHaveLength(3);
    expect(off).toEqual(expect.arrayContaining(['Add spool', 'Weigh a spool', 'Print labels']));
  });

  it('leaves the samples out of the counts, and says so under the list', async () => {
    await open(
      list({ choices: { ...list().choices, everything: 1 }, spools_in_use: 1, sample_spools: 7 }),
    );

    expect(text()).toContain('All 1');
    expect(text()).toContain('without 7 sample spools');
  });

  it('shows 24 rows, and the rest after "Show more"', async () => {
    const many = Array.from({ length: 30 }, (_, index) => row(`${index + 1}`, 'Black A'));

    await open(list({ items: many, total: 30, spools_in_use: 30, matching: 30 }));

    expect(labels()).toHaveLength(24);

    button('Show 6 more').click();
    await at('/filament?shown=48');
    await settle();
    await answerList(list({ items: many, total: 30, spools_in_use: 30, matching: 30 }));

    expect(labels()).toHaveLength(30);
  });

  it('shows the used up spools only when asked', async () => {
    const usedUp = {
      spool: { ...THREE[0].spool, id: '9', label: 'Grey A' },
      amount: THREE[0].amount,
      retired_at: '2026-01-04T12:00:00Z',
    };

    await open(list({ used_up_count: 1 }));

    expect(text()).not.toContain('Grey A');

    button('Show 1 used up').click();
    await at('/filament?usedup=1');
    await settle();
    await answerList(list({ used_up_count: 1, used_up: [usedUp as never] }));

    expect(text()).toContain('Grey A');
  });

  it('puts "Show more" before the used up spools, which follow the whole list', async () => {
    const many = Array.from({ length: 30 }, (_, index) => row(`${index + 1}`, 'Black A'));
    const usedUp = {
      spool: { ...THREE[0].spool, id: 'used', label: 'Grey A', code: 'G-01' },
      amount: THREE[0].amount,
      retired_at: '2026-01-04T12:00:00Z',
    };
    const answer = list({
      items: many,
      total: 30,
      spools_in_use: 30,
      matching: 30,
      used_up_count: 1,
      used_up: [usedUp as never],
    });

    await open(answer);
    await goTo('/filament?usedup=1');
    await answerList(answer);

    const shown = text();

    expect(shown.indexOf('Show 6 more')).toBeLessThan(shown.indexOf('Grey A G-01'));
  });
});
