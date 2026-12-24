/** The line under "Only spools in the printer": the seven cases of D1's table. */
import type { components } from '../../../core/api/generated/api';
import { andList } from './filter-words';

/**
 * ASSUMPTION(slots-known): the server sends `slots_known`, which the generated types don't have
 * yet.
 */
export type LoadedSpools = components['schemas']['LoadedSpools'] & { slots_known?: boolean };

function unknownSentences({ slots, holder }: LoadedSpools): string[] {
  const channels = slots.filter((slot) => slot.content === 'unknown').map((slot) => slot.channel);
  const sentences = [];

  if (channels.length === 1) {
    sentences.push(`Slot ${channels[0]} is unknown.`);
  } else if (channels.length > 1) {
    sentences.push(`Slots ${andList(channels.map(String))} are unknown.`);
  }

  if (holder.content === 'unknown') {
    sentences.push('The spool holder is unknown.');
  }

  return sentences;
}

// ASSUMPTION(slot-words): D1's table has no words for slots that the printer never reported.
function unreportedSentences({ holder }: LoadedSpools): string[] {
  const holderSentence = holder.content === 'unknown' ? ['The spool holder is unknown.'] : [];

  return ['The other slots are unknown.', ...holderSentence];
}

export function slotLine(loaded: LoadedSpools): string {
  const { slots, holder } = loaded;

  if (!loaded.has_printer) {
    return holder.content === 'spool' && holder.spool
      ? `${holder.spool.label}, on the spool holder. No printer connected.`
      : 'No printer connected.';
  }

  const places = [...slots, holder];
  const names = places.flatMap((place) => place.spool?.label ?? []);

  if (names.length === 0 && loaded.slots_known === false) {
    return 'All slots are unknown.';
  }

  if (places.every((place) => place.content === 'empty')) {
    return 'All slots are empty.';
  }

  if (names.length === 0 && places.every((place) => place.content === 'unknown')) {
    return 'All slots are unknown.';
  }

  // Without the printer's report a slot that nobody filled in isn't listed, and isn't empty.
  const unknown =
    loaded.slots_known === false ? unreportedSentences(loaded) : unknownSentences(loaded);

  if (unknown.length === 0) {
    return andList(names);
  }

  return [...(names.length ? [`${andList(names)}.`] : []), ...unknown].join(' ');
}
