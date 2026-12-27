import {
  DraftPart,
  Proposal,
  areSavable,
  canBeSamePart,
  canKeepSeparate,
  mergedParts,
  separatedParts,
} from './draft-parts';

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

  it('doesn’t take two parts with the same name', () => {
    expect(areSavable([part('Rail', ['a']), part(' rail ', ['b'])])).toBe(false);
  });

  it('keeps pieces separate only when each of them is one copy of a new part', () => {
    const one = parts[0];

    expect(canKeepSeparate(one, [proposal(['a', 'b'])])).toBe(true);
    expect(canKeepSeparate(one, [proposal(['a', 'b'], { quantity: 8 })])).toBe(false);
    expect(canKeepSeparate(one, [proposal(['a', 'b'], { existing_part_id: 'p' })])).toBe(false);
    expect(canKeepSeparate(one, [proposal(['a']), proposal(['b'])])).toBe(false);
  });

  it('offers to merge only where the shapes can be the same', () => {
    const unknown = { reasons: [{ code: 'shape_unknown' as const, count: 1 }] };
    const [a, b] = [part('A', ['a']), part('B', ['b'])];

    expect(canBeSamePart(a, b, [proposal(['a']), proposal(['b'])])).toBe(false);
    expect(canBeSamePart(a, b, [proposal(['a', 'b'])])).toBe(true);
    expect(canBeSamePart(a, b, [proposal(['a'], unknown), proposal(['b'], unknown)])).toBe(true);
    expect(canBeSamePart(a, b, [proposal(['a'], unknown), proposal(['b'])])).toBe(false);
  });
});

function proposal(keys: string[], change: Partial<Proposal> = {}): Proposal {
  return {
    name: keys[0],
    quantity: keys.length,
    kind: 'needed',
    object_keys: keys,
    object_names: keys,
    existing_part_id: null,
    change: 'new',
    confidence: 'certain',
    reasons: [],
    ...change,
  };
}
