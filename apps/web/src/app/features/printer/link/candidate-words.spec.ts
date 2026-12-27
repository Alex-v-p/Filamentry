import { Candidate, candidateSentence, factRows } from './candidate-words';

const CANDIDATE = {
  name: 'matches',
  colours: 'matches',
  time: 'differs',
  file: 'unknown',
} as Candidate;

describe('the facts of a candidate', () => {
  it('says what matches first, then what differs or is unknown', () => {
    expect(candidateSentence(CANDIDATE)).toBe(
      'Not certain: the name and the colours match. The time differs. The file is unknown.',
    );
  });

  it('keeps the four facts in one order', () => {
    expect(factRows(CANDIDATE).map((row) => row.label)).toEqual([
      'Name',
      'Colours',
      'Time',
      'File',
    ]);
  });
});
