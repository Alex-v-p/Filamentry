import { question } from '../data/library-testing';
import { countingRules } from './counting-rules';

describe('countingRules', () => {
  it('doesn’t use "unknown" as the name of a colour or material', () => {
    const { filters } = question({ maxg: '50', colour: ['unknown'], material: ['PETG'] });

    expect(countingRules(filters).join(' ')).not.toContain('unknown');
  });
});
