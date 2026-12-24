/** What "Set colour" and "Set material" ask about, and what they send (D1, "Colour missing"). */
import type { components } from '../../../core/api/generated/api';
import type { FilamentColour } from '../../../shared/ui/forms';

type Schemas = components['schemas'];

export type FilamentFact = 'colour' | 'material';

export type FilamentName = Schemas['FilamentNameIn'];

export const FACT_WORDS: Record<FilamentFact, { title: string; field: string; saved: string }> = {
  colour: { title: 'Set colour', field: 'Colour', saved: 'Colour saved' },
  material: { title: 'Set material', field: 'Material', saved: 'Material saved' },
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
  // A plate with only a total is printed in one filament, which the server numbers 1.
  if (plate.channels.length === 0) {
    return [{ channel: 1, grams: plate.total_grams }];
  }

  return plate.channels
    .filter((channel) => (fact === 'colour' ? !channel.colour_name : !channel.material))
    .map(({ channel, grams }) => ({ channel, grams }));
}

/** A colour goes with its code, so that the name never belongs to another shade. */
export function colourName(channel: number, colour: FilamentColour): FilamentName {
  return { channel, colour_name: colour.name, colour_hex: colour.hex };
}
