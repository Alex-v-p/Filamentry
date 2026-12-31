import { settingsView } from '../testing';
import { countChanges, valuesOf } from './planning-values';

describe('planning values', () => {
  it('counts one for every changed field and every added or removed line of hours', () => {
    const saved = valuesOf(settingsView());
    const typed = {
      ...saved,
      weekday: [...saved.weekday, { from: '07:00', to: '08:00' }],
      weekend: [{ from: '09:00', to: '12:00' }],
      swapMin: 20,
    };

    expect(countChanges(saved, typed)).toBe(3);
    expect(countChanges(saved, { ...saved })).toBe(0);
  });

  it('counts one when the first of two lines is removed', () => {
    const lines = [
      { start: '07:00', end: '08:00' },
      { start: '18:00', end: '23:00' },
    ];
    const saved = valuesOf(settingsView({ weekday_hours: lines }));

    expect(countChanges(saved, { ...saved, weekday: saved.weekday.slice(1) })).toBe(1);
  });
});
