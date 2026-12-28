import { BUILT_PAGES } from '../../../core/shell/built-pages';
import { itemPage } from './item-pages';

describe('where a name in Activity leads', () => {
  it('links to AI run details in this version', () => {
    expect(itemPage('ai_run', 'r1')).toBe('/ai/runs/r1');
  });

  it('leaves the name as text if the run page is switched off', () => {
    const built = BUILT_PAGES.aiRuns;
    BUILT_PAGES.aiRuns = false;

    try {
      expect(itemPage('ai_run', 'r1')).toBeNull();
    } finally {
      BUILT_PAGES.aiRuns = built;
    }
  });

  it('is the page of a model', () => {
    expect(itemPage('model', 'm1')).toBe('/models/m1');
  });
});
