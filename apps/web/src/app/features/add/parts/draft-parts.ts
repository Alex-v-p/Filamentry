/** The parts of the draft of an import: from the proposal of the server, and changed by the owner. */
import type { components } from '../../../core/api/generated/api';
import { nameKey } from '../../models/parts/part-words';

type Schemas = components['schemas'];

export type Proposal = Schemas['PartProposalOut'];
export type DraftPart = Schemas['DraftPartIn'];

/** What the file proposes, as the draft takes it. */
export function proposedParts(proposals: readonly Proposal[]): DraftPart[] {
  return proposals.map((proposal) => ({
    name: proposal.name,
    quantity: proposal.quantity,
    kind: proposal.kind,
    object_keys: proposal.object_keys,
    existing_part_id: proposal.existing_part_id,
  }));
}

/** A part is known by its first object: that stays when it is renamed. */
export function partKey(part: DraftPart): string {
  return part.object_keys[0] ?? part.name;
}

/** The numbers are added; name and purpose come from the part merged into. */
export function mergedParts(
  parts: readonly DraftPart[],
  fromKey: string,
  intoKey: string,
): DraftPart[] {
  const from = parts.find((part) => partKey(part) === fromKey)!;

  return parts
    .filter((part) => part !== from)
    .map((part) =>
      partKey(part) === intoKey
        ? {
            ...part,
            quantity: (part.quantity ?? 1) + (from.quantity ?? 1),
            object_keys: [...part.object_keys, ...from.object_keys],
          }
        : part,
    );
}

/**
 * The proposal doesn't say how many copies each object has. Only when it has as many copies as
 * objects is every one of them known to be one piece.
 */
export function canKeepSeparate(part: DraftPart, proposals: readonly Proposal[]): boolean {
  const proposal = proposals.find(
    (one) => one.object_keys.join('|') === part.object_keys.join('|'),
  );

  return (
    part.object_keys.length > 1 &&
    !!proposal &&
    !proposal.existing_part_id &&
    proposal.quantity === proposal.object_keys.length
  );
}

/** Pieces of one proposal have one shape; an unknown shape may be any. Others differ. */
export function canBeSamePart(
  one: DraftPart,
  other: DraftPart,
  proposals: readonly Proposal[],
): boolean {
  const keys = [...one.object_keys, ...other.object_keys];
  const from = proposals.filter((proposal) =>
    proposal.object_keys.some((key) => keys.includes(key)),
  );

  return (
    from.length === 1 ||
    from.every((proposal) => proposal.reasons.some((reason) => reason.code === 'shape_unknown'))
  );
}

/** One part for every piece that was grouped, named "Rail 1", "Rail 2". */
export function separatedParts(parts: readonly DraftPart[], key: string): DraftPart[] {
  return parts.flatMap((part) =>
    partKey(part) === key
      ? part.object_keys.map((objectKey, index) => ({
          ...part,
          name: `${part.name} ${index + 1}`,
          quantity: 1,
          object_keys: [objectKey],
          existing_part_id: index === 0 ? part.existing_part_id : null,
        }))
      : [part],
  );
}

/** Only complete rows with names of their own: the server joins two parts of one name. */
export function areSavable(parts: readonly DraftPart[]): boolean {
  const isComplete = parts.every(
    (part) => part.name.trim() && !!part.quantity && part.quantity >= 1 && part.quantity <= 999,
  );

  return isComplete && new Set(parts.map((part) => nameKey(part.name))).size === parts.length;
}
