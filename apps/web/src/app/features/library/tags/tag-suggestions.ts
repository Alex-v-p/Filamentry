/** What the tag field offers while typing (D1, "Adding a tag"). */
import type { components } from '../../../core/api/generated/api';

export type TagInfo = components['schemas']['TagInfo'];

export interface TagSuggestion {
  name: string;

  /** How many models have it; null for a tag that doesn't exist yet. */
  models: number | null;
}

const MOST_SUGGESTIONS = 6;

export const LONGEST_TAG = 40;

export const TAG_TOO_LONG = `A tag has at most ${LONGEST_TAG} characters. Put longer text in the notes.`;

export function isTooLong(word: string): boolean {
  return word.trim().length > LONGEST_TAG;
}

export function sameTag(first: string, second: string): boolean {
  return first.toLocaleLowerCase('nl') === second.toLocaleLowerCase('nl');
}

/** Existing tags first, those that start with the word before the others, then "Add “word”". */
export function tagSuggestions(
  typed: string,
  tags: readonly TagInfo[],
  added: readonly string[],
): TagSuggestion[] {
  const word = typed.trim().toLocaleLowerCase('nl');

  if (!word) {
    return [];
  }

  const open = tags.filter((tag) => !added.some((name) => sameTag(name, tag.name)));
  const starts = open.filter((tag) => tag.name.toLocaleLowerCase('nl').startsWith(word));
  const contains = open.filter(
    (tag) => !starts.includes(tag) && tag.name.toLocaleLowerCase('nl').includes(word),
  );
  const existing: TagSuggestion[] = [...starts, ...contains]
    .slice(0, MOST_SUGGESTIONS)
    .map((tag) => ({ name: tag.name, models: tag.models }));

  if (tags.some((tag) => sameTag(tag.name, word))) {
    return existing;
  }

  return [...existing, { name: typed.trim(), models: null }];
}

/** "a, b, c" typed or pasted: the finished words, and the one still being typed. */
export function splitTyped(text: string): { words: string[]; rest: string } {
  const parts = text.split(',');
  const rest = parts.pop() ?? '';

  return { words: parts.map((part) => part.trim()).filter(Boolean), rest };
}
