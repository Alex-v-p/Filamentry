import { type PiecesQuestion, answersFor, askedPieces, firstAnswerText } from './older-pieces';

function question(part: string, pieces: number, revision: string, isInUse = true): PiecesQuestion {
  return {
    model_id: 'model',
    model_name: 'NAS enclosure',
    revision_id: revision,
    part_name: part,
    revision_label: '1',
    is_in_use: isInUse,
    pieces,
  };
}

describe('older pieces', () => {
  it('asks once about the revision in use and apart about an earlier one', () => {
    const asked = askedPieces([
      question('Frame', 1, 'a'),
      question('Drive rail', 2, 'b'),
      question('Rear sleeve', 1, 'c', false),
    ]);

    expect(asked.map((one) => one.text)).toEqual([
      'You already printed 1 Frame and 2 Drive rail. Do they count for this build?',
      'You already printed 1 Rear sleeve of revision 1',
    ]);
    expect(firstAnswerText(2)).toBe(
      'First answer the 2 questions about pieces you already printed.',
    );
  });

  it('sends only what was answered, with the numbers that were shown', () => {
    const asked = askedPieces([question('Frame', 1, 'a'), question('Rear sleeve', 1, 'c', false)]);

    expect(answersFor(asked, { 'in-use': false })).toEqual([
      { revision_id: 'a', use_them: false, offered: 1 },
    ]);
  });
});
