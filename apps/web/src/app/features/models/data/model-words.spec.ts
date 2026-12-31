import { describe, expect, it } from 'vitest';

import {
  ARCHIVE_REASONS,
  DELETE_REASONS,
  PRINT_REASONS,
  REVISION_STATUS,
  plateGramsText,
  printButtonText,
  sizeWords,
} from './model-words';
import type { ModelPageView, SizeView } from './model-types';

function page(change: Partial<ModelPageView>): ModelPageView {
  return {
    button: 'print_again',
    shown: 'b',
    in_use: 'b',
    revisions: [
      { id: 'a', label: 'a' },
      { id: 'b', label: 'b' },
    ],
    ...change,
  } as ModelPageView;
}

function size(change: Partial<SizeView>): SizeView {
  return {
    value: { x: '25.000', y: '27.000', z: '12.000' },
    origin: 'file',
    per_plate: [],
    ...change,
  } as SizeView;
}

describe('words for the codes of the server', () => {
  it.each(['fits', 'poor_fit', 'print_failed', 'not_checked'] as const)('names %s', (status) => {
    expect(REVISION_STATUS[status].words).not.toBe('');
  });

  it.each(['has_prints', 'printing_now', 'planned', 'last_revision', 'no_revision'] as const)(
    'says why deleting is off: %s',
    (code) => {
      expect(DELETE_REASONS[code]).toBeTruthy();
    },
  );

  it.each(['archived', 'no_revision', 'no_file'] as const)(
    'says why printing is off: %s',
    (code) => {
      expect(PRINT_REASONS[code]).toBeTruthy();
    },
  );

  it.each(['printing_now', 'planned'] as const)('says why archiving is off: %s', (code) => {
    expect(ARCHIVE_REASONS[code]).toBeTruthy();
  });
});

describe('the print button', () => {
  it('names the revision in use when another one is shown', () => {
    expect(printButtonText(page({ shown: 'a' }))).toBe('Print revision b again');
    expect(printButtonText(page({ shown: 'a', button: 'plan_a_print' }))).toBe('Plan revision b');
  });

  it('is plain when the revision in use is shown, and absent for several parts', () => {
    expect(printButtonText(page({}))).toBe('Print again');
    expect(printButtonText(page({ button: null }))).toBeNull();
  });
});

describe('sizes and grams', () => {
  it('keeps an unknown size unknown', () => {
    expect(sizeWords(size({ value: null }), null).value).toBe('Unknown');
    expect(sizeWords(null, null).value).toBe('Unknown');
  });

  it('says that millimetres are assumed', () => {
    expect(sizeWords(size({ origin: 'assumed_mm' }), null).note).toContain('Assumed mm');
  });

  it('never reads unknown grams as zero', () => {
    expect(plateGramsText({ known_g: null, is_complete: false })).toBe('grams unknown');
    expect(plateGramsText({ known_g: '12.5', is_complete: false })).toBe('at least 12.50 g');
  });
});
