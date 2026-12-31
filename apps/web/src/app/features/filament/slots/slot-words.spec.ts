import { NEW_SLOT_VALUES, slotRequest } from './slot-form';
import { printNotes } from './slot-notes';
import { earlierProblem } from './slot-since';
import { savedSlotText, slotTitle } from './slot-words';
import type { SlotOut } from '../data/filament-types';
import { spoolRef } from '../weigh/weigh-testing';

const NOW = '2026-01-15T17:16:00Z';

describe('the words of a slot', () => {
  it.each([
    ['spool', 'feeder', 1, 'Change slot 1'],
    ['empty', 'feeder', 3, 'Load slot 3'],
    ['unknown', 'feeder', 4, 'Set slot 4'],
    ['empty', 'external', null, 'Load the spool holder'],
    ['spool', 'external', null, 'Change the spool holder'],
  ] as const)('titles a %s place', (content, kind, channel, title) => {
    expect(slotTitle({ content, slot_kind: kind, channel } as SlotOut)).toBe(title);
  });

  it('says what was saved', () => {
    const saved = { spoolName: 'Black C', since: '2026-01-15T17:00:00Z', left: null };
    const nowMs = Date.parse(NOW);

    expect(savedSlotText(1, { ...saved, content: 'spool' }, nowMs)).toBe(
      'Slot 1: Black C since 18:00',
    );
    expect(savedSlotText(3, { ...saved, content: 'spool', left: 1 }, nowMs)).toBe(
      'Slot 3: Black C since 18:00. Slot 1 is empty',
    );
    expect(savedSlotText(4, { ...saved, content: 'unknown' }, nowMs)).toBe('Slot 4 set to Unknown');
  });

  it('refuses a time that is in the future or before the last change', () => {
    expect(earlierProblem('2026-01-15', null, NOW, null)).toBe('Enter the time.');
    expect(earlierProblem('2026-01-15', '19:00', NOW, null)).toBe(
      'It’s 18:16 now. Enter an earlier time.',
    );
    expect(earlierProblem('2026-01-12', '18:00', NOW, '2026-01-12T18:10:00Z')).toBe(
      'Choose 12 Jan, 19:10 or a later time. That’s when this slot last changed.',
    );
    expect(earlierProblem('2026-01-15', '18:00', NOW, '2026-01-15T17:10:00Z')).toContain(
      'Choose 15 Jan, 18:10 or a later time.',
    );
    expect(earlierProblem('2026-01-15', '18:00', NOW, null)).toBeNull();
    expect(earlierProblem('2026-01-15', '18:10', NOW, '2026-01-15T17:10:00Z')).toBeNull();
  });

  it('tells that a print after the swap moves to the new spool', () => {
    const [note] = printNotes(
      [
        {
          attempt_id: 'a',
          name: 'Two-tone label',
          is_running: true,
          started_at: '2026-01-15T17:01:00Z',
          change: 'moves',
          before: [spoolRef({ label: 'Black A' })],
          after: [spoolRef({ label: 'Black C' })],
          has_unknown_spool: false,
        },
      ],
      'slot 1',
      '2026-01-15T17:00:00Z',
    );

    expect(note).toEqual({
      heading: 'This changes the print running now',
      text: 'Two-tone label started at 18:01, after the swap. It will count on Black C, not on Black A.',
    });
  });
});

describe('slotRequest', () => {
  const chosen = { ...NEW_SLOT_VALUES, content: 'spool' as const, spoolId: 'c', printerId: 'p' };

  it('sends the holder as the external slot, and moves only when asked to', () => {
    expect(slotRequest(chosen, 'holder')).toMatchObject({
      slot_kind: 'external',
      channel: null,
      since: null,
      since_unknown: false,
      move: false,
    });
    expect(slotRequest({ ...chosen, move: 'move' }, 3)).toMatchObject({ channel: 3, move: true });
  });

  it('sends an earlier time as an instant, and "I don’t know" as such', () => {
    const earlier = { ...chosen, when: 'earlier' as const, day: '2026-01-15', time: '18:00' };

    expect(slotRequest(earlier, 1)?.since).toBe('2026-01-15T17:00:00.000Z');
    expect(slotRequest({ ...chosen, when: 'unknown' }, 1)?.since_unknown).toBe(true);
  });

  it('waits for the time of "Earlier"', () => {
    expect(slotRequest({ ...chosen, when: 'earlier' }, 1)).toBeNull();
  });
});
