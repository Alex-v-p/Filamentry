/** What a change of several models says: the message and the partly-done dialog (G48). */

export type BulkKind =
  | { kind: 'tags'; added: readonly string[]; removed: readonly string[] }
  | { kind: 'collections'; added: readonly string[]; removed: readonly string[] }
  | { kind: 'favourite'; favourite: boolean }
  | { kind: 'archive' };

export interface BulkItemAnswer {
  id: string;

  name: string | null;

  state: 'done' | 'refused';

  problem: { code: string; detail: string } | null;
}

/** Trying again can't help for these: the model is gone, or it is printing. */
const NO_SECOND_TRY = new Set(['not_found', 'model_archived', 'printing_now']);

export function modelsText(count: number): string {
  return count === 1 ? '1 model' : `${count} models`;
}

/** The message for `changed` models. Null when nothing changed: then nothing is claimed. */
export function doneText(
  action: BulkKind,
  changed: number,
  firstName: string | null = null,
): string | null {
  if (changed === 0) {
    return null;
  }

  const models = modelsText(changed);

  switch (action.kind) {
    case 'tags': {
      const { added, removed } = action;

      if (added.length === 1 && removed.length === 0) {
        return `${models} tagged “${added[0]}”`;
      }

      if (removed.length === 1 && added.length === 0) {
        return `“${removed[0]}” taken off ${models}`;
      }

      return `Tags changed on ${models}`;
    }

    case 'collections': {
      const { added, removed } = action;

      if (added.length === 1 && removed.length === 0) {
        return `${models} added to ${added[0]}`;
      }

      if (removed.length === 1 && added.length === 0) {
        return `${models} removed from ${removed[0]}`;
      }

      return `Collections changed on ${models}`;
    }

    case 'favourite':
      return action.favourite
        ? `${models} added to favourites`
        : `${models} removed from favourites`;

    case 'archive':
      // One model is named, as when it is archived from its tile.
      return changed === 1 && firstName ? `${firstName} archived` : `${models} archived`;
  }
}

/** The title of G48.6 and G48.15. */
export function partlyTitle(action: BulkKind, done: number, asked: number): string {
  const of = `${done} of ${asked} models`;

  switch (action.kind) {
    case 'tags':
      return `${of} got the tag`;
    case 'collections':
      return action.added.length === 1 ? `${of} added to ${action.added[0]}` : `${of} added`;
    case 'favourite':
      return `${of} got a star`;
    case 'archive':
      return `${of} archived`;
  }
}

export function stateWord(action: BulkKind, isDone: boolean): string {
  const words = {
    tags: ['Tagged', 'Not tagged'],
    collections: ['Added', 'Not added'],
    favourite: ['Starred', 'Not starred'],
    archive: ['Archived', 'Not archived'],
  }[action.kind];

  return words[isDone ? 0 : 1];
}

export function retryable(items: readonly BulkItemAnswer[]): string[] {
  return items
    .filter((item) => item.state === 'refused' && !NO_SECOND_TRY.has(item.problem?.code ?? ''))
    .map((item) => item.id);
}
