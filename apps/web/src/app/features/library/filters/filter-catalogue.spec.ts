import { question } from '../data/library-testing';
import { filterById, summaryOf } from './filter-catalogue';

describe('the words of a filter', () => {
  it('never shows the id of a tag or collection whose name isn’t known', () => {
    const { filters } = question({ tag: ['3f2a'], collection: ['9c1b'] });
    const unnamed = { tag: {}, collection: {} };

    expect(summaryOf(filterById('tag'), filters, unnamed)).toEqual(['Tags']);
    expect(summaryOf(filterById('collection'), filters, unnamed)).toEqual(['Collection']);
  });
});
