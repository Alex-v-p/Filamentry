import type { TagView } from '../data/model-types';

export const FIRST_SHOWN = 12;

export const MORE_PER_STEP = 8;

export interface TagGroups {
  /** The owner's tags and the accepted ones, in the order they were added. */
  kept: TagView[];

  suggested: TagView[];
}

export function tagGroups(tags: readonly TagView[]): TagGroups {
  return {
    kept: tags.filter((tag) => tag.state !== 'suggested' && tag.state !== 'rejected'),
    suggested: tags.filter((tag) => tag.state === 'suggested'),
  };
}

export function isAddedByAi(tag: TagView): boolean {
  return tag.applied_by === 'automatic';
}
