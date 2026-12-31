import { Verdict, differenceWords, stateWords, verdictLines } from './figure-words';

const verdict = (changes: Partial<Verdict>): Verdict => ({
  state: 'old',
  reason: null,
  differences: [],
  not_checked: [],
  missing_in_both: [],
  not_compared: [],
  by_date: null,
  shape_reading: 'read',
  has_project: true,
  ...changes,
});

const difference = (row: string, now: string | null = null, madeFor: string | null = null) => ({
  row,
  now,
  made_for: madeFor,
  key: null,
});

describe('figure words', () => {
  it('names the two values of a difference', () => {
    expect(differenceWords(difference('infill', '25 %', '15 %'))).toBe('Infill 25 %, was 15 %');
    expect(differenceWords(difference('speeds', '1', '2'))).toBe('Speed profile changed');
    expect(differenceWords(difference('walls'))).toBe('Walls changed');
  });

  it('shows two differences and counts the rest', () => {
    const lines = verdictLines(
      verdict({
        differences: ['shape', 'infill', 'walls', 'flow'].map((row) => difference(row)),
      }),
    );

    expect(lines).toEqual(['The shape changed, Infill changed and 2 more. Slice it again.']);
  });

  it('says what could not be checked and what neither file says', () => {
    const lines = verdictLines(
      verdict({
        state: 'not_confirmed',
        not_checked: ['infill', 'walls', 'flow', 'ironing'],
        missing_in_both: ['ironing'],
      }),
    );

    expect(lines).toEqual([
      'Couldn’t check: infill, walls, flow and 1 more.',
      'Neither file says its ironing.',
    ]);
  });

  it('has its own words for every state', () => {
    expect(stateWords('not_confirmed').word).toBe('Not confirmed yet');
    expect(stateWords('current').word).toBe('Estimated');
  });
});
