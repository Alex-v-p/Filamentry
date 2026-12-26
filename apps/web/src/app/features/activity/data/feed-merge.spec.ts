import type { NewAnswer } from './activity-types';
import { appendDays, freshGroups, mergeGroups, withOverlap } from './feed-merge';
import { daysAnswer, entry, group } from './test-entries';

const at = (id: string, occurred: string, recorded = occurred) =>
  group([entry({ id, occurred_at: occurred, recorded_at: recorded })]);

const newer = at('b', '2026-01-15T17:00:00Z');

const older = at('a', '2026-01-15T16:00:00Z');

const answer = (groups: NewAnswer['groups'], count = groups.length): NewAnswer => ({
  groups,
  count,
  totals: daysAnswer(groups).totals,
});

const held = {
  days: daysAnswer([newer, older]).days,
  newestRecordedAt: '2026-01-15T17:00:00Z',
  hasOlder: false,
};

describe('new entries', () => {
  it('asks with a minute of overlap', () => {
    expect(withOverlap('2026-01-15T17:00:00Z')).toBe('2026-01-15T16:59:00.000Z');
  });

  it('drops what the page has and counts what is left', () => {
    const late = at('c', '2026-01-15T16:59:30Z');
    const found = freshGroups(answer([newer, late]), held);

    expect(found.groups).toEqual([late]);
    expect(found.count).toBe(1);
  });

  it('counts an older entry outside the loaded part only when it was written since', () => {
    const seenBefore = at('old-1', '2026-01-01T10:00:00Z', '2026-01-15T16:59:30Z');
    const written = at('old-2', '2026-01-01T10:00:00Z', '2026-01-15T17:00:30Z');
    const found = freshGroups(answer([seenBefore, written]), { ...held, hasOlder: true });

    expect(found.groups).toEqual([written]);
    expect(found.count).toBe(1);
  });

  it('puts each at its own time, and leaves an unloaded day out', () => {
    const middle = at('c', '2026-01-15T16:30:00Z');
    const longAgo = at('d', '2026-01-01T10:00:00Z');
    const merged = mergeGroups(held.days, [middle, longAgo], true);

    expect(merged.flatMap((day) => day.groups)).toEqual([newer, middle, older]);
  });

  it('goes on under the same heading when a day was cut in two', () => {
    const days = appendDays(daysAnswer([newer]).days, daysAnswer([older]).days);

    expect(days.length).toBe(1);
    expect(days[0].groups).toEqual([newer, older]);
  });
});
