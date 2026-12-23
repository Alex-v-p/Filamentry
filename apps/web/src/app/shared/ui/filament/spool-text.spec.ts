import { spoolText } from './spool-text';

describe('spoolText', () => {
  it('says the grams and what is reserved', () => {
    expect(spoolText({ onSpoolGrams: '584', reservedGrams: '564.2', colour: '#fff' })).toBe(
      '584 g, 565 g reserved',
    );
    expect(spoolText({ onSpoolGrams: '612', reservedGrams: '0', colour: '#fff' })).toBe('612 g');
  });

  it('says what is unknown instead of writing 0', () => {
    expect(spoolText({ onSpoolGrams: null, reservedGrams: null, colour: null })).toBe(
      'Not weighed, reserved unknown, Colour unknown',
    );
  });
});
