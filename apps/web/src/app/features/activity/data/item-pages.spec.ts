import { itemPage } from './item-pages';

describe('where a name in Activity leads', () => {
  it('is nowhere for a run of AI, which has no page', () => {
    expect(itemPage('ai_run', 'r1')).toBeNull();
  });

  it('is the page of a model', () => {
    expect(itemPage('model', 'm1')).toBe('/models/m1');
  });
});
