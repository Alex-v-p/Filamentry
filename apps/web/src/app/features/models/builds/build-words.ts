/** The words of the builds block (docs/design/D10.md). Every number is the server's. */
import type { components } from '../../../core/api/generated/api';
import { formatDate } from '../../../core/format/instant';

export type Build = components['schemas']['ProjectView'];

export type Progress = components['schemas']['ProgressView'];

export type PartProgress = components['schemas']['PartProgressView'];

export type EditPlate = components['schemas']['EditPlateView'];

/** "6 of 14 pieces", with what nobody can say kept apart (Q22.7). */
export function piecesText(progress: Progress): string {
  if (progress.pieces_needed === 0) {
    return 'No needed parts';
  }

  const known = `${progress.pieces_ready} of ${progress.pieces_needed} pieces`;
  const unknown = progress.plates_unknown;

  if (unknown === 0) {
    return known;
  }

  return `${known}, unknown for ${unknown} ${unknown === 1 ? 'plate' : 'plates'}`;
}

export function platesText(progress: Progress): string {
  return `${progress.plates_done} of ${progress.plates_total} plates`;
}

/** One line of the build menu, and the line under the heading of a closed build. */
export function buildText(build: Build): string {
  const closed = formatDate(build.closed_at);
  const state =
    build.status === 'finished' ? 'Finished' : build.status === 'stopped' ? 'Stopped' : 'Open';
  const when = closed && state !== 'Open' ? ` ${closed}` : '';

  return `${state}${when}, ${piecesText(build.progress)}`;
}

export function isOpen(build: Build): boolean {
  return build.status !== 'finished' && build.status !== 'stopped';
}

/**
 * "3 to go: 2 to confirm, 1 planned, 1 spare". What is still to do includes the pieces that wait,
 * print or are planned, so it is one total and never a group beside them.
 */
export function partText(part: PartProgress): string {
  const words = [`${part.ready} of ${part.needed} ready`];
  const underWay = (
    [
      [part.to_confirm, 'to confirm'],
      [part.printing, 'printing now'],
      [part.planned, 'planned'],
    ] as const
  )
    .filter(([count]) => count > 0)
    .map(([count, text]) => `${count} ${text}`);

  if (underWay.length > 0 && part.still_to_do > 0) {
    words.push(`${part.still_to_do} to go: ${underWay.join(', ')}`);
  } else if (underWay.length > 0) {
    words.push(...underWay);
  } else if (part.still_to_do > 0) {
    words.push(`${part.still_to_do} still to do`);
  }

  if (part.spare > 0) {
    words.push(`${part.spare} ${part.spare === 1 ? 'spare' : 'spares'}`);
  }

  return words.join(', ');
}

export function isUnfinished(part: PartProgress): boolean {
  return part.ready < part.needed;
}

/** Which plates hold this part, the ones with only it first (Q12). */
export function platesWith(plates: readonly EditPlate[], partName: string): EditPlate[] {
  return plates
    .filter((plate) => plate.part_names.includes(partName))
    .sort((first, second) => first.part_names.length - second.part_names.length);
}

export function plateText(plate: EditPlate, partName: string): string {
  const name = plate.number ? `Plate ${plate.number}` : (plate.name ?? 'Plate');
  const others = plate.part_names.filter((other) => other !== partName);

  return others.length === 0
    ? `${name}: ${partName} only`
    : `The whole of ${name.toLowerCase()}, with ${others.join(', ')} too`;
}
