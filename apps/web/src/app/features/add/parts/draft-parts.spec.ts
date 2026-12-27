import { DraftPart, areSavable, mergedParts, separatedParts } from './draft-parts';

function part(name: string, keys: string[], change: Partial<DraftPart> = {}): DraftPart {
  return { name, quantity: keys.length, kind: 'needed', object_keys: keys, ...change };
}

describe('parts of an import', () => {
  const parts = [part('Rail L', ['a', 'b']), part('Rail R', ['c'], { kind: 'optional' })];

  it('adds the numbers and objects when two parts are merged', () => {
    const [merged, ...rest] = mergedParts(parts, 'c', 'a');

    expect(rest).toEqual([]);
    expect(merged).toEqual(part('Rail L', ['a', 'b', 'c']));
  });

  it('makes one part of every piece when they are kept separate', () => {
    const separate = separatedParts(parts, 'a');

    expect(separate.map((one) => [one.name, one.quantity, one.object_keys])).toEqual([
      ['Rail L 1', 1, ['a']],
      ['Rail L 2', 1, ['b']],
      ['Rail R', 1, ['c']],
    ]);
  });

  it('keeps a row without a name or number out of the draft', () => {
    expect(areSavable(parts)).toBe(true);
    expect(areSavable([part(' ', ['a'])])).toBe(false);
    expect(areSavable([part('A', ['a'], { quantity: null })])).toBe(false);
  });
});
