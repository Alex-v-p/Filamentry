import { KNOWN_REASONS, reasonFor } from './reason-words';

const TURNED_DOWN = ['empty_file', 'file_too_large', 'type_not_accepted', 'cut_off_stl'];

describe('reason words', () => {
  it.each(KNOWN_REASONS)('%s says what happened', (code) => {
    const reason = reasonFor(code, { limit: 1_000_000_000, measured: 1_400_000_000 });

    expect(reason.short.length).toBeGreaterThan(0);
    expect(reason.text.length).toBeGreaterThan(20);
    expect(reason.turnedDown).toBe(TURNED_DOWN.includes(code));
  });

  it('shows the size and the limit of a file that is too big', () => {
    const reason = reasonFor('file_too_large', { limit: 1_000_000_000, measured: 1_400_000_000 });

    expect(reason.text).toContain('It is 1.4 GB. The limit is 1 GB.');
  });

  it('leaves out numbers that are unknown', () => {
    expect(reasonFor('cut_off_stl', { limit: 2400, measured: null }).text).toBe(
      'It wasn’t stored. Download or copy it again.',
    );
  });

  it('offers review and a retry when a saved original has conflicting parts', () => {
    expect(reasonFor('model_changed')).toEqual({
      turnedDown: false,
      short: 'Parts need a look',
      text: 'The original is saved. Open the model to review its parts, then read the file again.',
    });
  });

  it('still says that an unknown code wasn’t read', () => {
    expect(reasonFor('something_new').text).toContain('add the file, without a shape');
  });
});
