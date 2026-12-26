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

function isSameTag(first: string, second: string): boolean {
  return first.trim().toLocaleLowerCase() === second.trim().toLocaleLowerCase();
}

/** As the owner's own tag. One that is there, also as a suggestion, keeps its place and spelling. */
export function withTag(tags: readonly TagView[], word: string): TagView[] {
  const own = { state: 'manual', proposal_id: null, origin: null, applied_by: null } as const;
  const isThere = tags.some((one) => isSameTag(one.tag, word));

  return isThere
    ? tags.map((one) => (isSameTag(one.tag, word) ? { ...one, ...own } : one))
    : [...tags, { tag: word.trim(), ...own }];
}

export function withoutTag(tags: readonly TagView[], word: string): TagView[] {
  return tags.filter((one) => !isSameTag(one.tag, word));
}
