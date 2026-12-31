import { Piece, arrange, sizeOf, union } from './arrange';
import { sideText, sizeText } from './size-text';
import type { ViewLayout } from './viewer-types';

/** A piece of this size with its corner at `at`. */
function piece(id: string, size: number[], change: Partial<Piece> & { at?: number[] } = {}): Piece {
  const { at = [0, 0, 0], ...rest } = change;

  return {
    id,
    objectKey: id,
    plate: null,
    assembledBox: null,
    box: {
      min: [at[0], at[1], at[2]],
      max: [at[0] + size[0], at[1] + size[1], at[2] + size[2]],
    },
    ...rest,
  };
}

function boxAt(at: number[], size: number[]): Piece['box'] {
  return piece('', size, { at }).box;
}

const byId = (pieces: readonly Piece[], layout: ViewLayout) =>
  Object.fromEntries(arrange(pieces, layout).pieces.map((placed) => [placed.id, placed]));

describe('arrange', () => {
  const plated = [
    piece('small', [2, 2, 2], { plate: '1', at: [90, 90, 0] }),
    piece('big', [3, 3, 3], { plate: '2', at: [300, 90, 0] }),
    piece('beside big', [1, 1, 1], { plate: '2', at: [310, 90, 0] }),
  ];

  it('puts plates side by side in the order of the page, and measures each of them', () => {
    const { pieces, measured } = arrange(plated, { kind: 'plates', order: ['2', '1'] });
    const placed = Object.fromEntries(pieces.map(({ id, box }) => [id, box]));

    expect(placed['big'].max[0]).toBeLessThan(placed['small'].min[0]);
    expect(placed['beside big'].min[0] - placed['big'].min[0]).toBeCloseTo(10);
    expect(measured.map(sizeOf)).toEqual([
      [expect.closeTo(11), expect.closeTo(3), expect.closeTo(3)],
      [expect.closeTo(2), expect.closeTo(2), expect.closeTo(2)],
    ]);
  });

  it('never loses a piece whose plate the page does not know', () => {
    expect(arrange(plated, { kind: 'plates', order: ['1'] }).pieces).toHaveLength(3);
  });

  it('shows one plate as it lies on the bed', () => {
    const placed = byId(plated, { kind: 'one_plate', plate: '2' });

    expect(Object.keys(placed)).toEqual(['big', 'beside big']);
    expect(placed['big'].offset).toEqual(placed['beside big'].offset);
  });

  it('lays all parts out by size, copies together, without any overlap', () => {
    const rail = (id: string) => piece(id, [60, 8, 6], { objectKey: 'rail' });
    const { pieces } = arrange(
      [rail('r1'), piece('nut', [5, 5, 5]), rail('r2'), piece('base', [140, 80, 8]), rail('r3')],
      { kind: 'all_parts' },
    );

    expect(pieces.map(({ id }) => id)).toEqual(['base', 'r1', 'r2', 'r3', 'nut']);
    expect(pieces.every(({ box }) => Math.abs(box.min[2]) < 1e-9)).toBe(true);

    for (const [index, { box: a }] of pieces.entries()) {
      for (const { box: b } of pieces.slice(index + 1)) {
        const isApart = [0, 1].some(
          (axis) => a.max[axis] <= b.min[axis] || b.max[axis] <= a.min[axis],
        );

        expect(isApart).toBe(true);
      }
    }
  });

  it('shows one of each part from 100 pieces on', () => {
    const copies = (count: number) =>
      Array.from({ length: count }, (_, index) =>
        piece(`c${index}`, [1, 1, 1], { objectKey: 'c' }),
      );

    expect(arrange(copies(99), { kind: 'all_parts' })).toMatchObject({ isOneOfEach: false });
    expect(arrange(copies(100), { kind: 'all_parts' })).toMatchObject({
      isOneOfEach: true,
      pieces: [{ id: 'c0' }],
    });
  });

  it('moves parts from the middle along their own axis by 60 % of the size', () => {
    const parts = [
      piece('base', [10, 10, 1], { assembledBox: boxAt([0, 0, 0], [10, 10, 1]) }),
      piece('core', [2, 2, 2], { assembledBox: boxAt([4, 4, 9], [2, 2, 2]) }),
      piece('lid', [10, 10, 1], { assembledBox: boxAt([0, 0, 19], [10, 10, 1]) }),
    ];
    const together = byId(parts, { kind: 'assembled' });
    const apart = byId(parts, { kind: 'taken_apart' });
    const height = (from: typeof apart, id: string) =>
      from[id].box.min[2] - from['core'].box.min[2];

    expect(sizeOf(union(Object.values(together).map(({ box }) => box)))[2]).toBeCloseTo(20);
    expect(height(apart, 'lid') - height(together, 'lid')).toBeCloseTo(12);
    expect(height(apart, 'base') - height(together, 'base')).toBeCloseTo(-12);
    expect(apart['lid'].box.min[0]).toBeCloseTo(together['lid'].box.min[0]);
  });

  it.each(['assembled', 'taken_apart'] as const)(
    'never shows a plate position as %s when the file does not know the assembly',
    (kind) => {
      const parts = [
        piece('a', [1, 1, 1], { assembledBox: boxAt([0, 0, 0], [1, 1, 1]) }),
        piece('b', [1, 1, 1]),
      ];

      expect(arrange(parts, { kind }).pieces.some(({ fromAssembled }) => fromAssembled)).toBe(
        false,
      );
    },
  );
});

describe('sizes in words', () => {
  it('has one decimal at most below 100 mm and none above', () => {
    expect([12.04, 12.25, 25, 99.96, 107.6].map(sideText)).toEqual([
      '12',
      '12.3',
      '25',
      '100',
      '108',
    ]);
    expect(sizeText([635, 685.8, 304.8])).toBe('635 × 686 × 305 mm');
  });
});
