import { BreakpointObserver } from '@angular/cdk/layout';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Component, inputBinding, signal } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { Router, provideRouter, type Params } from '@angular/router';
import { of } from 'rxjs';

import { Connection } from '../../../core/shell/connection';
import { Toasts } from '../../../shared/ui/toast';
import { FilamentStore } from '../data/filament-store';
import type { FilamentList } from '../data/filament-types';
import { FilamentPage } from './filament-page';
import { list, row } from './test-list';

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

  function loseConnection(): void {
    const connection = TestBed.inject(Connection);

    connection.missed();
    connection.missed();
    fixture.detectChanges();
  }

  async function missRequests(): Promise<void> {
    for (const request of http.match((one) => one.url === LIST)) {
      request.error(new ProgressEvent('error'));
    }

    await fixture.whenStable();
    fixture.detectChanges();
  }

  const press = (label: string) =>
    [...document.querySelectorAll('button')]
      .find((button) => button.textContent!.trim().startsWith(label))!
      .click();

  const withMaterials = { ...list().choices, materials: [{ value: 'PETG', count: 2 }] };

  it.each([true, false])(
    'puts the held-spool warning and actions before the list (phone %s)',
    async (phone) => {
      await open(
        phone,
        list({
          in_the_way: [
            {
              attempt_id: 'clip',
              name: 'Test clip',
              phase: 'ended',
              spools: [row('1', 'Black A').spool],
              may_use: [],
              has_unknown_spool: false,
              unknown_slot: null,
            },
          ],
        }),
      );

      const note = page().querySelector('.note.warn')!;
      expect(note.classList.contains('mb-4')).toBe(true);
      expect(note.textContent).toContain('Some spools can’t be used for new plates yet');
      expect(note.textContent).toContain('Black A');
      expect(note.compareDocumentPosition(page().querySelector('app-spool-list')!)).toBe(
        Node.DOCUMENT_POSITION_FOLLOWING,
      );
      const [weigh, confirm] = note.querySelectorAll('a');
      expect(weigh.textContent.trim()).toBe('Weigh');
      expect(confirm.textContent.trim()).toBe('Confirm print');
      expect(confirm.getAttribute('href')).toBe('/printer/confirm/clip');

      loseConnection();
      expect(note.querySelector('a')).toBeNull();
    },
  );

  it.each([false, true])(
    'offers Enter grams for a confirmed print with unknown use (also has an ended print: %s)',
    async (hasEnded) => {
      const held = {
        attempt_id: 'needs-grams',
        name: 'Test clip',
        phase: 'grams_unknown',
        spools: [row('1', 'Black A').spool],
        may_use: [],
        has_unknown_spool: false,
        unknown_slot: null,
      };
      const ended = { ...held, attempt_id: 'needs-confirming', phase: 'ended' };

      await open(false, list({ in_the_way: hasEnded ? [held, ended] : [held] }));

      const note = page().querySelector('.note.warn')!;
      const action = (label: string) =>
        [...note.querySelectorAll('a')].find((link) => link.textContent.trim() === label);

      expect([...note.querySelectorAll('a')].map((link) => link.textContent.trim())).toEqual(
        hasEnded ? ['Weigh', 'Confirm print', 'Enter grams'] : ['Weigh', 'Enter grams'],
      );
      expect(action('Enter grams')?.getAttribute('href')).toBe('/printer/confirm/needs-grams');
      if (hasEnded) {
        expect(action('Confirm print')?.getAttribute('href')).toBe(
          '/printer/confirm/needs-confirming',
        );
      } else {
        expect(action('Confirm print')).toBeUndefined();
      }
    },
  );

  it('gives only the number of spools once the server can’t be reached', async () => {
    await open(false, list());
    query.set({ material: 'PETG', colour: 'Black' });
    fixture.detectChanges();
    await answerList(
      list({
        free_total: {
          material: 'PETG',
          colour_name: 'Black',
          free_g: '384',
          most_on_one_g: '192',
          is_about: false,
          not_counted: [],
        },
      }),
    );

    expect(text()).toContain('384 g free together');

    loseConnection();

    expect(text()).toContain('2 of 2 spools.');
    expect(text()).not.toContain('free together');
  });

  it('filters the loaded rows for a chip that is pressed without a connection', async () => {
    const items = [row('1', 'Black A'), row('2', 'Black B', { needs_weighing: true })];

    await open(false, list({ items, choices: withMaterials }));

    const error = vi.spyOn(TestBed.inject(Toasts), 'error');

    loseConnection();
    query.set({ needs: '1' });
    fixture.detectChanges();
    await missRequests();

    expect(rows()).toHaveLength(1);
    expect(rows()[0]).toContain('Black B');
    expect(error).not.toHaveBeenCalled();
  });

  it('offers the filters of the loaded rows without a connection', async () => {
    await open(false, list({ spools_in_use: 10, choices: withMaterials }));
    loseConnection();
    press('Filter');
    await fixture.whenStable();
    await missRequests();

    expect(document.body.textContent).toContain('PETG 2');
    expect(document.body.textContent).toContain('Show 2 spools');
  });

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

  describe('hands the focus on', () => {
    const button = (label: string) =>
      [...page().querySelectorAll('button')].find((one) => one.textContent!.trim() === label)!;

    async function pressFocused(label: string): Promise<void> {
      button(label).focus();
      button(label).click();
      fixture.detectChanges();
      await fixture.whenStable();
    }

    it.each([false, true])('to the bar after "Select", and back (phone: %s)', async (isPhone) => {
      await open(isPhone, list());
      await pressFocused('Select');

      expect(document.activeElement).toBe(page().querySelector('[data-selected-bar]'));

      await pressFocused('Cancel');

      expect(document.activeElement).toBe(button('Select'));
    });

    it('from a tick box that Escape takes away', async () => {
      await open(false, list());
      await pressFocused('Select');
      page().querySelector<HTMLElement>('tbody input[type=checkbox]')!.focus();
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
      fixture.detectChanges();
      await fixture.whenStable();

      expect(document.activeElement).toBe(button('Select'));
    });

    it('from a filter to the next one, and from "Clear all" to the title of the list', async () => {
      await open(false, list({ spools_in_use: 10 }));
      query.set({ material: 'PETG', colour: 'Black' });
      fixture.detectChanges();
      await answerList(list({ spools_in_use: 10 }));

      const [first, second] = page().querySelectorAll<HTMLElement>('[aria-label^="Remove filter"]');

      // The address isn't tied to this page here, so the test takes the filter off itself.
      first.focus();
      first.click();
      query.set({ colour: 'Black' });
      fixture.detectChanges();
      await fixture.whenStable();

      expect(document.activeElement).toBe(second);

      button('Clear all').focus();
      button('Clear all').click();
      query.set({});
      fixture.detectChanges();
      await fixture.whenStable();

      expect(document.activeElement?.textContent).toBe('All spools');
    });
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
    const reserved = row('1', 'Black A', {
      cannot_be_used_up: { obstacle: 'open_reservations', reserved_g: '174', plates: ['Plate 06'] },
    });

    await open(false, list({ items: [reserved] }));
    [...page().querySelectorAll('button')]
      .find((button) => button.textContent!.trim() === 'Select')!
      .click();
    fixture.detectChanges();
    page().querySelector<HTMLInputElement>('tbody input')!.click();
    fixture.detectChanges();

    expect(text()).toContain('mark Black A as used up');
  });

  it('stays out of "Select" when the text in the search field is selected', async () => {
    await open(false, list());
    const search = page().querySelector<HTMLInputElement>('input[aria-label]')!;

    // What the browser sends for Ctrl+A or a double-click.
    search.dispatchEvent(new Event('select', { bubbles: true }));
    fixture.detectChanges();

    expect(page().querySelector('tbody input')).toBeNull();
    expect(page().querySelector('input[aria-label]')).not.toBeNull();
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
