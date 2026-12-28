import { describe, expect, it } from 'vitest';

import { answerOf, lineOf } from './print-testing';
import type { Need } from './print-types';
import {
  changeWords,
  fitTitle,
  incompleteWords,
  needWords,
  sinceWords,
  spoolText,
  verdictWords,
} from './print-words';

const CODES: Need['code'][] = [
  'use_revision',
  'approve_filament',
  'slice_for_material',
  'new_estimate',
  'confirm_estimate',
  'figures_not_in_use',
  'choose_spool',
  'spool_gone',
  'spool_never_weighed',
  'spool_in_use',
  'spool_too_light',
  'no_such_spool',
  'check_ran_out',
  'grams',
  'print_time',
];

describe('words of Print again', () => {
  it('has a sentence for every code of "Still needed"', () => {
    for (const code of CODES) {
      expect(needWords({ code } as Need, answerOf().plates)).toBeTruthy();
    }
  });

  it('points at the button for figures that are not in use', () => {
    const words = needWords({ code: 'figures_not_in_use' } as Need, answerOf().plates);

    expect(words).toContain('Use these figures');
  });

  it('never says plainly enough without the colour-change waste', () => {
    const words = verdictWords(lineOf({ waste_missing: true }));

    expect(words.word).toBe('Enough without colour-change waste');
  });

  it('uses sentences for what stayed the same and what is unknown', () => {
    expect(sinceWords({ row: 'revision', state: 'same', now: '1' }).sentence).toBe('Still 1.');
    expect(sinceWords({ row: 'spool', state: 'unknown', now: 'Orange 1' }).sentence).toBe(
      'Now Orange 1. The previous spool is unknown.',
    );
    expect(sinceWords({ row: 'nozzle', state: 'unknown' }).sentence).toBe(
      'The current nozzle is unknown.',
    );
  });

  it('states availability and the grams with spare, keeping unknown free grams unknown', () => {
    const from = lineOf().spools[0];
    const spool = {
      ...from,
      free_g: '612.00',
      spool: { ...from.spool, code: null, label: 'Orange 1' },
    };

    expect(spoolText(lineOf({ spools: [spool], need_g: '23.00' }), 1)).toBe(
      'Orange 1 has 612 g free. This needs 23 g, spare included.',
    );
    expect(spoolText(lineOf({ spools: [{ ...spool, copies: 2 }], need_g: '23.00' }), 2)).toBe(
      'Orange 1 has 612 g free. Chosen for 2 copies. Each copy needs 23 g, spare included.',
    );
    expect(spoolText(lineOf({ spools: [{ ...spool, free_g: null }], need_g: null }), 1)).toBe(
      'The amount free on Orange 1 is unknown.',
    );
  });

  it('names the figures that are missing', () => {
    const plate = answerOf().plates[0];

    expect(incompleteWords({ ...plate, duration_s: null })).toBe('Print time is missing.');
    expect(incompleteWords({ ...plate, lines: [], duration_s: null })).toBe(
      'Grams and print time are missing.',
    );
  });

  it('counts the copies that fit in the title', () => {
    const lines = [lineOf({ verdict: 'too_little' })];

    expect(fitTitle(answerOf({ lines, copies: 2, copies_fitting: 1 }))).toBe('1 of 2 copies fits');
    expect(fitTitle(answerOf({ lines, copies: 2, copies_fitting: 0 }))).toBe('2 copies don’t fit');
    expect(fitTitle(answerOf())).toBeNull();
  });

  it('words each smallest change', () => {
    expect(changeWords({ kind: 'fewer_copies', copies: 1 } as never, [])).toBe('Plan one copy.');
    expect(
      changeWords(
        {
          kind: 'weigh_spool',
          spool: { spool_id: 's', label: 'Black C', code: null },
          short_g: '3.00',
        } as never,
        [],
      ),
    ).toBe('Weigh Black C again: it is only 3 g short.');
  });
});
