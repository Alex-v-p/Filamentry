import { VersionCause, afterMoveText, compareHeadline, pinText, versionTitle } from './why-text';

describe('why texts', () => {
  it('says what the others do', () => {
    expect(afterMoveText('others_move_up')).toBe('The others move up around it.');
    expect(afterMoveText('others_move_back')).toBe('The others move back.');
  });

  it.each([
    ['last' as const, 'now goes last.'],
    [5, 'now goes to place 5.'],
  ])('explains a pin, with the other plate going %s', (nowPlace, ending) => {
    const pin = { plate: 'Frame', slot: 'Friday morning', displaced: 'Lower panel', nowPlace };

    expect(pinText(pin)).toBe(
      `Frame takes the Friday morning slot. Lower panel had it and ${ending}`,
    );
  });

  it.each([
    [0, 0, 'Same end, other spools'],
    [-50_400, -1, 'Off the bed 14 h earlier, one visit fewer'],
    [7_200, 2, 'Off the bed 2 h later, 2 visits more'],
    [0, -1, 'Off the bed at the same time, one visit fewer'],
    [7_200, 0, 'Off the bed 2 h later'],
    [null, 0, null],
  ])('compares %s s later and %s visits more', (seconds, visits, headline) => {
    expect(compareHeadline(seconds, visits)).toBe(headline);
  });

  const titles: [VersionCause, string][] = [
    [{ code: 'first_plan' }, 'First plan'],
    [{ code: 'added', name: 'plate 12' }, 'Add plate 12'],
    [{ code: 'pinned', plate: 'Frame', place: 3 }, 'Frame pinned to place 3'],
    [{ code: 'left_out', plate: 'Frame' }, 'Frame left out'],
    [{ code: 'failed', plate: 'Frame' }, 'After Frame failed'],
    [{ code: 'weighed', spool: 'Black C' }, 'New weight for Black C'],
    [{ code: 'estimate', plate: 'Frame' }, 'New estimate for Frame'],
    [{ code: 'again' }, 'Calculated again'],
  ];

  it.each(titles)('titles a version after %o', (cause, title) => {
    expect(versionTitle([cause])).toBe(title);
  });

  it('counts further causes', () => {
    const causes: VersionCause[] = [{ code: 'first_plan' }, { code: 'again' }, { code: 'again' }];

    expect(versionTitle(causes)).toBe('First plan, and 2 more');
  });
});
