import { TestBed } from '@angular/core/testing';
import { validate } from '@angular/forms/signals';
import { of, throwError } from 'rxjs';

import { apiProblem, fakeSaving, forgetKeptSaves } from '../../../../core/saves/save-testing';
import { DayAndTime } from '../fields/date-time-fields';
import { typedMistake } from '../fields/field-base';
import { FilamentColour } from '../values/colour';
import { HoursRow } from '../values/hours';
import { createEditForm } from './edit-form';
import { CurrentRecord, EditFormOptions, SaveRequest } from './edit-form-types';

interface Values {
  name: string;

  /** A start and its end as two fields. */
  start: string;
  end: string;

  /** Pairs and rows that are one value. */
  loadedAt: DayAndTime;
  colour: FilamentColour;
  weekdays: readonly HoursRow[];
  weekend: readonly HoursRow[];
}

const START: Values = {
  name: 'Away',
  start: '18:00',
  end: '09:00',
  loadedAt: { day: '2026-01-15', time: '18:07' },
  colour: { name: 'Black', hex: '#2A2D2B' },
  weekdays: [{ from: '18:00', to: '22:00' }],
  weekend: [{ from: '10:00', to: '22:00' }],
};

function setup(overrides: Partial<EditFormOptions<Values, CurrentRecord<Values>>> = {}) {
  const { providers } = fakeSaving();
  const requests: SaveRequest<Values>[] = [];
  let record: CurrentRecord<Values> = { values: START, version: 1, changedAt: null };

  TestBed.configureTestingModule({ providers });

  const store = (values: Partial<Values>) => {
    record = {
      values: { ...record.values, ...values },
      version: record.version! + 1,
      changedAt: null,
    };
  };

  const form = TestBed.runInInjectionContext(() =>
    createEditForm<Values, CurrentRecord<Values>>({
      id: 'away-1',
      record,
      fields: {
        name: { label: 'Name', noun: 'the name' },
        start: { label: 'Start', noun: 'the start' },
        end: { label: 'End', noun: 'the end' },
        loadedAt: { label: 'Loaded', noun: 'the time' },
        colour: { label: 'Colour', noun: 'the colour' },
        weekdays: { label: 'Weekdays', noun: 'the hours on weekdays', plural: true },
        weekend: { label: 'Weekend', noun: 'the hours in the weekend', plural: true },
      },
      groups: [{ keys: ['start', 'end'], label: 'Hours', noun: 'the hours', plural: true }],
      send: (request) => {
        requests.push(request);

        if (request.version !== record.version) {
          return throwError(() => apiProblem('changed_elsewhere'));
        }

        store(request.changes);
        return of(record);
      },
      readCurrent: () => of(record),
      readSaved: (saved) => saved,
      readStored: () => of(record),
      whenClosed: {
        name: ({ name }) => name,
        about: 'Away',
        reopen: () => undefined,
        saved: () => undefined,
      },
      ...overrides,
    }),
  );

  const type = (values: Partial<Values>) => {
    form.fields().value.update((typed) => ({ ...typed, ...values }));
    TestBed.tick();
  };

  return { form, type, requests, changeElsewhere: store, saved: () => record.values };
}

