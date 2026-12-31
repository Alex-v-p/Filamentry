/** Sides that the owner measured, in millimetres (M16, M30). One side is enough. */
import { validate, SchemaPath } from '@angular/forms/signals';

const LARGEST_MM = 10_000;

export const SIDES = ['x', 'y', 'z'] as const;

export type Side = (typeof SIDES)[number];

export const SIDE_NAMES: Record<Side, string> = { x: 'Width', y: 'Depth', z: 'Height' };

/** A point or a comma; `null` when the text is empty or isn't a length. */
export function parseSide(text: string): number | null {
  const trimmed = text.trim().replace(',', '.');

  if (!/^\d+(\.\d{0,3})?$/.test(trimmed)) {
    return null;
  }

  const millimetres = Number(trimmed);

  return millimetres > 0 && millimetres <= LARGEST_MM ? millimetres : null;
}

/** As the API takes them: exact texts, an unmeasured side is null; null when nothing is given. */
export function measuredBody(values: Record<Side, string>): Record<Side, string | null> | null {
  const body = Object.fromEntries(
    SIDES.map((side) => [side, values[side].trim().replace(',', '.') || null]),
  ) as Record<Side, string | null>;

  return SIDES.some((side) => body[side] !== null) ? body : null;
}

export function sideRule(path: SchemaPath<string>, side: Side): void {
  validate(path, ({ value }) => {
    const text = value().trim();

    return text !== '' && parseSide(text) === null
      ? {
          kind: 'side',
          message: `${SIDE_NAMES[side]} must be more than 0. Leave it empty if you didn’t measure it.`,
        }
      : null;
  });
}
