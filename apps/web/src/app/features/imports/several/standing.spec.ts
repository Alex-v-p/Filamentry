import type { ImportDetail } from '../../add/data/import-types';
import { standingOf } from './review-several-page';

function detail(changes: Record<string, unknown>): ImportDetail {
  return {
    status: 'ready',
    next_question: null,
    review: { can_save: true, parts: [] },
    ...changes,
  } as unknown as ImportDetail;
}

describe('standing in Review several', () => {
  it('counts only a file that can be added as it is', () => {
    expect(standingOf(detail({}), false)).toBe('ready');
    expect(standingOf(detail({ next_question: { code: 'same_file' } }), false)).toBe(
      'answer_first',
    );
    expect(standingOf(detail({ review: null }), false)).toBe('answer_first');
  });

  it('sends a file with two or more parts to its own page', () => {
    const parts = detail({ review: { can_save: true, parts: [{}, {}] } });

    expect(standingOf(parts, false)).toBe('answer_first');
    expect(standingOf(parts, true)).toBe('ready');
  });

  it('drops a file that was added elsewhere', () => {
    expect(standingOf(detail({ status: 'added' }), false)).toBe('gone');
    expect(standingOf(null, false)).toBe('loading');
  });
});
