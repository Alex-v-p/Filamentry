import { describe, expect, it } from 'vitest';

import { measuredBody, parseSide } from './measured';
import { comparedWith, sizeInUnit } from './unit-values';

describe('a file without a unit', () => {
  it('gives a size per unit', () => {
    expect(sizeInUnit([25, 27, 12], 'inch')?.size).toBe('635 × 686 × 305 mm');
    expect(sizeInUnit(null, 'mm')).toBeNull();
  });

  it('compares by the largest side and stays silent above a metre', () => {
    expect(comparedWith(27)).toContain('wine cork');
    expect(comparedWith(1200)).toBeNull();
  });
});

describe('measured sides', () => {
  it('takes a point or a comma and refuses nothing and zero', () => {
    expect(parseSide('12,5')).toBe(12.5);
    expect(parseSide('0')).toBeNull();
    expect(parseSide('-3')).toBeNull();
    expect(parseSide('10001')).toBeNull();
  });

  it('keeps an unmeasured side unknown', () => {
    expect(measuredBody({ x: '12,5', y: '', z: '' })).toEqual({ x: '12.5', y: null, z: null });
    expect(measuredBody({ x: '', y: '', z: '' })).toBeNull();
  });
});
