import { model, partInUse, standing } from '../data/library-testing';
import { gramsSource, lastResultWords, revisionThatFits } from './table-words';

describe('the columns of the list', () => {
  it('names the revision that fits, and says when none does yet or none was checked', () => {
    const fitting = model({
      proven: true,
      standing: standing({ in_use: [partInUse({ fit: 'fit_confirmed' })] }),
    });
    const failed = model({ standing: standing({ parts_failed: 1 }) });

    expect(revisionThatFits(fitting).words).toBe('Revision b');
    expect(revisionThatFits(failed).words).toBe('None yet');
    expect(revisionThatFits(model()).words).toBe('Not checked');
  });

  it('never lets a failed print pass for a printed one', () => {
    expect(lastResultWords('failed', 'failed')).toBe('failed');
    expect(lastResultWords(null, 'failed')).toBe('failed');
    expect(lastResultWords('partly_good', 'success')).toBe('partly good');
  });

  it('says where the grams come from, and nothing without grams', () => {
    const grams = {
      known_g: '12.5',
      is_complete: true,
      unknown_plates: [],
      pieces_not_counted: 0,
      waste_missing: false,
      source: 'last_print' as const,
    };

    expect(gramsSource(grams)).toBe('Used last time');
    expect(gramsSource({ ...grams, known_g: null })).toBeNull();
  });
});
