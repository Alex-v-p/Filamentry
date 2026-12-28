import { movesShown } from './version-words';

type Move = Parameters<typeof movesShown>[0][number];

function move(place: number, spool = 'spool-a'): Move {
  const used = (spool_id: string) => [
    { spool_id, label: 'Own Black', code: null, colour_hex: null },
  ];

  return {
    plate: { run_id: `run-${place}` },
    place_before: 1,
    place_now: place,
    starts_before_at: '2026-12-28T09:39:00Z',
    starts_now_at: '2026-01-15T18:20:00Z',
    spools_before: used('spool-a'),
    spools_now: used(spool),
  } as unknown as Move;
}

describe('what moved between two versions', () => {
  it('leaves out what only has the time of another clock', () => {
    const [same, placed, respooled] = [move(1), move(2), move(1, 'spool-b')];

    expect(movesShown([same, placed, respooled], true)).toEqual([placed, respooled]);
    expect(movesShown([same, placed, respooled], false)).toEqual([same, placed, respooled]);
  });
});
