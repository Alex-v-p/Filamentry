/** One change to the parts of a model: every part is sent, also those without a change. */
import type { components } from '../../../core/api/generated/api';
import { PURPOSE_TEXT, type Part } from './part-words';

export type PartEdit = components['schemas']['PartEditIn'];

/** What the form shows of a part, from the model page or from the library. */
export type PartNow = Pick<Part, 'id' | 'version' | 'name' | 'quantity' | 'kind'>;

export function editOf(part: PartNow, change: Partial<PartEdit> = {}): PartEdit {
  return {
    id: part.id,
    version: part.version,
    name: part.name,
    quantity: part.quantity,
    kind: part.kind,
    is_removed: false,
    merge_into_id: null,
    ...change,
  };
}

export function editsWith(
  parts: readonly PartNow[],
  partId: string,
  change: Partial<PartEdit>,
): PartEdit[] {
  return parts.map((part) => editOf(part, part.id === partId ? change : {}));
}

export interface Rebased {
  edits: PartEdit[];

  /** What each merge adds to its target, by the merged part. */
  added: Map<string, number>;

  /** What the other device changed, in words. */
  changes: string[];
}

/**
 * Puts what was typed on top of what another device saved meanwhile. A field that the owner
 * changed keeps the typed value; every other field follows the other device.
 */
export function rebase(
  before: readonly PartNow[],
  edits: readonly PartEdit[],
  added: ReadonlyMap<string, number>,
  latest: readonly PartNow[],
): Rebased {
  const changes: string[] = [];
  const stillThere = new Set(latest.map((part) => part.id));
  const targetsWithSum = new Set<string>();

  const rebased = latest.map((now) => {
    const edit = edits.find((one) => one.id === now.id);
    const old = before.find((one) => one.id === now.id);
    const name = now.name ?? 'This part';

    if (!edit || !old) {
      changes.push(`${name} was added.`);

      return editOf(now);
    }

    // The number of a merge target holds the merged parts too. Those are added again below.
    const merged = edits
      .filter((one) => one.merge_into_id === now.id)
      .reduce((sum, one) => sum + (added.get(one.id!) ?? 0), 0);
    const hasSum = merged > 0 && edit.quantity > merged;
    const typed = hasSum ? edit.quantity - merged : edit.quantity;

    if (hasSum) {
      targetsWithSum.add(now.id);
    }

    const keep = <Value>(
      was: Value,
      mine: Value,
      theirs: Value,
      words: (value: Value) => string,
    ): Value => {
      if (theirs !== was) {
        const isOther = mine !== was && mine !== theirs;
        const kept = isOther ? ` You chose ${words(mine)}, and saving keeps that.` : '';

        changes.push(`${old.name ?? name}: ${words(theirs)} now, was ${words(was)}.${kept}`);
      }

      return mine === was ? theirs : mine;
    };

    const quote = (value: string | null | undefined) => (value ? `“${value}”` : 'no name');

    return {
      ...edit,
      version: now.version,
      name: keep(old.name, edit.name ?? null, now.name, quote),
      quantity: keep(old.quantity, typed, now.quantity, (value) =>
        value ? `${value} needed` : 'no number',
      ),
      kind: keep(old.kind, edit.kind, now.kind, (value) => PURPOSE_TEXT[value]),
    };
  });

  for (const old of before) {
    if (!stillThere.has(old.id)) {
      const edit = edits.find((one) => one.id === old.id);
      const isTyped = JSON.stringify(edit) !== JSON.stringify(editOf(old));
      const lost = isTyped ? ' What you changed about it can’t be saved.' : '';

      changes.push(`${old.name ?? 'A part'} was removed, or merged into another part.${lost}`);
    }
  }

  const sums = new Map<string, number>();

  for (const edit of rebased) {
    if (edit.merge_into_id && !stillThere.has(edit.merge_into_id)) {
      edit.merge_into_id = null;
    } else if (edit.merge_into_id) {
      sums.set(edit.id!, edit.quantity);
    }
  }

  for (const [partId, quantity] of sums) {
    const intoId = rebased.find((edit) => edit.id === partId)!.merge_into_id!;

    if (targetsWithSum.has(intoId)) {
      rebased.find((edit) => edit.id === intoId)!.quantity += quantity;
    }
  }

  return { edits: rebased, added: sums, changes };
}
