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

/** Trying again can't help for these: the model is gone, printing or in the plan. */
const NO_SECOND_TRY = new Set(['not_found', 'model_archived', 'printing_now', 'planned']);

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

      if (removed.length === 0) {
        return `${models} added to ${added.length} collections`;
      }

      if (added.length === 0) {
        return `${models} removed from ${removed.length} collections`;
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

type Direction = 'adds' | 'removes' | 'both';

function direction(action: BulkKind): Direction {
  switch (action.kind) {
    case 'tags':
    case 'collections':
      if (action.removed.length === 0) {
        return 'adds';
      }

      return action.added.length === 0 ? 'removes' : 'both';

    case 'favourite':
      return action.favourite ? 'adds' : 'removes';

    case 'archive':
      return 'adds';
  }
}

/** The title of G48.6 and G48.15 (D1, "Partly done for every action"). */
export function partlyTitle(action: BulkKind, done: number, asked: number): string {
  const of = `${done} of ${asked} models`;
  const way = direction(action);

  switch (action.kind) {
    case 'tags': {
      if (way === 'both') {
        return `Tags changed on ${of}`;
      }

      const changed = way === 'adds' ? action.added : action.removed;
      const tags = changed.length === 1 ? 'the tag' : 'the tags';

      return `${of} ${way === 'adds' ? 'got' : 'lost'} ${tags}`;
    }

    case 'collections': {
      if (way === 'both') {
        return `Collections changed on ${of}`;
      }

      const [verb, names] =
        way === 'adds' ? ['added to', action.added] : ['removed from', action.removed];
      const where = names.length === 1 ? names[0] : `${names.length} collections`;

      return `${of} ${verb} ${where}`;
    }

    case 'favourite':
      return way === 'adds' ? `${of} got a star` : `${of} lost the star`;

    case 'archive':
      return `${of} archived`;
  }
}

export function stateWord(action: BulkKind, isDone: boolean): string {
  const way = direction(action);
  const takenOff =
    action.kind === 'tags' && action.removed.length > 1 ? 'Tags taken off' : 'Tag taken off';
  const words = {
    tags: {
      adds: ['Tagged', 'Not tagged'],
      removes: [takenOff, 'Not taken off'],
      both: ['Changed', 'Not changed'],
    },
    collections: {
      adds: ['Added', 'Not added'],
      removes: ['Removed', 'Not removed'],
      both: ['Changed', 'Not changed'],
    },
    favourite: {
      adds: ['Starred', 'Not starred'],
      removes: ['Star removed', 'Star not removed'],
      both: ['Changed', 'Not changed'],
    },
    archive: {
      adds: ['Archived', 'Not archived'],
      removes: ['Archived', 'Not archived'],
      both: ['Archived', 'Not archived'],
    },
  }[action.kind][way];

  return words[isDone ? 0 : 1];
}

export function retryable(items: readonly BulkItemAnswer[]): string[] {
  return items
    .filter((item) => item.state === 'refused' && !NO_SECOND_TRY.has(item.problem?.code ?? ''))
    .map((item) => item.id);
}