describe('fields that count as one', () => {
  beforeEach(() => sessionStorage.clear());

  afterEach(forgetKeptSaves);

  it.each([
    { choice: 'useMine', span: { start: '20:00', end: '09:00' }, notUsed: ['18:00', '07:00'] },
    { choice: 'useOther', span: { start: '18:00', end: '07:00' }, notUsed: ['20:00', '09:00'] },
  ] as const)(
    'asks about both when one tab changed the start and another the end ($choice)',
    async ({ choice, span, notUsed }) => {
      const { form, type, requests, changeElsewhere, saved } = setup();

      type({ start: '20:00' });
      changeElsewhere({ end: '07:00' });

      expect(await form.save()).toBe('asking');
      expect(form.question()?.conflicts).toMatchObject([
        {
          keys: ['start', 'end'],
          noun: 'the hours',
          mine: 'Start: 20:00, End: 09:00',
          theirs: 'Start: 18:00, End: 07:00',
          before: 'Start: 18:00, End: 09:00',
        },
      ]);
      expect(saved()).toMatchObject({ start: '18:00', end: '07:00' });

      await form[choice]();
      expect(saved()).toMatchObject(span);
      expect(requests.at(-1)?.notUsed).toEqual({ start: notUsed[0], end: notUsed[1] });
    },
  );

  it('takes the whole group from the only side that changed it, without asking', async () => {
    const { form, type, changeElsewhere, saved } = setup();

    type({ name: 'Holiday' });
    changeElsewhere({ end: '07:00' });
    expect(await form.save()).toBe('saved');
    expect(saved()).toMatchObject({ name: 'Holiday', start: '18:00', end: '07:00' });

    type({ start: '20:00' });
    changeElsewhere({ name: 'Trip' });
    expect(await form.save()).toBe('saved');
    expect(saved()).toMatchObject({ name: 'Trip', start: '20:00', end: '07:00' });
  });

  it('asks nothing when both sides entered the same', async () => {
    const { form, type, changeElsewhere } = setup();

    type({ start: '20:00', end: '07:00', colour: { name: 'Red', hex: '#C2362C' } });
    changeElsewhere({ start: '20:00', end: '07:00', colour: { hex: '#C2362C', name: 'Red' } });

    expect(await form.save()).toBe('saved');
  });

  it('asks again about the whole group when the other half changed since the answer', async () => {
    const { form, type, changeElsewhere } = setup();

    type({ start: '20:00' });
    changeElsewhere({ end: '07:00' });
    await form.save();
    changeElsewhere({ start: '19:00' });

    expect(await form.useOther()).toBe('asking');
    expect(form.question()?.conflicts).toMatchObject([
      { mine: 'Start: 20:00, End: 09:00', theirs: 'Start: 19:00, End: 07:00' },
    ]);
  });

  it('shows the group in the words of the form, and unreadable text as it was typed', async () => {
    const { form, type, changeElsewhere } = setup({
      groups: [
        {
          keys: ['start', 'end'],
          label: 'Hours',
          noun: 'the hours',
          show: ({ start, end }) => `${start} to ${end}`,
        },
      ],
      rules: (path) =>
        validate(path.start, ({ value }) =>
          value() === '' ? typedMistake('Use a time.', '25:99') : null,
        ),
    });

    type({ start: '' });
    changeElsewhere({ end: '07:00' });
    form.refresh({ values: { ...START, end: '07:00' }, version: 2, changedAt: null });
    form.showChangedElsewhere();

    expect(form.question()?.conflicts).toMatchObject([
      { mine: 'Start: “25:99”, End: 09:00', theirs: '18:00 to 07:00' },
    ]);
  });

  it.each<{ what: string; mine: Partial<Values>; theirs: Partial<Values> }>([
    {
      what: 'a day and its time',
      mine: { loadedAt: { day: '2026-01-16', time: '18:07' } },
      theirs: { loadedAt: { day: '2026-01-15', time: '19:00' } },
    },
    {
      what: 'the name and code of a colour',
      mine: { colour: { name: 'Ink', hex: '#2A2D2B' } },
      theirs: { colour: { name: 'Black', hex: '#000000' } },
    },
    {
      what: 'the rows of one kind of day',
      mine: { weekdays: [{ from: '19:00', to: '22:00' }] },
      theirs: {
        weekdays: [
          { from: '18:00', to: '22:00' },
          { from: '06:00', to: '07:00' },
        ],
      },
    },
  ])('never mixes $what, which are one value', async ({ mine, theirs }) => {
    const { form, type, changeElsewhere, saved } = setup();

    type(mine);
    changeElsewhere(theirs);

    expect(await form.save()).toBe('asking');
    expect(form.question()?.conflicts).toHaveLength(1);
    expect(saved()).toMatchObject(theirs);

    await form.useMine();
    expect(saved()).toMatchObject(mine);
  });

  it('combines the hours of different kinds of day', async () => {
    const { form, type, changeElsewhere, saved } = setup();
    const weekdays = [{ from: '19:00', to: '22:00' }];
    const weekend = [{ from: '09:00', to: '23:00' }];

    type({ weekdays });
    changeElsewhere({ weekend });

    expect(await form.save()).toBe('saved');
    expect(saved()).toMatchObject({ weekdays, weekend });
  });
});
