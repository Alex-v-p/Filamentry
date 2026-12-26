import { model } from '../data/library-testing';
import { avoidText, lastPrintText, whyItMatches } from './match-rows';

describe('the rows under a clear match', () => {
  it('marks the matched words in every sentence', () => {
    const why = whyItMatches([
      { field: 'name', text: 'Split sleeve', ranges: [{ start: 0, end: 5 }] },
      { field: 'alias', text: 'network cable', ranges: [{ start: 0, end: 7 }] },
    ])!;

    expect(why.ranges.map((range) => why.text.slice(range.start, range.end))).toEqual([
      'Split',
      'network',
    ]);
  });

  it('leaves out a row that has nothing to say', () => {
    expect(whyItMatches([])).toBeNull();
    expect(lastPrintText(model(), String, String)).toBeNull();
    expect(avoidText(model())).toBeNull();
  });

  it('never turns unknown grams of the last print into a number', () => {
    const printed = model({
      last_print: {
        attempt_id: 'a1',
        colour_name: 'Black',
        copies: null,
        copies_failed: null,
        copies_good: null,
        duration_s: null,
        finished_at: '2026-01-12T10:00:00Z',
        grams: null,
        grams_provenance: null,
        material: 'PETG',
        notes: null,
        outcome: 'success',
        plate_grams: null,
        printer_name: null,
        revision_id: null,
        simulated: false,
      },
    });

    expect(
      lastPrintText(
        printed,
        () => '12 January',
        (grams) => grams,
      ),
    ).toBe('12 January, black PETG');
  });

  const row = {
    part_name: null,
    revision_label: 'a',
    kind: 'poor_fit' as const,
    note: 'Lip did not sit flat.',
    note_says_why: true,
  };

  it('gives the reason as the owner wrote it', () => {
    expect(avoidText(model({ avoid: [row] }))).toBe('Revision a: Lip did not sit flat');
  });

  it('still says what was wrong when the note may only describe the revision', () => {
    const described = { ...row, note: '2 mm chamfer added', note_says_why: false };

    expect(avoidText(model({ avoid: [described] }))).toBe(
      'Revision a fits poorly: 2 mm chamfer added',
    );
  });

  it('names the part and the revision as the status line does, without a note', () => {
    const failed = { ...row, kind: 'failed' as const, note: null, note_says_why: false };
    const rail = model({
      avoid: [
        { ...failed, revision_label: 'r1' },
        { ...failed, part_name: 'Lid', revision_label: '1' },
      ],
    });

    expect(avoidText(rail)).toBe('r1 failed. Lid, revision 1 failed');
  });
});
