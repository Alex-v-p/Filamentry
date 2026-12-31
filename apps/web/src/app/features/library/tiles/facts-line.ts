/**
 * The line under a tile's name (D1, "Tile"): colours, then one fact. Also the words for a preview
 * that isn't there, and the plate sentence of the large tile.
 */
import type { components } from '../../../core/api/generated/api';
import { formatGramsAmount } from '../../../shared/ui/numbers/amounts';
import type { FactsState } from '../data/library-facts';
import type { ModelSummary } from '../data/library-types';
import { isWholeModel } from './status-line';
import { pastMoment, shortDate } from './tile-dates';

/** Which line replaces the normal one: words searched, a sort order or a list. */
export type TileContext = 'normal' | 'search' | 'grams' | 'recent' | 'printed' | 'added';

export interface FactsOptions {
  nowMs: number;

  context: TileContext;

  /** Another model in the library has the same name. */
  hasNameTwin?: boolean;
}

export interface Colour {
  name: string | null;

  hex: string | null;
}

/** The colours the model needs, each once, in slicer channel order. */
export function modelColours(model: ModelSummary): Colour[] {
  const seen = new Set<string>();

  return model.filaments.flatMap((filament) => {
    const key = `${filament.colour_name}|${filament.colour_hex}`;
    const isNamed = Boolean(filament.colour_name || filament.colour_hex);

    if (!isNamed || seen.has(key)) {
      return [];
    }

    seen.add(key);

    return [{ name: filament.colour_name, hex: filament.colour_hex ?? null }];
  });
}

/** `"Black"`, `"White and black"`, `"White, black and red"`, `"4 colours"`. */
export function colourWords(names: readonly string[]): string {
  if (names.length >= 4) {
    return `${names.length} colours`;
  }

  const words = names.map((name, index) => (index === 0 ? name : name.toLowerCase()));
  const last = words.pop();

  return words.length === 0 ? (last ?? '') : `${words.join(', ')} and ${last}`;
}

/** `"25 × 27 × 12 mm"`: whole millimetres, half rounded up. */
export function sizeWords(model: ModelSummary): string | null {
  const size = model.size_mm;

  if (!size) {
    return null;
  }

  const sides = [size.x, size.y, size.z].map((side) => Math.round(Number(side)));

  return `${sides.join(' × ')} mm`;
}

function fact(model: ModelSummary, facts: FactsState, options: FactsOptions): string {
  const size = sizeWords(model);
  const isBeingAdded = facts.state === 'ready' && facts.facts.files.value?.is_being_added === true;

  if (isWholeModel(model)) {
    const needed = model.standing.needed_parts;
    const build = facts.state === 'ready' ? facts.facts.pieces?.value : null;

    // Something in the build under way needs the owner: the pieces say more than the parts.
    if (build && !build.is_finished && model.standing.parts_failed > 0) {
      return `${build.pieces_ready} of ${build.pieces_needed} pieces`;
    }

    return `${needed} needed ${needed === 1 ? 'part' : 'parts'}`;
  }

  if ((model.set_quantity ?? 0) >= 2) {
    return `set of ${model.set_quantity}`;
  }

  if (isBeingAdded && !size) {
    return 'size not read yet';
  }

  if (options.hasNameTwin && model.collections.length > 0) {
    return `in ${model.collections[0].name}`;
  }

  if (size) {
    return size;
  }

  if ((model.revisions_with_file ?? 0) >= 2) {
    return `${model.revisions_with_file} revisions`;
  }

  return 'size unknown';
}

function colourPart(model: ModelSummary): string | null {
  const names = modelColours(model).map((colour) => colour.name);

  if (names.length === 0) {
    return model.standing.has_file ? 'Colour unknown' : null;
  }

  return names.every(Boolean) ? colourWords(names as string[]) : 'Colour unknown';
}

