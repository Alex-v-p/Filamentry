import { dayWords, sizeText } from './words';

const NOW = Date.parse('2026-01-15T18:00:00+01:00');

describe('sizes of storage', () => {
  it.each([
    [0, '0 MB'],
    [400_000, 'Less than 1 MB'],
    [412_000_000, '412 MB'],
    [1_500_000_000, '1.5 GB'],
    [182_000_000_000, '182 GB'],
  ])('writes %d bytes as “%s”', (bytes, text) => {
    expect(sizeText(bytes)).toBe(text);
  });
});

describe('days of backups', () => {
  it.each([
    ['2026-01-15T03:00:00+01:00', 'today'],
    ['2026-01-14T23:30:00+01:00', 'yesterday'],
    ['2026-01-13T03:00:00+01:00', '13 January'],
    ['2025-12-30T03:00:00+01:00', '30 December 2025'],
  ])('writes %s as “%s”', (at, text) => {
    expect(dayWords(at, NOW)).toBe(text);
  });
});
