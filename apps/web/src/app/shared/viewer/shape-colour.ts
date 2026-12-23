/**
 * Which filament colour a shape is drawn in (docs/design/D2.md, "3D view", "Colour"). No three.js.
 *
 * ASSUMPTION(shape-colour-contract): the API doesn't give colours yet. It is expected to list, per
 * shape, what each source says; the order between the sources is decided here.
 */

/** Listed from the source that counts most to the one that counts least. */
const ORIGINS_BY_PRIORITY = [
  /** Set in the app, for the shape or for its plate. */
  'app',
  /** What the file says for this shape. */
  'file_shape',
  /** The colour of its plate in the file. */
  'file_plate',
  /** The filament of the last confirmed print of this revision. */
  'last_print',
] as const;

export type ColourOrigin = (typeof ORIGINS_BY_PRIORITY)[number];

/**
 * The colours one source gives, the main one first, each as `#rrggbb`. `null` is a colour that is
 * only known by name. An empty list is "any colour is accepted".
 */
export type SourceColours = readonly (string | null)[];

export interface ShapeColours {
  /** As in the preview mesh; `null` for a shape without one. */
  objectKey: string | null;

  /** `null` when it holds on every plate the object is on. */
  plate: string | null;

  /** A source that says nothing about the colour is left out. */
  sources: Readonly<Partial<Record<ColourOrigin, SourceColours>>>;
}

export interface ShapeColour {
  hex: string;
  origin: ColourOrigin;
}

const HEX_COLOUR = /^#[0-9a-f]{6}$/i;

/**
 * The colour of a shape, or `null` for neutral grey. The first source that says something decides,
 * also when it can't be drawn: a lower source must not stand in for what the owner or file says.
 */
export function colourOfShape(
  known: readonly ShapeColours[],
  shape: { objectKey: string | null; plate: string | null },
): ShapeColour | null {
  const ofObject = known.filter((entry) => entry.objectKey === shape.objectKey);

  // An answer for this very plate beats one for every plate.
  const entry =
    ofObject.find(({ plate }) => plate === shape.plate) ??
    ofObject.find(({ plate }) => plate === null);

  const origin = ORIGINS_BY_PRIORITY.find((candidate) => entry?.sources[candidate] !== undefined);
  const main = origin && entry?.sources[origin]?.[0];

  return origin && main && HEX_COLOUR.test(main) ? { hex: main, origin } : null;
}
