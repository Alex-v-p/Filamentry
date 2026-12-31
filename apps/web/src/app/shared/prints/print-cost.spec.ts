import { printCostText } from './print-cost';

describe('printCostText', () => {
  it('says about, with the amount rounded to cents', () => {
    expect(printCostText('0.279273')).toBe('about € 0.28');
    expect(printCostText('0.005')).toBe('about € 0.01');
    expect(printCostText('1234.50')).toBe('about € 1,234.50');
  });

  it('says less than a cent below half a cent', () => {
    expect(printCostText('0.0049')).toBe('less than € 0.01');
  });

  it('says unknown, never zero, without a cost', () => {
    expect(printCostText(null)).toBe('Unknown');
    expect(printCostText(undefined)).toBe('Unknown');
    expect(printCostText('0.004', true)).toBe('Unknown');
  });

  it('says at least when a part of the print is unknown', () => {
    expect(printCostText('0.20', true)).toBe('at least € 0.20');
  });
});
