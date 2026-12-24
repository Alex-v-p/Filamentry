import type { StoredLibrary } from '../data/device-storage';
import { model, question } from '../data/library-testing';
import { NOT_COUNTED, deviceChoices } from './device-choices';

const copy: StoredLibrary = {
  models: [
    model({
      id: 'comb',
      tags: ['desk'],
      collections: [{ id: 'c1', name: 'Workshop' }],
      filaments: [{ material: 'PETG', colour_name: 'Black' }] as never,
    }),
    model({
      id: 'hook',
      tags: [],
      filaments: [{ material: 'PLA', colour_name: 'Black' }] as never,
    }),
  ],
  contents: null,
  tags: { t1: 'desk', t2: 'deleted' },
  savedAt: 0,
};

const numbers = (choices: readonly { value: string; count: number }[]) =>
  Object.fromEntries(choices.map((choice) => [choice.value, choice.count]));

describe('the filter choices without a connection', () => {
  it('counts what each choice leaves of the models on this device', () => {
    const { choices, isCounted } = deviceChoices(copy, question({ material: ['PETG'] }));
    const { materials, colours, tags, collections } = choices.library;

    expect(isCounted).toBe(true);
    expect(choices.total).toBe(1);
    // The filter itself is left out of its own numbers.
    expect(numbers(materials)).toEqual({ PETG: 1, PLA: 1 });
    expect(numbers(colours)).toEqual({ Black: 1 });
    expect(numbers(tags)).toEqual({ t1: 1 });
    expect(numbers(collections)).toEqual({ c1: 1, none: 0 });
  });

  it('gives no number while the picks need something that wasn’t kept', () => {
    const { choices, isCounted } = deviceChoices(copy, question({ fits: 'free' }));

    expect(isCounted).toBe(false);
    expect(choices.library.materials.map((choice) => choice.value)).toEqual(['PETG', 'PLA']);
  });

  it('tells a model that was never printed from a print without a printer name', () => {
    const unprinted = model({ id: 'clip' });
    const printed = model({
      id: 'comb',
      last_print: { finished_at: '2026-01-02T10:00:00Z', printer_name: null } as never,
    });
    const both = { ...copy, models: [unprinted, printed] };
    const { choices } = deviceChoices(both, question());

    expect(numbers(choices.library.printers)).toEqual({ never: 1, unknown: 1 });
  });

  it('finds a model without filament under an unknown material and colour', () => {
    const bare = model({ id: 'clip', filaments: [] });
    const { choices } = deviceChoices({ ...copy, models: [bare] }, question());

    expect(numbers(choices.library.materials)).toEqual({ unknown: 1 });
    expect(numbers(choices.library.colours)).toEqual({ unknown: 1 });
  });

  it('gives no number, rather than 0, while some models were never checked', () => {
    const checkedNone: StoredLibrary = {
      ...copy,
      facts: { fits: { 'free:false': { at: 0, models: {} } } },
    };
    const { choices } = deviceChoices(checkedNone, question({ fits: 'free' }));

    expect(numbers(choices.library.materials)).toEqual({ PETG: NOT_COUNTED, PLA: NOT_COUNTED });
  });
});
