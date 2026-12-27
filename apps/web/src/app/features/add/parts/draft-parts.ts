/** The parts of the draft of an import: from the proposal of the server, and changed by the owner. */
import type { components } from '../../../core/api/generated/api';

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

/** Only complete rows can be saved: the server refuses an empty name or number. */
export function areSavable(parts: readonly DraftPart[]): boolean {
  return parts.every(
    (part) => part.name.trim() && !!part.quantity && part.quantity >= 1 && part.quantity <= 999,
  );
}
