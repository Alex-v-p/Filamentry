import { BUILT_PAGES } from '../../../core/shell/built-pages';
import { itemPage } from './item-pages';

describe('where a name in Activity leads', () => {
  it('is nowhere for a run of AI, which has no page', () => {
    expect(itemPage('ai_run', 'r1')).toBeNull();
  });

  it('is the answer of AI once its page is switched on', () => {
    BUILT_PAGES.aiRuns = true;

    try {
      expect(itemPage('ai_run', 'r1')).toBe('/ai/runs/r1');
    } finally {
      BUILT_PAGES.aiRuns = false;
    }
  });

  it('is the page of a model', () => {
    expect(itemPage('model', 'm1')).toBe('/models/m1');
  });
});
