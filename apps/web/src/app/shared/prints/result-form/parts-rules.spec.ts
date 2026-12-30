import { goodsForResult, partsProblem, resultAfterPart } from './parts-rules';

const parts = [
  { id: 'hood', copies: 1 },
  { id: 'rail', copies: 2 },
];

it('makes everything good with Good', () => {
  expect(goodsForResult('good', parts, {})).toEqual({ hood: 1, rail: 2 });
});

it('makes everything failed with Failed and Cancelled', () => {
  expect(goodsForResult('failed', parts, {})).toEqual({ hood: 0, rail: 0 });
  expect(goodsForResult('cancelled', parts, {})).toEqual({ hood: 0, rail: 0 });
});

it('leaves the parts with Partly good', () => {
  expect(goodsForResult('partly_good', parts, { hood: 1, rail: 2 })).toEqual({ hood: 1, rail: 2 });
});

it('empties all answers with Don’t know yet', () => {
  expect(goodsForResult('unknown', parts, { hood: 1, rail: 2 })).toEqual({
    hood: null,
    rail: null,
  });
});

it('quick rule 2 allows absent partial counts and refuses impossible ones', () => {
  expect(partsProblem('partly_good', parts, {})).toBeNull();
  expect(partsProblem('partly_good', parts, { hood: 1, rail: null })).toBeNull();
  expect(partsProblem('partly_good', parts, { hood: 1, rail: 1 })).toBeNull();
  expect(partsProblem('partly_good', parts, { rail: 3 })).toContain('0 to 2');
  expect(partsProblem('partly_good', parts, { rail: -1 })).toContain('0 to 2');
});

it('follows the parts: all good is Good, some Partly good, none Failed', () => {
  expect(resultAfterPart('failed', parts, { hood: 1, rail: 2 })).toBe('good');
  expect(resultAfterPart('good', parts, { hood: 1, rail: 1 })).toBe('partly_good');
  expect(resultAfterPart('good', parts, { hood: 0, rail: 0 })).toBe('failed');
});

it('keeps Cancelled with a good part', () => {
  expect(resultAfterPart('cancelled', parts, { hood: 1, rail: 0 })).toBe('cancelled');
});

it('keeps Don’t know yet until every part has an answer', () => {
  expect(resultAfterPart('unknown', parts, { hood: 1, rail: null })).toBe('unknown');
  expect(resultAfterPart('unknown', parts, { hood: 1, rail: 2 })).toBe('good');
});
