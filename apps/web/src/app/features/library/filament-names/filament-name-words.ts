/** What "Set colour" and "Set material" ask about, and what they send (D1, "Colour missing"). */
import type { components } from '../../../core/api/generated/api';
import { toThousandths } from '../../../core/format/decimal';
import type { FilamentColour } from '../../../shared/ui/forms';

type Schemas = components['schemas'];

export type FilamentFact = 'colour' | 'material';

export type FilamentName = Schemas['FilamentNameIn'];

interface FactWords {
  title: string;

  field: string;

  saved: string;

  /** Under a field that was left empty. */
  missing: string;

  /** For "The colour isn’t saved". */
  what: string;
}

export const FACT_WORDS: Record<FilamentFact, FactWords> = {
  colour: {
    title: 'Set colour',
    field: 'Colour',
    saved: 'Colour saved',
    missing: 'Choose a colour.',
    what: 'The colour',
  },
  material: {
    title: 'Set material',
    field: 'Material',
    saved: 'Material saved',
    missing: 'Enter the material.',
    what: 'The material',
  },
};

/** One filament of the plate that the file doesn't name; its grams can't be changed here. */
export interface UnnamedFilament {
  channel: number;

  grams: string | null;
}

export function unnamedFilaments(
  plate: Schemas['PlateOut'],
  fact: FilamentFact,
): UnnamedFilament[] {
  if (hasNoEstimate(plate)) {
    return [];
  }

  // A plate with only a total is printed in one filament, which the server numbers 1.
  if (plate.channels.length === 0) {
    return [{ channel: 1, grams: plate.total_grams }];
  }

  return plate.channels
    .filter((channel) => (fact === 'colour' ? !channel.colour_name : !channel.material))
    .filter((channel) => !isUnused(channel.grams))
    .map(({ channel, grams }) => ({ channel, grams }));
}

/** A known 0 g isn't used, as on the server; unknown grams may well be. */
function isUnused(grams: string | null): boolean {
  return grams !== null && toThousandths(grams) === 0n;
}

/** Without any figure there is nothing that could take a name, and the server refuses. */
export function hasNoEstimate(plate: Schemas['PlateOut']): boolean {
  return plate.channels.length === 0 && plate.total_grams === null;
}

/** A colour goes with its code, so that the name never belongs to another shade. */
export function colourName(channel: number, colour: FilamentColour): FilamentName {
  return { channel, colour_name: colour.name, colour_hex: colour.hex };
}
