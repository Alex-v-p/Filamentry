import {
  CannotJudge,
  MaterialVerdict,
  fitStatus,
  reasonSentence,
  shortfallSentence,
} from './fit-words';

function reason(changes: Partial<CannotJudge>): CannotJudge {
  return { code: 'no_file', is_only_spool: false, ...changes };
}

function verdict(changes: Partial<MaterialVerdict> = {}): MaterialVerdict {
  return {
    model_id: 'model-1',
    state: 'fits',
    plates_total: 12,
    distinct_plates: 12,
    plates_fitting: null,
    left_out_optional: [],
    other_spool_has_enough: false,
    colour_change_waste_missing: false,
    ...changes,
  };
}

const sage = { spool_id: 's', label: 'Sage 1', code: 'S-01' };

const print = { attempt_id: 'a', name: 'Two-tone label', end: 'running' as const };

const inUse = {
  code: 'spool_in_use' as const,
  needed_g: '17',
  colour_name: 'Black',
  spool: { spool_id: 'b', label: 'Black A', code: 'B-04' },
};

describe('the reasons of "Can’t tell"', () => {
  const cases: [string, Partial<CannotJudge>, string][] = [
    ['no file', { code: 'no_file' }, 'No file saved yet'],
    ['no material', { code: 'no_material' }, 'The file doesn’t name a material'],
    ['no colour', { code: 'no_colour' }, 'The file doesn’t name a colour'],
    ['an old estimate', { code: 'old_estimate' }, 'Old estimate, slice it again'],
    ['an unconfirmed estimate', { code: 'not_confirmed' }, 'Shape not checked'],
    ['no estimate', { code: 'no_estimate', plates: 2 }, 'No estimate for 2 plates'],
    [
      'an estimate that isn’t complete',
      { code: 'incomplete_estimate', plates: 1 },
      'The estimate for 1 plate isn’t complete',
    ],
    [
      'two estimates that aren’t complete',
      { code: 'incomplete_estimate', plates: 2 },
      'The estimates for 2 plates aren’t complete',
    ],
    [
      'the only spool never weighed',
      {
        code: 'never_weighed',
        material: 'PLA',
        colour_name: 'Sage',
        is_only_spool: true,
        spool: sage,
      },
      'The only sage PLA spool was never weighed',
    ],
    [
      'an unknown slot',
      {
        code: 'slot_unknown',
        material: 'PLA',
        colour_name: 'Orange',
        needed_g: '23',
        slot: { slot_kind: 'feeder', channel: 4 },
      },
      'No orange PLA spool with 23 g in the printer, but slot 4 is unknown',
    ],
    [
      'slots that the printer never named',
      {
        code: 'slot_unknown',
        material: 'PLA',
        needed_g: '23',
        slot: { slot_kind: 'unknown', channel: null },
      },
      'No PLA spool with 23 g in the printer, but its other slots are unknown',
    ],
    [
      'too few pieces of the only part',
      { code: 'too_few_pieces', pieces_held: 2, pieces_needed: 3 },
      'The plates hold 2 of the 3 pieces',
    ],
    [
      'too few pieces of one of several parts',
      { code: 'too_few_pieces', part_name: 'Drive rail', pieces_held: 2, pieces_needed: 3 },
      'The plates hold 2 of the 3 pieces of Drive rail',
    ],
    [
      'a running print',
      { ...inUse, print },
      '17 g needed. Two-tone label is still printing from Black A, and no other black spool has ' +
        'enough. Weigh it after the print, or confirm the print with its grams',
    ],
    [
      'a print that ended',
      { ...inUse, print: { ...print, end: 'ended' } },
      '17 g needed. Two-tone label used Black A and isn’t confirmed yet, and no other black ' +
        'spool has enough',
    ],
    [
      'a print that may still run',
      { ...inUse, print: { ...print, end: 'not_known' } },
      'Can’t say yet: Two-tone label may still be using Black A B-04.',
    ],
    ['a check that ran out of time', { code: 'check_ran_out' }, 'The check took too long'],
  ];

  it.each(cases)('says %s', (_, changes, sentence) => {
    expect(reasonSentence(reason(changes))).toBe(sentence);
  });
});

describe('shortfallSentence', () => {
  const shortfall = {
    plate: { plate_id: 'p', name: '', number: '06' },
    material: 'PETG',
    colour_name: 'Black',
    needed_g: '162',
    at_least: false,
  };
  const spool = { spool_id: 'b', label: 'Black B', code: null };

  it('names the plate, the spool and the shortfall', () => {
    const short = verdict({ shortfall: { ...shortfall, spool, short_g: '36' } });

    expect(shortfallSentence(short, false)).toBe('Plate 06 is 36 g short on Black B');
  });

  it('leaves the plate out for a model with one plate', () => {
    const short = verdict({
      plates_total: 1,
      distinct_plates: 1,
      shortfall: { ...shortfall, spool, short_g: '16', at_least: true },
    });

    expect(shortfallSentence(short, false)).toBe('At least 16 g short on Black B');
  });

  it('names the copy that falls short', () => {
    const short = verdict({ shortfall: { ...shortfall, spool, short_g: '12', copy: 3 } });

    expect(shortfallSentence(short, false)).toBe('Plate 06, copy 3 is 12 g short on Black B');
  });

  it('leaves the plate number out when one plate is printed several times', () => {
    const short = verdict({
      plates_total: 3,
      distinct_plates: 1,
      shortfall: { ...shortfall, spool, short_g: '12', copy: 3 },
    });

    expect(shortfallSentence(short, false)).toBe('Copy 3 is 12 g short on Black B');
  });

  it('says that there is no such spool, in the printer when only those count', () => {
    const none = verdict({ shortfall });

    expect(shortfallSentence(none, false)).toBe('No black PETG spool, 162 g needed');
    expect(shortfallSentence(none, true)).toBe('No black PETG spool in the printer, 162 g needed');
  });
});

describe('fitStatus', () => {
  const least = {
    spool: { spool_id: 'b', label: 'Black B', code: null },
    free_g: '18',
    needed_g: '17',
    left_g: '1',
  };
  const nutHolder = { part_id: 'n', name: 'Nut holder' };

  it('is amber with less than 5 g to spare', () => {
    expect(fitStatus(verdict({ least_left: least }))).toMatchObject({
      kind: 'warn',
      words: 'Fits, 1 g to spare',
    });
  });

  it('names what is left out', () => {
    expect(fitStatus(verdict({ left_out_optional: [nutHolder] })).words).toBe(
      'Fits without the nut holder',
    );
  });

  it('explains why an optional part was left out', () => {
    const answer = verdict({
      left_out_optional: [nutHolder],
      left_out_shortfall: {
        plate: { plate_id: 'p', name: '', number: '12' },
        material: 'PLA',
        colour_name: 'White',
        needed_g: '35',
        spool: { spool_id: 'w', label: 'White', code: null },
        short_g: '16',
        at_least: true,
      },
    });

    expect(fitStatus(answer).words).toBe(
      'Fits without the nut holder. Plate 12 is at least 16 g short on White',
    );
  });

  it('never says a plain "Fits" while colour-change waste is missing', () => {
    expect(fitStatus(verdict({ colour_change_waste_missing: true }))).toMatchObject({
      kind: 'warn',
      words: 'Fits, without colour-change waste',
    });
  });
});
