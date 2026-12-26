import { describe, expect, it } from 'vitest';

import type { Revision } from '../data/model-types';
import { revisionLine, revisionNote, shownRevisions } from './revision-words';

const NOW = Date.parse('2026-01-20T12:00:00Z');

function revision(change: Partial<Revision> = {}): Revision {
  return {
    id: 'b',
    added_at: '2026-01-12T12:00:00Z',
    prints: 0,
    last_print_material: null,
    note: null,
    plates: null,
    status: 'not_checked',
    ...change,
  } as Revision;
}

describe('a revision card', () => {
  it('leaves the material out without prints and says it is unknown with them', () => {
    expect(revisionLine(revision(), NOW)).not.toContain('material');
    expect(revisionLine(revision({ prints: 1 }), NOW)).toContain('material unknown');
  });

  it('shows the plates only where it has no note', () => {
    const plates = { count: 2, grams: { known_g: '32.5', is_complete: true } };

    expect(revisionNote(revision({ plates }))).toBe('2 plates, 32.50 g');
    expect(revisionNote(revision({ plates, note: 'Snug' }))).toBe('Snug');
  });

  it('folds after four and filters the ones that fit', () => {
    const revisions = [1, 2, 3, 4, 5].map((number) =>
      revision({ id: String(number), status: number > 3 ? 'fits' : 'not_checked' }),
    );

    expect(shownRevisions(revisions, 'all', false).hidden).toBe(1);
    expect(shownRevisions(revisions, 'all', true).shown).toHaveLength(5);
    expect(shownRevisions(revisions, 'fits', false).shown.map((one) => one.id)).toEqual(['4', '5']);
  });
});
