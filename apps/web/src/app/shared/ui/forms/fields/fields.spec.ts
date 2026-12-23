import { Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { FormField, form, validate } from '@angular/forms/signals';

import { FakeSurfaces } from '../fake-surfaces';
import { FORM_SURFACES } from '../pickers/form-surfaces';
import { FilamentColour } from '../values/colour';
import { HoursRow } from '../values/hours';
import { requiredRule } from '../values/text-rules';
import { ColourField } from './colour-field';
import { DateField } from './date-field';
import { DateTimeFields, DayAndTime, dayAndTimeRules } from './date-time-fields';
import { DurationField } from './duration-field';
import { GramsField } from './grams-field';
import { HoursField } from './hours-field';
import { StepperField } from './stepper-field';
import { TimeField } from './time-field';

interface Values {
  grams: string | null;
  copies: number | null;
  duration: number | null;
  day: string | null;
  time: string | null;
  since: DayAndTime;
  hours: readonly HoursRow[];
  colour: FilamentColour | null;
}

@Component({
  imports: [
    ColourField,
    DateField,
    DateTimeFields,
    DurationField,
    FormField,
    GramsField,
    HoursField,
    StepperField,
    TimeField,
  ],
  template: `
    <app-grams-field label="Weight" [formField]="fields.grams" />
    <app-stepper-field label="Copies" [formField]="fields.copies" [least]="1" [most]="9" />
    <app-duration-field label="Print time" [formField]="fields.duration" />
    <app-date-field label="Ready by" earliest="2026-01-15" [formField]="fields.day" />
    <app-time-field label="From" [formField]="fields.time" />
    <app-date-time-fields [field]="fields.since" />
    <app-hours-field label="Weekdays" [formField]="fields.hours" />
    <app-colour-field label="Colour" [formField]="fields.colour" />
  `,
})
class Host {
  readonly values = signal<Values>({
    grams: '359.000',
    copies: 2,
    duration: null,
    day: '2026-01-19',
    time: null,
    since: { day: '2026-03-29', time: null },
    hours: [{ from: '07:00', to: '08:00' }],
    colour: { name: 'Sage', hex: '#93AD8C' },
  });

  readonly fields = form(this.values, (path) => {
    requiredRule(path.grams, 'Enter the weight.');
    dayAndTimeRules(path.since);
    validate(path.grams, ({ value }) =>
      Number(value()) < 201 ? { kind: 'empty-spool', message: 'Less than the empty spool' } : null,
    );
  });
}

async function setup() {
  TestBed.configureTestingModule({
    providers: [{ provide: FORM_SURFACES, useExisting: FakeSurfaces }],
  });

  const fixture = TestBed.createComponent(Host);
  const page = fixture.nativeElement as HTMLElement;

  document.body.append(page);
  await fixture.whenStable();

  const stable = () => fixture.whenStable();

  return {
    host: fixture.componentInstance,
    surfaces: TestBed.inject(FakeSurfaces),
    stable,

    field: (selector: string) => {
      const element = page.querySelector<HTMLElement>(selector)!;
      const inputs = () => [...element.querySelectorAll('input')];

      return {
        element,
        inputs,
        error: () => element.querySelector('app-error-text')?.textContent?.trim() ?? null,
        type: async (text: string, index = 0) => {
          inputs()[index].focus();
          inputs()[index].value = text;
          inputs()[index].dispatchEvent(new Event('input', { bubbles: true }));
          await stable();
        },
        leave: async () => {
          (document.activeElement as HTMLElement).blur();
          await stable();
        },
      };
    },
  };
}

function press(target: Element, key: string): void {
  target.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }));
}

