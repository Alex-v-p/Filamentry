import type { StoredLibrary } from '../data/device-storage';
import { model, question } from '../data/library-testing';
import { deviceChoices } from './device-choices';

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
});
