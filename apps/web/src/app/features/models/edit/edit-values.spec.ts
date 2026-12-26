import { describe, expect, it } from 'vitest';

import type { ModelHead } from '../data/model-types';
import { addName, editBody, editValues, sameNames } from './edit-values';

function model(links: string[]): ModelHead {
  return {
    name: 'Sleeve',
    description: null,
    other_names: [],
    collections: [],
    tags: [
      { tag: 'cab', state: 'manual' },
      { tag: 'pyramid', state: 'suggested' },
    ],
    links: links.map((url) => ({ url })),
    creator: null,
    licence: null,
    notes: null,
  } as unknown as ModelHead;
}

describe('the form "Edit"', () => {
  it('holds the tags that are on the model, not the suggestions', () => {
    expect(editValues(model([])).tags).toEqual(['cab']);
  });

  it('leaves the link out when the model has several', () => {
    const values = editValues(model(['https://a.example', 'https://b.example']));

    expect('link' in editBody(values, 'basis', true)).toBe(false);
  });

  it('removes the one link when the field is emptied, and sends unknown as nothing', () => {
    const body = editBody({ ...editValues(model([])), link: ' ' }, 'basis', false);

    expect(body.link).toBeNull();
    expect(body.description).toBeNull();
  });

  it('does not add a name twice and ignores the order', () => {
    expect(addName(['Cab'], ' cab ')).toEqual(['Cab']);
    expect(sameNames(['a', 'b'], ['b', 'a'])).toBe(true);
  });
});
