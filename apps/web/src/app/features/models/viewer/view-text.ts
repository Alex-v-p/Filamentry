/** Amounts in the words of the 3D view (board G8). */

import type { MeshComponent } from '../../../shared/viewer/viewer-types';
import type { ViewShape } from './view-source';

const UNITS = ['kB', 'MB', 'GB'] as const;

interface ByteAmount {
  value: string;
  unit: (typeof UNITS)[number];
}

/** From 1,000 on the next unit; one decimal only for a small number of GB. */
function byteAmount(bytes: number, unit = unitFor(bytes)): ByteAmount {
  const amount = bytes / 1000 ** (UNITS.indexOf(unit) + 1);
  const needsDecimal = unit === 'GB' && amount < 10;
  const value = needsDecimal ? Math.round(amount * 10) / 10 : Math.round(amount);

  return { value: String(value), unit };
}

function unitFor(bytes: number): (typeof UNITS)[number] {
  if (bytes >= 999.5e6) {
    return 'GB';
  }

  return bytes >= 999.5e3 ? 'MB' : 'kB';
}

/** `"39 kB"`, `"212 MB"`, `"1.4 GB"` */
export function bytesText(bytes: number): string {
  const { value, unit } = byteAmount(bytes);

  return `${value} ${unit}`;
}

/** `"14 of 39 kB"`; `"14 kB"` when the server doesn't say how much is coming. */
export function progressText(loaded: number, total: number | null): string {
  if (total === null) {
    return bytesText(loaded);
  }

  const unit = unitFor(total);

  return `${byteAmount(Math.min(loaded, total), unit).value} of ${bytesText(total)}`;
}

/** `"4.2 million triangles"`, `"680,000 triangles"` */
export function trianglesText(triangles: number): string {
  if (triangles >= 1e6) {
    return `${Math.round(triangles / 1e5) / 10} million triangles`;
  }

  return `${new Intl.NumberFormat('en-GB').format(triangles)} triangles`;
}

export function shapeCountText(count: number): string {
  return `${count} ${count === 1 ? 'shape' : 'shapes'}`;
}

/** Shapes without a name get a number, and so do shapes that share one. */
export function shapesOf(components: readonly MeshComponent[]): ViewShape[] {
  const total = new Map<string, number>();
  const seen = new Map<string, number>();

  for (const { name } of components) {
    total.set(name ?? '', (total.get(name ?? '') ?? 0) + 1);
  }

  return components.map(({ id, name, objectKey, plate, visible, highlighted }, index) => {
    const number = (seen.get(name ?? '') ?? 0) + 1;

    seen.set(name ?? '', number);

    const sharedName = total.get(name ?? '')! > 1 ? `${name} ${number}` : name;

    return {
      id,
      name: name === null ? `Shape ${index + 1}` : sharedName!,
      objectKey,
      plate,
      isShown: visible,
      isHighlighted: highlighted,
    };
  });
}
