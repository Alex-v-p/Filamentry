import { model, partInUse, standing } from '../data/library-testing';
import { gramsSource, lastResultWords, revisionThatFits } from './table-words';

/** What the newest bad revision, r1, says about its part. */
const trouble = (kind: 'failed' | 'poor_fit', next: string | null) => ({
  kind,
  revision_id: 'revision-0',
  revision_label: 'r1',
  next_revision_label: next,
});

describe('the columns of the list', () => {
  it('names the revision that fits, and says when none does yet or none was checked', () => {
    const fitting = model({
      proven: true,
      standing: standing({ in_use: [partInUse({ fit: 'fit_confirmed' })] }),
    });
    const failed = model({
      standing: standing({
        parts_failed: 1,
        in_use: [partInUse({ has_failed: true, trouble: trouble('failed', null) })],
      }),
    });

    expect(revisionThatFits(fitting).words).toBe('Revision b');
    expect(revisionThatFits(failed).words).toBe('None yet');
    expect(revisionThatFits(model()).words).toBe('Not checked');
  });

  it('names no revision when the owner uses another one than the one that fits', () => {
    const fitting = model({
      proven: true,
      standing: standing({ in_use: [partInUse({ revision_label: 'c', fit: 'untested' })] }),
    });

    expect(revisionThatFits(fitting)).toMatchObject({ kind: 'ok', words: 'Fits' });
  });

  it('says "None yet" when an earlier revision failed and the one in use is not tested', () => {
    const rail = model({
      standing: standing({
        in_use: [partInUse({ revision_label: 'r2', trouble: trouble('failed', 'r2') })],
      }),
    });

    expect(revisionThatFits(rail).words).toBe('None yet');
  });

  it('leaves out the trouble of a part that has a fitting revision', () => {
    const halfChecked = model({
      standing: standing({
        needed_parts: 2,
        in_use: [
          partInUse({ fit: 'fit_confirmed', trouble: trouble('failed', null) }),
          partInUse({ part_id: 'part-2' }),
        ],
      }),
    });

    expect(revisionThatFits(halfChecked).words).toBe('Not checked');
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
