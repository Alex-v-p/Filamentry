/** One test per case of D4, "Totals" and "Unavailable spools under the list". */
import type { FilamentList, SpoolRef } from '../data/filament-types';
import { namesText, totalSentences, underListSentences } from './list-sentences';

type InTheWay = FilamentList['in_the_way'][number];

type Total = NonNullable<FilamentList['free_total']>;

const spool = (label: string) => ({ id: label, label }) as SpoolRef;

function inTheWay(changes: Partial<InTheWay>): InTheWay {
  return {
    attempt_id: 'print',
    name: 'Two-tone label',
    phase: 'running',
    spools: [spool('Black A'), spool('White')],
    may_use: [],
    has_unknown_spool: false,
    unknown_slot: null,
    ...changes,
  };
}

function total(changes: Partial<Total>): string[] {
  return totalSentences({
    items: [],
    matching: 2,
    spools_in_use: 14,
    free_total: {
      material: 'PETG',
      colour_name: 'Black',
      free_g: '14',
      most_on_one_g: '14',
      is_about: false,
      not_counted: [],
      ...changes,
    },
  } as unknown as FilamentList);
}

const under = (changes: Partial<InTheWay>, offlineSince: number | null = null) =>
  underListSentences([inTheWay(changes)], offlineSince).join(' ');

describe('the line above the list', () => {
  it('counts, adds the free grams and names a spool that is left out', () => {
    const sentences = total({
      not_counted: [{ spool: spool('Black A'), reason: 'print_running' }],
    });

    expect(sentences).toEqual([
      '2 of 14 spools.',
      '14 g free together, at most 14 g on one spool.',
      'Black A isn’t counted, a print is using it.',
    ]);
  });

  const unknownRow = (label: string) => ({
    spool: spool(label),
    amount: { free_g: null, short_g: null },
  });

  const listOf = (
    items: unknown[],
    not_counted: Total['not_counted'] = [],
    grams: string | null = '0',
  ) =>
    totalSentences({
      items,
      matching: items.length,
      spools_in_use: 14,
      free_total: { free_g: grams, most_on_one_g: grams, not_counted },
    } as unknown as FilamentList);

  it('names a spool with an unknown amount beside the sum of the others', () => {
    const known = { spool: spool('Black A'), amount: { free_g: '14', short_g: null } };
    const sentences = listOf([known, unknownRow('Black E')]);

    expect(sentences[2]).toBe('Black E isn’t counted, its amount is unknown.');
    expect(sentences).toHaveLength(3);
  });

  it('gives no grams when no free amount is known, so that unknown never shows as 0', () => {
    const busy = { spool: spool('Black A'), amount: { free_g: '12', short_g: null } };
    const sentences = listOf(
      [busy, unknownRow('Black E')],
      [{ spool: spool('Black A'), reason: 'print_running' }],
      null,
    );

    expect(sentences).toEqual([
      '2 of 14 spools.',
      'Black A isn’t counted, a print is using it.',
      'Black E isn’t counted, its amount is unknown.',
    ]);
  });

  it('counts a short spool as a known 0', () => {
    const short = { spool: spool('Black A'), amount: { free_g: null, short_g: '5' } };

    expect(listOf([short])[1]).toBe('0 g free together, at most 0 g on one spool.');
  });

  it('says "About" with an unsure amount in the sum', () => {
    expect(total({ is_about: true })[1]).toMatch(/^About 14 g free together/);
  });

  it('gives each reason in words', () => {
    const reasons = ['print_not_confirmed', 'print_may_use', 'grams_unknown'] as const;
    const sentences = reasons.map(
      (reason) => total({ not_counted: [{ spool: spool('Black A'), reason }] })[2],
    );

    expect(sentences.map((sentence) => sentence.split(', ')[1])).toEqual([
      'a print that isn’t confirmed used it.',
      'a print may be using it.',
      'how much a print used is unknown.',
    ]);
  });

  it('only counts from three spools that are left out', () => {
    const not_counted = ['A', 'B', 'C'].map((label) => ({
      spool: spool(label),
      reason: 'print_running' as const,
    }));

    expect(total({ not_counted }).at(-1)).toBe('3 spools aren’t counted.');
  });
});

describe('the line above the list, when only sample spools match', () => {
  it('leaves out a count of 0 that would stand above their rows', () => {
    const onlySamples = {
      counts_own_only: true,
      items: [],
      matching: 0,
      matching_samples: 1,
      spools_in_use: 2,
      free_total: null,
    } as unknown as FilamentList;

    expect(totalSentences(onlySamples)).toEqual([]);
  });
});

describe('the sentences under the list', () => {
  it('names every spool of the running print', () => {
    const sentence = under({ spools: [spool('Black A'), spool('Black C'), spool('White')] });

    expect(sentence).toContain('The print running now uses Black A, Black C and White.');
    expect(sentence).toContain('Weigh them after the print, or confirm the print.');
  });

  it('speaks of one spool in the singular', () => {
    expect(under({ spools: [spool('Black A')] })).toContain('can’t use it yet');
  });

  it('says when the print was last known to run without a connection', () => {
    const offlineSince = Date.parse('2026-01-15T17:16:00Z');

    expect(under({}, offlineSince)).toContain('The print running at 18:16 uses');
  });

  it('adds the unknown spool and its slot after a change in the middle', () => {
    const sentence = under({
      spools: [spool('Black A')],
      has_unknown_spool: true,
      unknown_slot: { slot_kind: 'feeder', channel: 1 },
    });

    expect(sentence).toContain('uses Black A and an unknown spool.');
    expect(sentence).toContain('or a spool that may be in slot 1,');
  });

  it('asks to confirm an ended print', () => {
    expect(under({ phase: 'ended' })).toContain(
      'The last print used Black A and White and isn’t confirmed.',
    );
  });

  it('adds the unknown spool to an ended print', () => {
    const sentence = under({
      phase: 'ended',
      spools: [spool('Black A')],
      has_unknown_spool: true,
      unknown_slot: { slot_kind: 'feeder', channel: 1 },
    });

    expect(sentence).toContain('used Black A and an unknown spool and isn’t confirmed.');
    expect(sentence).toContain('can’t use Black A, or a spool that may have been in slot 1, until');
  });

  it.each(['running', 'ended'] as const)(
    'speaks of the unknown one while its slot is not known, for a %s print',
    (phase) => {
      const sentence = under({ phase, spools: [spool('Black A')], has_unknown_spool: true });

      expect(sentence).toContain('can’t use Black A or the unknown one until');
    },
  );

  it('asks for the grams of a print confirmed without them', () => {
    expect(under({ phase: 'grams_unknown', spools: [spool('White')] })).toContain(
      'How much Two-tone label used of White is unknown',
    );
  });

  it('asks which spool a print uses when none is known, naming up to three', () => {
    const held = (count: number) =>
      under({
        spools: [],
        may_use: Array.from({ length: count }, (_, index) => spool(`Black ${index + 1}`)),
        has_unknown_spool: true,
      });

    expect(held(2)).toContain('New plates can’t use Black 1 and Black 2 until');
    expect(held(5)).toContain('New plates can’t use 5 spools until');
  });

  it('says nothing when nothing is in the way', () => {
    expect(underListSentences([], null)).toEqual([]);
    expect(namesText(['Black A'])).toBe('Black A');
  });
});
