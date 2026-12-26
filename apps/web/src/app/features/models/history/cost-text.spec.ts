import { describe, expect, it } from 'vitest';

import { formatMoney } from '../../../shared/ui/numbers';
import { costText } from './cost-text';

const cost = (amount: string | null, isMinimum = false) =>
  costText({ cost: amount, cost_is_minimum: isMinimum }, formatMoney);

describe('the cost of a print', () => {
  it('is never shown as nothing when it is unknown', () => {
    expect(cost(null)).toBe('Unknown');
    expect(cost('0.001')).toBe('Less than € 0.01');
  });

  it('never says nothing for a part of a cent, also when another part is missing', () => {
    expect(cost('0.003', true)).toBe('Unknown');
    expect(cost('0')).toBe('No cost');
  });

  it('says about, or at least when a part is missing', () => {
    expect(cost('0.279')).toBe('About € 0.28');
    expect(cost('0.20', true)).toBe('At least € 0.20');
  });
});
