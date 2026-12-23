import { readColour } from './colour';

describe('readColour', () => {
  it('takes a code with or without #, in any case', () => {
    expect(readColour({ name: ' Sage ', code: '93ad8c' })).toEqual({
      value: { name: 'Sage', hex: '#93AD8C' },
      mistakes: [],
    });
  });

  it('is unknown only when both parts are empty', () => {
    expect(readColour({ name: '', code: ' ' })).toEqual({ value: null, mistakes: [] });
    expect(readColour({ name: 'Sage', code: '' }).mistakes).toMatchObject([{ part: 'code' }]);
    expect(readColour({ name: '', code: '#93AD8C' }).mistakes).toMatchObject([{ part: 'name' }]);
  });

  it('refuses a wrong code and a name over 40 characters', () => {
    const { mistakes } = readColour({ name: 'x'.repeat(41), code: '#2F5G' });

    expect(mistakes.map(({ part }) => part)).toEqual(['name', 'code']);
  });
});
