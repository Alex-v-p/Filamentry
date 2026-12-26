import { Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { FormField, form } from '@angular/forms/signals';
import { Observable, of, throwError } from 'rxjs';

import { PickOption } from '../../surface';
import { DateRangeFilter } from '../fields/date-range-filter';
import { SearchField } from '../fields/search-field';
import { SelectField } from '../fields/select-field';
import { FakeSurfaces } from '../fake-surfaces';
import { DayRange } from '../values/date-text';
import { PhoneForm } from '../../surface';
import { HoursField } from '../fields/hours-field';
import { TimeField } from '../fields/time-field';
import { HoursGroup, HoursRow } from '../values/hours';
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
      failedText="The materials didn’t load"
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

describe('time and date on a phone', () => {
  @Component({
    imports: [HoursField, TimeField],
    template: `
      <app-time-field label="From" [(value)]="time" />
      <app-hours-field label="Weekdays" [(value)]="hours" />
    `,
  })
  class PhoneHost {
    readonly time = signal<string | null>('18:15');

    readonly hours = signal<readonly HoursRow[]>([{ from: '07:00', to: '08:00' }]);
  }

  async function setupPhone() {
    TestBed.configureTestingModule({
      providers: [
        { provide: FORM_SURFACES, useExisting: FakeSurfaces },
        { provide: PhoneForm, useValue: { isPhone: signal(true) } },
      ],
    });

    const surfaces = TestBed.inject(FakeSurfaces);

    surfaces.isPhone.set(true);

    const fixture = TestBed.createComponent(PhoneHost);
    const page = fixture.nativeElement as HTMLElement;

    document.body.append(page);
    await fixture.whenStable();

    return { host: fixture.componentInstance, page, surfaces, fixture };
  }

  afterEach(() => document.body.replaceChildren());

  it('opens a sheet with the field on top, without focusing that field', async () => {
    const { host, page, surfaces, fixture } = await setupPhone();

    page.querySelector<HTMLInputElement>('app-time-field input')!.click();
    await fixture.whenStable();

    const sheetField = surfaces.current!.element.querySelector<HTMLInputElement>('input')!;

    expect(document.activeElement).not.toBe(sheetField);

    sheetField.value = '1807';
    sheetField.dispatchEvent(new Event('input'));
    await fixture.whenStable();

    expect(host.time()).toBe('18:07');
  });

  it('types hours on the field itself, with the number keyboard and no list', async () => {
    const { host, page, surfaces, fixture } = await setupPhone();
    const from = page.querySelector<HTMLInputElement>('app-hours-field input')!;

    from.click();
    from.value = '1815';
    from.dispatchEvent(new Event('input'));
    await fixture.whenStable();

    expect(surfaces.current).toBeNull();
    expect(from.inputMode || from.getAttribute('inputmode')).toBe('numeric');
    expect(host.hours()).toEqual([{ from: '18:15', to: '08:00' }]);
  });
});

describe('hours beside another group', () => {
  @Component({
    imports: [FormField, HoursField],
    template: `<app-hours-field
      label="Saturday"
      [formField]="fields"
      [days]="[5]"
      [others]="others()"
    />`,
  })
  class SaturdayHost {
    readonly others = signal<HoursGroup[]>([]);

    readonly fields = form(signal<readonly HoursRow[]>([{ from: '00:30', to: '09:00' }]));
  }

  it('makes the form invalid when Friday night comes to overlap it', async () => {
    TestBed.configureTestingModule({
      providers: [{ provide: FORM_SURFACES, useExisting: FakeSurfaces }],
    });

    const fixture = TestBed.createComponent(SaturdayHost);
    const host = fixture.componentInstance;

    await fixture.whenStable();
    expect(host.fields().valid()).toBe(true);

    host.others.set([{ days: [4], rows: [{ from: '22:00', to: '01:00' }] }]);
    await fixture.whenStable();
    expect(host.fields().valid()).toBe(false);
  });
});

describe('hours of two groups that name each other', () => {
  @Component({
    imports: [FormField, HoursField],
    template: `
      <app-hours-field
        label="Friday"
        [formField]="fields.friday"
        [days]="[4]"
        [others]="[{ days: [5], rows: hours().saturday }]"
      />

      <app-hours-field
        label="Saturday"
        [formField]="fields.saturday"
        [days]="[5]"
        [others]="[{ days: [4], rows: hours().friday }]"
      />
    `,
  })
  class WeekendHost {
    readonly hours = signal<{ friday: readonly HoursRow[]; saturday: readonly HoursRow[] }>({
      friday: [{ from: '18:00', to: '20:00' }],
      saturday: [{ from: '00:30', to: '09:00' }],
    });

    readonly fields = form(this.hours);
  }

  afterEach(() => document.body.replaceChildren());

  it('settles after an edit, and says both overlap', async () => {
    TestBed.configureTestingModule({
      providers: [{ provide: FORM_SURFACES, useExisting: FakeSurfaces }],
    });

    const fixture = TestBed.createComponent(WeekendHost);
    const host = fixture.componentInstance;
    const page = fixture.nativeElement as HTMLElement;

    document.body.append(page);
    await fixture.whenStable();

    const fridayEnd = page.querySelectorAll<HTMLInputElement>('app-hours-field input')[1];

    fridayEnd.value = '01:00';
    fridayEnd.dispatchEvent(new Event('input'));
    await fixture.whenStable();

    expect(host.fields.friday().valid()).toBe(false);
    expect(host.fields.saturday().valid()).toBe(false);
  });
});
