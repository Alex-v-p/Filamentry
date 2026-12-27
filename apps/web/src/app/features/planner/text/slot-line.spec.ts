import { SlotStep, slotLine } from './slot-line';

describe('slotLine', () => {
  it.each<[SlotStep, string | null]>([
    [{ code: 'loaded' }, null],
    [{ code: 'empty', spool: 'Black C B-06', slot: 3 }, 'Load Black C B-06 in slot 3'],
    [
      { code: 'unknown', spool: 'Black D B-07', slot: 4 },
      'Check that slot 4 is empty, then load Black D B-07',
    ],
    [
      { code: 'taken', spool: 'Black B B-05', slot: 3, takeOut: 'Black C B-06' },
      'Take Black C B-06 out of slot 3, load Black B B-05',
    ],
  ])('says %o', (step, words) => {
    expect(slotLine(step)).toBe(words);
  });
});
