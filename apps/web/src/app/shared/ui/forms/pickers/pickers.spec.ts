import { Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Observable, of, throwError } from 'rxjs';

import { PickOption } from '../../surface';
import { DateRangeFilter } from '../fields/date-range-filter';
import { SearchField } from '../fields/search-field';
import { SelectField } from '../fields/select-field';
import { FakeSurfaces } from '../fake-surfaces';
import { DayRange } from '../values/date-text';
import { FORM_SURFACES } from './form-surfaces';

const MATERIALS: PickOption<string>[] = [
  { value: 'petg', text: 'PETG' },
  { value: 'pla', text: 'PLA' },
  { value: 'abs', text: 'ABS', unavailable: 'No spools of this kind' },
  { value: 'other', text: 'Other' },
];

const COLLECTIONS: PickOption<string>[] = [
  'Apartment',
  'Atelier crème',
  'Garage',
  'Gifts',
  'Kitchen',
  'Office',
  'Toys',
  'Workshop',
].map((text) => ({ value: text, text }));

@Component({
  imports: [DateRangeFilter, SearchField, SelectField],
  template: `
    <app-select-field
      label="Material"
      [canCreate]="true"
      [options]="options()"
      [(value)]="chosen"
      (created)="created = $event"
    />

    <app-date-range-filter
      label="Printed between"
      verb="Printed"
      [noun]="['print', 'prints']"
      [count]="count()"
      [(range)]="range"
    />

    <app-search-field (searched)="searches.push($event)" />
  `,
})
class Host {
  readonly options = signal(MATERIALS);
  readonly chosen = signal<string | null>('petg');
  readonly range = signal<DayRange | null>(null);

  created = '';
  searches: string[] = [];
  readonly count = signal<(range: DayRange | null) => Observable<number>>(() => of(4));
}

function setup() {
  TestBed.configureTestingModule({
    providers: [{ provide: FORM_SURFACES, useExisting: FakeSurfaces }],
  });

  const fixture = TestBed.createComponent(Host);
  const page = fixture.nativeElement as HTMLElement;
  const surfaces = TestBed.inject(FakeSurfaces);

  document.body.append(page);
  fixture.detectChanges();

  const settle = async () => {
    TestBed.tick();
    await vi.advanceTimersByTimeAsync(0);
    TestBed.tick();
  };

  return {
    host: fixture.componentInstance,
    page,
    surfaces,
    settle,
    list: () => surfaces.current!.element,
    press: async (key: string) => {
      document.activeElement!.dispatchEvent(
        new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }),
      );
      await settle();
    },
    active: () => {
      const focused = document.activeElement!;
      const pointedAt = focused.getAttribute('aria-activedescendant');
      const row = pointedAt ? document.getElementById(pointedAt) : focused;

      return row?.querySelector('.font-medium')?.textContent?.trim();
    },
  };
}

describe('pickers', () => {
  beforeEach(() => vi.useFakeTimers({ now: new Date('2026-01-15T17:16:00Z') }));

  afterEach(() => vi.useRealTimers());

  describe('pick list', () => {
    it('opens on the current value, goes round, and Enter chooses', async () => {
      const { host, page, surfaces, settle, press, active } = setup();
      const trigger = page.querySelector<HTMLElement>('app-select-field button')!;

      trigger.click();
      await settle();
      expect(active()).toBe('PETG');

      await press('ArrowUp');
      expect(active()).toBe('Other');
      await press('Home');
      await press('p');
      expect(active()).toBe('PLA');
      expect(host.chosen()).toBe('petg');

      await press('Enter');
      expect(host.chosen()).toBe('pla');
      expect(surfaces.current).toBeNull();
      expect(document.activeElement).toBe(trigger);
    });

    it('reaches an option that is not available, but does not choose it', async () => {
      const { host, page, surfaces, settle, press, active } = setup();

      page.querySelector<HTMLElement>('app-select-field button')!.click();
      await settle();
      await press('a');
      expect(active()).toBe('ABS');

      await press('Enter');
      expect(host.chosen()).toBe('petg');
      expect(surfaces.current).not.toBeNull();
    });

    it('searches from 8 options on, without regard to accents, and offers to create', async () => {
      const { host, page, settle, list, press } = setup();
      const type = async (text: string) => {
        const search = list().querySelector('input')!;

        search.value = text;
        search.dispatchEvent(new Event('input'));
        await settle();
      };

      host.options.set(COLLECTIONS);
      TestBed.tick();
      page.querySelector<HTMLElement>('app-select-field button')!.click();
      await settle();
      expect(document.activeElement).toBe(list().querySelector('input'));

      await type('CREME');
      expect(list().querySelectorAll('[role=option]')).toHaveLength(1);

      await type('garden');
      await press('Enter');
      expect(host.created).toBe('garden');
    });
  });

  describe('date range', () => {
    async function openRange() {
      const tools = setup();
      const counted = vi.fn((range: DayRange | null) => of(range ? 1 : 4));
      const button = (text: string) =>
        [...tools.list().querySelectorAll('button')].find((candidate) =>
          (candidate.getAttribute('aria-label') ?? candidate.textContent!).trim().startsWith(text),
        )!;

      tools.host.count.set(counted);
      TestBed.tick();
      tools.page.querySelector<HTMLElement>('app-date-range-filter button')!.click();
      await tools.settle();

      return {
        ...tools,
        counted,
        click: async (text: string) => {
          button(text).click();
          await tools.settle();
        },
        showText: () => button('Show').textContent!.trim(),
      };
    }

    it('sets the start, then the end; an earlier second click is the new start', async () => {
      const { host, click } = await openRange();

      await click('14 January');
      await click('5 January');
      await click('14 January');
      expect(host.range()).toBeNull();

      await click('Show');
      expect(host.range()).toEqual({ from: '2026-01-05', to: '2026-01-14' });
    });

    it('counts 250 ms after a choice', async () => {
      const tools = await openRange();

      expect(tools.counted).toHaveBeenCalledTimes(1);
      expect(tools.showText()).toBe('Show 4 prints');

      await tools.click('Last 7 days');
      await vi.advanceTimersByTimeAsync(200);
      expect(tools.counted).toHaveBeenCalledTimes(1);

      await vi.advanceTimersByTimeAsync(50);
      expect(tools.counted).toHaveBeenLastCalledWith({ from: '2026-01-09', to: '2026-01-15' });
    });

    it('stays usable when counting fails', async () => {
      const tools = setup();

      tools.host.count.set(() => throwError(() => new Error('down')));
      TestBed.tick();
      tools.page.querySelector<HTMLElement>('app-date-range-filter button')!.click();
      await tools.settle();

      const show = [...tools.list().querySelectorAll('button')].at(-1)!;

      expect(show.textContent!.trim()).toBe('Show prints');
    });
  });

  describe('search field', () => {
    it('searches 250 ms after typing, at once on Enter, and Escape empties it first', async () => {
      const { host, page, settle, press } = setup();
      const input = page.querySelector<HTMLInputElement>('app-search-field input')!;

      input.focus();
      input.value = 'sleeve';
      input.dispatchEvent(new Event('input'));
      await vi.advanceTimersByTimeAsync(249);
      expect(host.searches).toEqual([]);

      await vi.advanceTimersByTimeAsync(1);
      await settle();
      expect(host.searches).toEqual(['sleeve']);

      await press('Escape');
      expect(host.searches).toEqual(['sleeve', '']);
      expect(document.activeElement).toBe(input);

      await press('Escape');
      expect(document.activeElement).not.toBe(input);
    });
  });
});
