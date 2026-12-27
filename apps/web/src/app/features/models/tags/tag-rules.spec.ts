import { describe, expect, it } from 'vitest';

import type { TagView } from '../data/model-types';
import { tagGroups } from './tag-rules';

function tag(name: string, state: TagView['state']): TagView {
  return { tag: name, state } as TagView;
}

describe('tags of a model', () => {
  it('keeps suggestions apart and leaves rejected ones out', () => {
    const groups = tagGroups([
      tag('cab', 'manual'),
      tag('pyramid', 'suggested'),
      tag('desk', 'rejected'),
      tag('lan', 'accepted'),
      tag('net', 'locked'),
    ]);

    expect(groups.kept.map((one) => one.tag)).toEqual(['cab', 'lan', 'net']);
    expect(groups.suggested.map((one) => one.tag)).toEqual(['pyramid']);
  });
});
