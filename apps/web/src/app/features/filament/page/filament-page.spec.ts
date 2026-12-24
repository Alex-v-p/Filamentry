import { BreakpointObserver } from '@angular/cdk/layout';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Component, inputBinding, signal } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { Router, provideRouter, type Params } from '@angular/router';
import { of } from 'rxjs';

import { FilamentStore } from '../data/filament-store';
import type { FilamentList } from '../data/filament-types';
import { amount, weighing } from '../text/test-amounts';
import { FilamentPage } from './filament-page';

const LIST = '/api/v1/filament';

/** The two forms: from 900 px a table, below it rows that open the spool. */
const WIDTHS = [
  { width: 320, isPhone: true },
  { width: 375, isPhone: true },
  { width: 768, isPhone: true },
  { width: 900, isPhone: false },
  { width: 1280, isPhone: false },
  { width: 1440, isPhone: false },
];

function row(id: string, label: string, changes: object = {}) {
  return {
    spool: {
      id,
      code: `B-0${id}`,
      label,
      material: 'PETG',
      colour_name: 'Black',
      colour_hex: '#111111',
      is_demo: false,
    },
    brand: null,
    amount: amount(),
    reserved_plates: 0,
    last_weighing: weighing(),
    needs_weighing: false,
    why_not_free: null,
    is_before_running_print: false,
    slot: null,
    ...changes,
  };
}

function list(changes: object = {}): FilamentList {
  const items = [row('1', 'Black A'), row('2', 'Black B')];

  return {
    items,
    total: items.length,
    spools_in_use: items.length,
    matching: items.length,
    matching_samples: 0,
    counts_own_only: true,
    sample_spools: 0,
    choices: { everything: 2, materials: [], colours: [], needs_weighing: 0, loaded: 0 },
    free_total: null,
    in_the_way: [],
    used_up_count: 0,
    used_up: [],
    ...changes,
  } as FilamentList;
}

@Component({ template: '' })
class Elsewhere {}

describe('the Filament page', () => {
  let fixture: ComponentFixture<FilamentPage>;

  let http: HttpTestingController;

  const query = signal<Params>({});

  /** Without an answer the server says that something went wrong. */
  async function open(isPhone: boolean, answer: FilamentList | null): Promise<void> {
    query.set({});
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([{ path: '**', component: Elsewhere }]),
        {
          provide: BreakpointObserver,
          useValue: { observe: () => of({ matches: isPhone, breakpoints: {} }) },
        },
      ],
    });
    http = TestBed.inject(HttpTestingController);
    fixture = TestBed.createComponent(FilamentPage, {
      bindings: [inputBinding('query', query)],
    });
    fixture.detectChanges();
    await answerList(answer);
  }

  async function answerList(answer: FilamentList | null): Promise<void> {
    for (const request of http.match((one) => one.url === LIST)) {
      if (answer) {
        request.flush(answer);
      } else {
        request.flush(null, { status: 500, statusText: 'Server error' });
      }
    }

    await fixture.whenStable();
    fixture.detectChanges();
  }

  const page = () => fixture.nativeElement as HTMLElement;

  const text = () => page().textContent!.replace(/\s+/g, ' ');

  const rows = () => [...page().querySelectorAll('[data-spool]')].map((one) => one.textContent);

  it.each(WIDTHS)('lists the spools at $width px', async ({ isPhone }) => {
    await open(isPhone, list());

    expect(rows()).toHaveLength(2);
    expect(!!page().querySelector('table')).toBe(!isPhone);
  });

  it('offers only the first spool when nothing was ever added', async () => {
    await open(false, list({ items: [], total: 0, spools_in_use: 0, matching: 0 }));

    expect(text()).toContain('Add your first spool');
    expect(text()).not.toContain('Weigh a spool');
  });

  it('keeps the page and says so when every spool is used up', async () => {
    await open(false, list({ items: [], total: 0, spools_in_use: 0, used_up_count: 3 }));

    expect(text()).toContain('No spools in use');
    expect(text()).toContain('Show 3 used up spools');
  });

  it('shows chips up to 9 spools and "Filter" from 10', async () => {
    await open(false, list({ spools_in_use: 9 }));

    expect(text()).toContain('All 2');
    expect(text()).not.toContain('Filter');

    query.set({ sort: 'name' });
    fixture.detectChanges();
    await answerList(list({ spools_in_use: 10 }));

    expect(text()).toContain('Filter');
    expect(text()).not.toContain('All 2');
  });

  it('keeps the order on screen when a refresh sorts otherwise', async () => {
    await open(false, list());
    const reversed = list({ items: [row('2', 'Black B'), row('1', 'Black A')] });

    TestBed.inject(FilamentStore).reload();
    fixture.detectChanges();
    await answerList(reversed);

    expect(rows()[0]).toContain('Black A');
  });

  it('writes a chosen filter to the address', async () => {
    await open(false, list({ choices: { ...list().choices, needs_weighing: 1 } }));
    const navigate = vi.spyOn(TestBed.inject(Router), 'navigate');

    [...page().querySelectorAll('button')]
      .find((button) => button.textContent!.includes('Needs weighing'))!
      .click();

    expect(navigate).toHaveBeenCalledWith(['/filament'], { queryParams: { needs: '1' } });
  });

  it('says why reserved spools can’t be marked as used up', async () => {
    const reserved = row('1', 'Black A', { amount: amount({ reserved_g: '174' }) });

    await open(false, list({ items: [reserved] }));
    [...page().querySelectorAll('button')]
      .find((button) => button.textContent!.trim() === 'Select')!
      .click();
    fixture.detectChanges();
    page().querySelector<HTMLInputElement>('tbody input')!.click();
    fixture.detectChanges();

    expect(text()).toContain('Black A is reserved for your plan');
  });

  it('opens the only spool that Enter finds', async () => {
    await open(false, list());
    const navigate = vi.spyOn(TestBed.inject(Router), 'navigateByUrl');
    const search = page().querySelector<HTMLInputElement>('input[aria-label]')!;

    search.value = 'b05';
    search.dispatchEvent(new Event('input'));
    search.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    // The address changes, as the router would tell the page.
    await new Promise((resolve) => setTimeout(resolve, 5));
    query.set({ q: 'b05' });
    fixture.detectChanges();
    await answerList(list({ items: [row('2', 'Black B')], total: 1, matching: 1 }));

    expect(navigate).toHaveBeenCalledWith('/filament/spools/2');
  });

  it('says that the spools didn’t load, and tries again', async () => {
    await open(false, null);

    expect(text()).toContain('Your spools didn’t load');

    [...page().querySelectorAll('button')]
      .find((button) => button.textContent!.includes('Try again'))!
      .click();

    expect(http.match((one) => one.url === LIST)).toHaveLength(1);
  });
});
