import { facts, model, partInUse, standing } from '../data/library-testing';
import { statusLine } from './status-line';

const NOW = Date.parse('2026-01-15T17:16:00Z');

const words = (changes: Parameters<typeof standing>[0], groups: Parameters<typeof facts>[0] = {}) =>
  statusLine(model({ standing: standing(changes) }), facts(groups), { nowMs: NOW })?.words;

const trouble = (kind: 'failed' | 'poor_fit', next: string | null = null) => ({
  in_use: [
    partInUse({
      revision_label: 'b',
      trouble: {
        kind,
        revision_id: 'revision-1',
        revision_label: 'r1',
        next_revision_label: next,
      },
    }),
  ],
});

const shortNames = {
  in_use: [
    partInUse({
      trouble: {
        kind: 'failed',
        revision_id: 'revision-1',
        revision_label: 'a',
        next_revision_label: 'b',
      },
    }),
  ],
};

describe('statusLine of a model with one part', () => {
  const plan = { next_start_at: '2026-01-15T18:16:00Z', has_started: false };

  it.each([
    ['an unreadable file', { unreadable_file: true }, {}, 'Add the file again'],
    [
      'a folder out of reach',
      {},
      { offlineSince: '2026-01-14T08:00:00Z' },
      'Folder offline since 14 Jan',
    ],
    ['a damaged mesh', { has_holes: true }, {}, 'The mesh has holes'],
    ['an import under way', {}, { beingAdded: true }, 'Being added'],
    ['a running print', {}, { running: 24 }, 'Printing, 24 %'],
    ['a running print without progress', {}, { running: null }, 'Printing'],
    ['the plan', {}, { plan }, 'Planned tonight at 19:16'],
    ['a plan without a known time', {}, { plan: { ...plan, next_start_at: null } }, 'Planned'],
    [
      'a fit of the revision in use',
      { in_use: [partInUse({ fit: 'fit_confirmed' })] },
      {},
      'Revision b fits',
    ],
    ['a failure with a newer revision', trouble('failed', 'r2'), {}, 'r1 failed, r2 not tested'],
    ['a failure without one', trouble('failed'), {}, 'Last print failed'],
    ['a poor fit', trouble('poor_fit'), {}, 'r1 fits poorly'],
    ['no file', { has_file: false }, {}, 'No file saved yet'],
    ['good prints', { good_prints: 3 }, {}, 'Printed 3 times'],
    ['prints to confirm', {}, { toConfirm: 2 }, '2 prints to confirm'],
    ['a partly good print', { last_result: 'partly_good' as const }, {}, 'Partly good print'],
    ['a cancelled print', { last_result: 'cancelled' as const }, {}, 'Last print cancelled'],
    [
      'the same bytes as an older model',
      { same_file_as: [{ model_id: 'older', model_name: 'Older', collections: ['Tests'] }] },
      {},
      'Same file as in Tests',
    ],
    [
      'a print of unknown result, never "Not printed yet"',
      { last_result: 'unknown' as const },
      {},
      '1 print to confirm',
    ],
    ['a failure with short names', shortNames, {}, 'Revision a failed, revision b not tested'],
    [
      'the same bytes as a model without a collection',
      { same_file_as: [{ model_id: 'older', model_name: 'Older', collections: [] }] },
      {},
      'Same file as Older',
    ],
    ['nothing else', {}, {}, 'Not printed yet'],
  ])('says so for %s', (_case, changes, groups, expected) => {
    expect(words(changes, groups)).toBe(expected);
  });

  it('stays grey while the facts come, never "Not printed yet" too early', () => {
    expect(statusLine(model(), { state: 'loading' }, { nowMs: NOW })).toBeNull();
  });

  it('says the status is unknown when the facts failed', () => {
    const state = statusLine(model(), { state: 'failed' }, { nowMs: NOW });

    expect(state?.words).toBe('Status unknown');
  });
});

describe('statusLine of a model with several parts', () => {
  const several = { needed_parts: 7, has_file: true };

  it.each([
    [
      'only optional parts',
      { needed_parts: 0, in_use: [partInUse({ kind: 'optional' })] },
      'No needed parts',
    ],
    ['every part fitting', { ...several, parts_fitting: 7 }, 'All parts fit'],
    ['a failed part', { ...several, parts_failed: 1 }, '1 part failed'],
    [
      'a failure of unknown parts',
      { ...several, failed_unknown_contents: true },
      'Last print failed',
    ],
    ['poor fits', { ...several, parts_poor_fit: 2 }, '2 parts fit poorly'],
    ['no file', { ...several, has_file: false }, 'No file saved yet'],
    ['some printed', { ...several, good_prints: 1, parts_printed: 3 }, '3 of 7 parts printed'],
    [
      'some printed and an unknown plate',
      { ...several, good_prints: 1, parts_printed: 3, plates_unknown_contents: 1 },
      '3 of 7 parts printed, unknown for 1 plate',
    ],
    [
      'all printed, pieces missing',
      { ...several, good_prints: 1, parts_printed: 7, pieces_missing: true },
      'All parts printed at least once',
    ],
    [
      'a print of unknown parts only',
      { ...several, plates_unknown_contents: 1 },
      'Printed, parts unknown',
    ],
    ['only prints that count for nothing', { ...several, good_prints: 1 }, '0 of 7 parts printed'],
    ['no print at all', several, 'Not printed yet'],
  ])('says so for %s', (_case, changes, expected) => {
    expect(words(changes)).toBe(expected);
  });
});
