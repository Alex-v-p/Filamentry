import { TimePlace, tentativeTimes, timeText } from './tentative';

describe('tentative times', () => {
  it.each<[TimePlace, string]>([
    ['sentence', 'about 22:15'],
    ['end', 'about 22:15, tentative'],
    ['calendar', 'About 22:15 (tentative)'],
    ['fit', '22:15'],
  ])('writes a tentative time in a %s', (place, words) => {
    expect(timeText('22:15', true, place)).toBe(words);
    expect(timeText('22:15', false, place)).toBe('22:15');
  });

  it('keeps an unknown time unknown', () => {
    expect(timeText(null, true, 'sentence')).toBe('Unknown');
  });

  it('starts at the end of the first unsure plate', () => {
    expect(tentativeTimes([false, true, false])).toEqual([
      { start: false, end: false },
      { start: false, end: true },
      { start: true, end: true },
    ]);
    expect(tentativeTimes([false])).toEqual([{ start: false, end: false }]);
  });
});
