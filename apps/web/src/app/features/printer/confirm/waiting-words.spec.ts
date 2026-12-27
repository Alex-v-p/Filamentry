import { Reason, Waiting, acceptSentence, acceptWords, reasonText } from './waiting-words';

const SPOOL = {
  spool_id: 'black',
  label: 'Black A',
  code: 'B-04',
  material: 'PETG',
  colour_name: 'Black',
  colour_hex: '#000000',
};

const PRINT = {
  lines: [{ spool: SPOOL, before_g: '10.000', suggested_g: '21.540' }],
  attempt: { usage_lines: [{ spool_id: 'black', grams: '9.000' }] },
} as unknown as Waiting;

describe('why a print needs a number', () => {
  const cases: [Reason, string][] = [
    ['result_not_known', 'Result not known yet'],
    ['still_printing', 'Still printing'],
    ['same_print', 'Maybe the same as another print'],
    ['merged', 'Merged, confirm it once more'],
    ['part_not_recognised', 'A part isn’t recognised'],
    ['spool_unknown', 'Spool unknown'],
    ['spool_changed', 'Spool changed during the print'],
    ['weighed_in_between', 'Weighed in between'],
    ['no_estimate', 'No estimate'],
    ['estimate_old', 'The estimate is old'],
    ['estimate_not_confirmed', 'The estimate isn’t confirmed'],
    ['more_than_left', 'More than Black A should hold'],
    ['spool_still_open', 'Black A is done, 9 g'],
    ['not_confirmed', 'Not confirmed yet'],
  ];

  for (const [reason, words] of cases) {
    it(`says "${words}" for ${reason}`, () => {
      expect(reasonText(reason, PRINT)).toBe(words);
    });
  }
});

describe('accepting the estimates', () => {
  it('names what comes off, what was weighed and what is released', () => {
    const amount = { spool: SPOOL, grams: '21.540' };

    expect(acceptSentence([amount], [SPOOL], [{ spool: SPOOL, grams: '27.000' }])).toBe(
      'Takes 21.54 g off Black A. Black A was weighed after it, nothing comes off. ' +
        'Releases 27 g on Black A.',
    );
  });

  it('counts the prints in its words', () => {
    expect(acceptWords(1).go).toBe('Accept it');
    expect(acceptWords(2).title).toBe('Accept 2 estimates?');
    expect(acceptWords(5).go).toBe('Accept all 5');
  });
});
