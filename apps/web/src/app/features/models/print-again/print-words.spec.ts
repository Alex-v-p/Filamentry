import { describe, expect, it } from 'vitest';

import { answerOf, lineOf } from './print-testing';
import type { Need } from './print-types';
import { changeWords, fitTitle, needWords, verdictWords } from './print-words';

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