describe('fields', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date('2026-01-15T17:16:00Z') });
  });

  afterEach(() => vi.useRealTimers());

  it('stores typed grams exactly and writes the normal form on leaving', async () => {
    const { host, field } = await setup();
    const grams = field('app-grams-field');

    expect(grams.inputs()[0].value).toBe('359');

    await grams.type('1214,5 g');
    expect(host.values().grams).toBe('1214.50');
    expect(grams.inputs()[0].value).toBe('1214,5 g');

    await grams.leave();
    expect(grams.inputs()[0].value).toBe('1,214.50');
    expect(host.values().grams).toBe('1214.50');
  });

  it('leaves a loaded value alone when nobody typed', async () => {
    const { host, field } = await setup();
    const grams = field('app-grams-field');

    grams.inputs()[0].focus();
    await grams.leave();

    expect(host.values().grams).toBe('359.000');
  });

  it('marks nothing while typing, on leaving it does, and stops as soon as it is right', async () => {
    const { field } = await setup();
    const grams = field('app-grams-field');

    await grams.type('180');
    expect(grams.error()).toBeNull();

    await grams.leave();
    expect(grams.error()).toBe('Less than the empty spool');

    await grams.type('220');
    expect(grams.error()).toBeNull();

    await grams.type('22');
    expect(grams.error()).toBeNull();
  });

  it('keeps text that is not a number, with the reason, and has no value for it', async () => {
    const { host, field } = await setup();
    const grams = field('app-grams-field');

    await grams.type('abc');
    await grams.leave();

    expect(grams.inputs()[0].value).toBe('abc');
    expect(host.values().grams).toBeNull();
    expect(host.fields.grams().invalid()).toBe(true);
    expect(grams.error()).not.toBeNull();
  });

  it('keeps a stepper number out of range and shows why', async () => {
    const { host, field } = await setup();
    const copies = field('app-stepper-field');

    await copies.type('12');
    await copies.leave();

    expect(host.values().copies).toBe(12);
    expect(copies.error()).toBe('Use 1 to 9.');
  });

  it('turns 90 minutes into 1 h 30 min on leaving', async () => {
    const { host, field } = await setup();
    const duration = field('app-duration-field');

    await duration.type('90', 1);
    await duration.leave();

    expect(duration.inputs().map(({ value }) => value)).toEqual(['1', '30']);
    expect(host.values().duration).toBe(5400);
  });

  it('writes a typed time and day in their normal form', async () => {
    const { host, field } = await setup();
    const time = field('app-time-field');
    const day = field('app-date-field');

    await time.type('1815');
    await time.leave();
    await day.type('tomorrow');
    await day.leave();

    expect(time.inputs()[0].value).toBe('18:15');
    expect(host.values().time).toBe('18:15');
    expect(day.inputs()[0].value).toBe('Fri 16 Jan 2026');
    expect(host.values().day).toBe('2026-01-16');
  });

  it('refuses yesterday where only later days are possible', async () => {
    const { field } = await setup();
    const day = field('app-date-field');

    await day.type('14/1/2026');
    await day.leave();

    expect(day.error()).toBe('That’s yesterday. Choose today or later.');
  });

  it('refuses 02:30 on the day the clock skips it, and takes "Now"', async () => {
    const { host, field, stable } = await setup();
    const since = field('app-date-time-fields');

    await since.type('0230', 1);
    await since.leave();
    expect(since.error()).toContain('The clock goes from 02:00 to 03:00.');

    [...since.element.querySelectorAll('button')].at(-1)!.click();
    await stable();
    expect(host.values().since).toEqual({ day: '2026-01-15', time: '18:16' });
    expect(since.inputs()[1].value).toBe('18:16');
    expect(since.error()).toBeNull();
  });

  it.each([
    ['2026-01-15', '2026-01-15', '11/12/2026', '2026-12-11'],
    ['2026-12-23', '2026-12-23', '2/1/2026', '2026-01-02'],
  ])('keeps a typed day in the same year but far from %s', async (today, start, text, day) => {
    vi.setSystemTime(new Date(`${today}T11:00:00Z`));

    const { host, field, stable } = await setup();
    const since = field('app-date-time-fields');

    host.values.update((values) => ({ ...values, since: { day: start, time: null } }));
    await stable();
    await since.type(text);
    await since.leave();
    expect(host.values().since.day).toBe(day);

    // Once more, from the text that the field wrote itself.
    await since.type(since.inputs()[0].value);
    await since.leave();
    expect(host.values().since.day).toBe(day);
  });

  it('keeps a chosen day in the same year but more than six months away', async () => {
    const { host, field, stable } = await setup();
    const since = field('app-date-time-fields');
    const input = since.inputs()[0];

    host.values.update((values) => ({ ...values, since: { day: '2026-12-10', time: null } }));
    await stable();
    input.focus();
    press(input, 'ArrowDown');
    await stable();
    press(document.activeElement!, 'ArrowRight');
    await stable();
    (document.activeElement as HTMLElement).click();
    await stable();
    expect(host.values().since.day).toBe('2026-12-11');

    await since.leave();
    expect(host.values().since.day).toBe('2026-12-11');
  });

  it('opens the calendar with Down, keeps the old day on closing and takes a chosen one', async () => {
    const { host, field, surfaces, stable } = await setup();
    const input = field('app-date-field').inputs()[0];

    input.focus();
    press(input, 'ArrowDown');
    await stable();
    expect(document.activeElement?.getAttribute('aria-label')).toBe('19 January');

    surfaces.current!.ref.close();
    await stable();
    expect(host.values().day).toBe('2026-01-19');
    expect(document.activeElement).toBe(input);

    press(input, 'ArrowDown');
    await stable();
    press(document.activeElement!, 'ArrowRight');
    await stable();
    (document.activeElement as HTMLElement).click();
    await stable();

    expect(host.values().day).toBe('2026-01-20');
    expect(surfaces.current).toBeNull();
    expect(document.activeElement).toBe(input);
  });

  it('goes on in the field when typing while its list is open', async () => {
    const { field, surfaces, stable } = await setup();
    const time = field('app-time-field');

    time.inputs()[0].click();
    await stable();
    press(document.activeElement!, '7');
    await stable();

    expect(surfaces.current).toBeNull();
    expect(document.activeElement).toBe(time.inputs()[0]);
    expect(time.inputs()[0].value).toBe('7');
  });

  it('shows a mistake in hours under its row, after leaving that field', async () => {
    const { host, field, stable } = await setup();
    const hours = field('app-hours-field');
    const buttons = () => [...hours.element.querySelectorAll('button')];

    buttons().at(-1)!.click();
    await stable();
    expect(document.activeElement).toBe(hours.inputs()[2]);

    await hours.type('0730', 2);
    await hours.type('9:00', 3);
    expect(hours.error()).toBeNull();

    await hours.leave();
    expect(hours.inputs()[2].value).toBe('07:30');
    expect(hours.error()).toContain('Start at 08:00 or later.');
    expect(host.fields.hours().invalid()).toBe(true);

    await hours.type('8:00', 2);
    expect(hours.error()).toBeNull();
    expect(host.values().hours).toHaveLength(2);

    buttons()[1].click();
    await stable();
    expect(host.values().hours).toMatchObject([{ from: '07:00', to: '08:00' }]);
    expect(document.activeElement).toBe(hours.inputs()[0]);
  });

  it('says which field of the hours has its time list open', async () => {
    const { field, surfaces, stable } = await setup();
    const hours = field('app-hours-field');
    const expanded = () => hours.inputs().map((input) => input.getAttribute('aria-expanded'));

    press(hours.inputs()[1], 'ArrowDown');
    await stable();
    expect(expanded()).toEqual(['false', 'true']);

    surfaces.current!.ref.close();
    await stable();
    expect(expanded()).toEqual(['false', 'false']);
  });

  it('keeps the last good colour until a wrong code is fixed', async () => {
    const { host, field } = await setup();
    const colour = field('app-colour-field');

    await colour.type('#2F5G', 1);
    await colour.leave();

    expect(colour.error()).not.toBeNull();
    expect(host.values().colour?.hex).toBe('#93AD8C');

    await colour.type('2f5d3a', 1);
    await colour.leave();

    expect(host.values().colour).toEqual({ name: 'Sage', hex: '#2F5D3A' });
    expect(colour.inputs()[1].value).toBe('#2F5D3A');
  });

  it('fills in name and code with a chosen colour, and empties them for Unknown', async () => {
    const { host, field, stable } = await setup();
    const colour = field('app-colour-field');
    const choices = colour.element.querySelectorAll<HTMLElement>('[role=radio]');

    choices[4].click();
    await stable();
    expect(host.values().colour).toEqual({ name: 'Red', hex: '#C2362C' });

    choices[0].click();
    await stable();
    expect(host.values().colour).toBeNull();
    expect(colour.inputs().map(({ value }) => value)).toEqual(['', '']);
  });
});
