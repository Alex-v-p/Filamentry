import { Part, partStatus, splitRefusal } from './part-words';

function partOf(change: Partial<Part>): Part {
  return { good_pieces: 0, failed_prints: 0, has_unknown_prints: false, ...change } as Part;
}

describe('part words', () => {
  it('never shows an unknown number of pieces as none', () => {
    expect(partStatus(partOf({ good_pieces: null }))).toBe('Printed, parts unknown');
    expect(partStatus(partOf({ has_unknown_prints: true }))).toBe('Printed, parts unknown');
    expect(partStatus(partOf({}))).toBe('Not printed yet');
  });

  it('counts good pieces before failures', () => {
    expect(partStatus(partOf({ good_pieces: 1, failed_prints: 2 }))).toBe('1 good piece');
    expect(partStatus(partOf({ failed_prints: 2 }))).toBe('Failed twice');
  });

  it('shows the known failure of a part even when other prints had unknown contents', () => {
    expect(partStatus(partOf({ failed_prints: 1, has_unknown_prints: true }))).toBe('Failed once');
  });

  it('offers splitting only for a part on several plates without a print', () => {
    expect(splitRefusal(partOf({}), 4)).toBeNull();
    expect(splitRefusal(partOf({}), 1)).not.toBeNull();
    expect(splitRefusal(partOf({ good_pieces: null }), 4)).not.toBeNull();
  });
});

it('uses the last result on opening the part without another tap', () => {
  const counts = partOf({ good_pieces: null, failed_prints: 1 });
  const good = { ...counts, last_result: 'good' };
  expect(partStatus(good)).toBe('Last print good');
  const failed = { ...counts, good_pieces: 2, last_result: 'failed' };
  expect(partStatus(failed)).toBe('Last print failed');
});
