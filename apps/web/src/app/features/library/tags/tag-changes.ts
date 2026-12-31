/** The tags on the selected models, and the sentences about what was changed on them. */
import type { SelectableModel } from '../select/selected-models';
import { modelsText } from '../select/bulk-words';
import { sameTag } from './tag-suggestions';

export interface TagOnModels {
  name: string;

  /** How many of the selected models have it; 0 for a tag that is being added. */
  count: number;
}

/** Each tag of the models once, the most common first, then A to Z. */
export function tagsOn(models: readonly SelectableModel[]): TagOnModels[] {
  const found: TagOnModels[] = [];

  for (const model of models) {
    for (const name of model.tags) {
      const tag = found.find((one) => sameTag(one.name, name));

      if (tag) {
        tag.count++;
      } else {
        found.push({ name, count: 1 });
      }
    }
  }

  return found.sort(
    (first, second) => second.count - first.count || first.name.localeCompare(second.name, 'nl'),
  );
}

/** The words to add, with the one that is still in the field. */
export function tagsToAdd(add: readonly string[], word: string): string[] {
  const typed = word.trim();

  if (!typed || add.some((name) => sameTag(name, typed))) {
    return [...add];
  }

  return [...add, typed];
}

/** "You added 1 tag for 3 models.", for the question before closing. */
export function tagChangeSentence(added: number, removed: number, models: number): string {
  const tags = (count: number) => (count === 1 ? '1 tag' : `${count} tags`);

  if (removed === 0) {
    return `You added ${tags(added)} for ${modelsText(models)}.`;
  }

  if (added === 0) {
    return `You removed ${tags(removed)} from ${modelsText(models)}.`;
  }

  return `You changed the tags of ${modelsText(models)}.`;
}
