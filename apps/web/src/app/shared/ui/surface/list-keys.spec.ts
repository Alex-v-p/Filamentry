import { nextIndex, plainText } from './list-keys';

const names = ['PETG', 'PLA', 'ABS', 'Élan'];

describe('the keys of a list', () => {
  it.each([
    ['ArrowDown', 0, 1],
    ['ArrowDown', 3, 0],
    ['ArrowDown', -1, 0],
    ['ArrowUp', 0, 3],
    ['ArrowUp', 2, 1],
    ['ArrowUp', -1, 3],
    ['Home', 2, 0],
    ['End', 0, 3],
    ['p', 0, 1],
    ['p', 1, 0],
    ['P', 2, 0],
    ['e', 0, 3],
    ['z', 0, null],
    ['Enter', 0, null],
  ])('%s on row %s leads to %s', (key, current, expected) => {
    expect(nextIndex({ key }, current, names)).toBe(expected);
  });

  it('leaves shortcuts and empty lists alone', () => {
    expect(nextIndex({ key: 'p', ctrlKey: true }, 0, names)).toBeNull();
    expect(nextIndex({ key: 'ArrowDown' }, 0, [])).toBeNull();
  });
});

it('compares without capitals and accents', () => {
  expect(plainText(' Crème Brûlée ')).toBe('creme brulee');
});
