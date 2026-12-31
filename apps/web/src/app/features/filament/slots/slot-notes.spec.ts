import { spoolRef } from '../weigh/weigh-testing';
import { printNotes, stayingNotes } from './slot-notes';
import type { ChangedPrint, ConfirmedPrint } from './slot-types';

const blackA = spoolRef({ id: 'spool-a', label: 'Black A' });
const blackC = spoolRef({ id: 'spool-c', label: 'Black C' });

const CLIP: ConfirmedPrint = {
  attempt_id: 'print-1',
  name: 'Test clip',
  started_at: '2026-01-15T09:00:00Z',
  settlement_number: 1,
  from_spool: blackA,
  channel: 1,
  grams: '9',
};

const texts = (prints: ConfirmedPrint[]) => stayingNotes(prints).map((note) => note.text);

describe('the note about confirmed prints that stay', () => {
  it('gives the grams of one print', () => {
    expect(texts([CLIP])).toEqual([
      'Test clip is confirmed with 9 g on Black A, and that stays. Another spool? Change it on the print.',
    ]);
  });

  it('counts several prints', () => {
    const prints = ['print-1', 'print-2', 'print-3'].map((id) => ({ ...CLIP, attempt_id: id }));

    expect(texts(prints)).toEqual([
      '3 prints are confirmed on Black A, and that stays. Another spool? Change it on the print.',
    ]);
  });

  it('adds up two filaments of one print, and never shows unknown grams as a number', () => {
    expect(texts([CLIP, { ...CLIP, grams: '1.5' }])[0]).toContain('confirmed with 10.5 g');
    expect(texts([CLIP, { ...CLIP, grams: null }])[0]).toContain('is unknown');
  });
});

describe('the note about a print that is not confirmed', () => {
  const moved: ChangedPrint = {
    attempt_id: 'print-1',
    name: 'Test clip',
    is_running: false,
    started_at: '2026-01-15T09:00:00Z',
    change: 'moves',
    before: [blackA],
    after: [blackC],
    has_unknown_spool: false,
  };
  const text = (print: ChangedPrint, since: string) => printNotes([print], 'slot 1', since)[0].text;

  it('says on which side of the change it started', () => {
    expect(text(moved, '2026-01-15T08:00:00Z')).toContain('started at 10:00, after the swap');
    expect(text(moved, '2026-01-15T11:00:00Z')).toContain('started at 10:00, before the swap');
  });

  it('names no spool that it had when that was unknown', () => {
    expect(text({ ...moved, before: [] }, '2026-01-15T08:00:00Z')).toMatch(/on Black C\.$/);
  });
});