export function factsLine(model: ModelSummary, facts: FactsState, options: FactsOptions): string {
  const replaced =
    options.context === 'grams' ? gramsLine(model, facts) : replacingLine(model, options);

  if (replaced !== null) {
    return replaced;
  }

  const colours = colourPart(model);

  if (colours === null) {
    if (!sizeWords(model) && !isWholeModel(model)) {
      return model.licence_group === 'unknown' ? 'Size and licence unknown' : 'Size unknown';
    }

    const only = fact(model, facts, options);

    return only.charAt(0).toUpperCase() + only.slice(1);
  }

  return `${colours}, ${fact(model, facts, options)}`;
}

function replacingLine(model: ModelSummary, { context, nowMs }: FactsOptions): string | null {
  switch (context) {
    case 'search':
      return model.reasons[0]?.text ?? null;
    case 'recent': {
      const when = model.last_opened_at && pastMoment(model.last_opened_at, nowMs);

      return when ? `Opened ${when}` : null;
    }
    case 'printed': {
      const printedAt = model.last_print?.finished_at;

      return printedAt ? `Printed ${shortDate(printedAt, nowMs)}` : null;
    }
    case 'added':
      return `Added ${shortDate(model.added_at, nowMs)}`;
    default:
      return null;
  }
}

type NeededGrams = components['schemas']['NeededGrams'];

/** "Black, 12.7 g", "At least 12.50 g, plate 2 unknown", "White, grams unknown". */
function gramsLine(model: ModelSummary, facts: FactsState): string | null {
  const grams = facts.state === 'ready' ? facts.facts.filament.value?.grams : null;

  // Until they arrive the normal line stands there.
  if (!grams) {
    return null;
  }

  const colours = colourPart(model) ?? 'Colour unknown';

  if (grams.known_g === null) {
    return `${colours}, grams unknown`;
  }

  const amount = neededAmount(grams);

  if (grams.is_complete) {
    return `${colours}, ${amount}`;
  }

  return [`At least ${amount}`, ...missingFromTotal(grams)].join(', ');
}

/** A total from the last print is a used amount, any other an estimate (D0, "Numbers"). */
export function neededAmount(grams: NeededGrams): string | null {
  return formatGramsAmount(grams.known_g, grams.source === 'last_print' ? 'used' : 'exact');
}

/** What a total leaves out: "plate 2 unknown", "1 piece not counted". */
export function missingFromTotal(grams: NeededGrams): string[] {
  const numbers = grams.unknown_plates.map((plate) => plate.number);
  const pieces = grams.pieces_not_counted;
  const missing = [];

  if (numbers.length > 0) {
    const last = numbers.pop();
    const plates = numbers.length ? `plates ${numbers.join(', ')} and ${last}` : `plate ${last}`;

    missing.push(`${plates} unknown`);
  }

  if (pieces > 0) {
    missing.push(`${pieces} ${pieces === 1 ? 'piece' : 'pieces'} not counted`);
  }

  return missing;
}

/** "11 of 12 plates fit your filament." Null when it can't be told for even one plate. */
export function platesSentence(facts: FactsState): string | null {
  const verdict = facts.state === 'ready' ? facts.facts.filament.value?.on_hand : null;

  if (!verdict || verdict.plates_fitting === null || verdict.plates_fitting === undefined) {
    return null;
  }

  const sentence = fitSentence(verdict.plates_fitting, verdict.plates_total);

  // Never a plain "Fits" for a plate whose colour changes aren't counted.
  if (verdict.colour_change_waste_missing && verdict.plates_fitting > 0) {
    return `${sentence}, without colour-change waste.`;
  }

  return `${sentence}.`;
}

function fitSentence(fitting: number, total: number): string {
  if (total === 1) {
    return fitting === 1 ? 'Fits your filament' : 'Doesn’t fit your filament';
  }

  if (fitting === total) {
    return `All ${total} plates fit your filament`;
  }

  if (fitting === 0) {
    return `None of the ${total} plates fit your filament`;
  }

  return `${fitting} of ${total} plates fit your filament`;
}

export const PREVIEW_WORDS: Record<Exclude<ModelSummary['preview_state'], 'ready'>, string> = {
  making: 'Making the preview',
  failed: 'The preview couldn’t be made',
  unreadable: 'This file can’t be read',
  link_only: 'Link only, no preview',
  no_file: 'No preview, no file yet',
  no_preview: 'No preview for this type',
};
