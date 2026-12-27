/** One change to the parts of a model: every part is sent, also those without a change. */
import type { components } from '../../../core/api/generated/api';
import type { Part } from './part-words';

export type PartEdit = components['schemas']['PartEditIn'];

export function editOf(part: Part, change: Partial<PartEdit> = {}): PartEdit {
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
  parts: readonly Part[],
  partId: string,
  change: Partial<PartEdit>,
): PartEdit[] {
  return parts.map((part) => editOf(part, part.id === partId ? change : {}));
}
