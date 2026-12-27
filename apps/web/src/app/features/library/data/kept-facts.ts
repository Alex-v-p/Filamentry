/**
 * What the device keeps about filament, for the filters without a connection (D1, "Loading,
 * errors, connection"). Everything is as the server last said it; nothing is worked out here.
 */
import type { components } from '../../../core/api/generated/api';
import { toThousandths } from '../../../core/format/decimal';
import type { CatalogueQuery } from './library-query';

type Schemas = components['schemas'];

export type EstimateChoice = NonNullable<CatalogueQuery['estimates']>[number];

export type GramSection = keyof Schemas['GramsAnswer'];

export interface KeptGramRow {
  section: GramSection;

  row: Schemas['GramRow'];

  /** The "under … g" that was asked. The row's count of matching plates belongs to it. */
  limit: string;
}

export interface KeptVerdict {
  verdict: Schemas['MaterialVerdict'];

  /** When the server gave it, in milliseconds since 1970. */
  at: number;
}

/** The verdicts of one choice of "Fits filament on hand", by model id. */
export interface KeptFits {
  at: number;

  models: Record<string, KeptVerdict>;
}

export interface KeptFacts {
  /** By `fitsChoiceKey`. */
  fits?: Record<string, KeptFits>;

  /** By `filamentKey`, then by model id. */
  grams?: Record<string, Record<string, KeptGramRow>>;

  /** The models of each choice of "Estimate". */
  estimates?: Partial<Record<EstimateChoice, string[]>>;
}

/** "Only spools in the printer" is another choice with its own answer. */
export function fitsChoiceKey(fits: string, loadedOnly: boolean): string {
  return `${fits}:${loadedOnly}`;
}

/** The material and colour choice of "Filament needed": the plate of a row depends on it. */
export function filamentKey(materials: readonly string[], colours: readonly string[]): string {
  return JSON.stringify([[...materials].sort(), [...colours].sort()]);
}

export const ANY_FILAMENT = filamentKey([], []);

/** Adds an answer to what is kept; other models of the same choice stay as they were. */
export function withFits(
  facts: KeptFacts,
  choice: string,
  answer: Schemas['FitsAnswer'],
  at: number,
): KeptFacts {
  const rows = [...answer.fits, ...answer.cannot_judge, ...answer.does_not_fit];
  const fresh = rows.map((row) => [row.model.id, { verdict: row.verdict, at }] as const);
  const models = { ...facts.fits?.[choice]?.models, ...Object.fromEntries(fresh) };

  return { ...facts, fits: { ...facts.fits, [choice]: { at, models } } };
}

/** `isWholeLibrary`: the answer lists every model, so it takes the place of what was kept. */
export function withGrams(
  facts: KeptFacts,
  filament: string,
  answer: Schemas['GramsAnswer'],
  limit: string,
  isWholeLibrary = false,
): KeptFacts {
  const sections: GramSection[] = ['matches', 'no_estimate', 'material_unknown'];
  const fresh = sections.flatMap((section) =>
    // What the spools hold and what is planned change, so they aren't kept with the need.
    answer[section].map((row) => {
      const need = { ...row, on_spools: null, planned: null };

      return [row.model.id, { section, row: need, limit }] as const;
    }),
  );
  const before: Record<string, KeptGramRow> = isWholeLibrary ? {} : (facts.grams?.[filament] ?? {});
  const added = fresh.filter(([modelId, row]) => !saysLess(row, before[modelId]));
  const rows = { ...before, ...Object.fromEntries(added) };
  const others = isWholeLibrary ? withoutChanged(facts.grams, rows) : facts.grams;

  return { ...facts, grams: { ...others, [filament]: rows } };
}

/**
 * The rows of one chosen filament are only read when it is asked for, so they can outlive what they
 * say. Those of a model that the library read now describes differently are dropped.
 */
function withoutChanged(
  grams: KeptFacts['grams'],
  library: Record<string, KeptGramRow>,
): KeptFacts['grams'] {
  const before = grams?.[ANY_FILAMENT] ?? {};
  const changed = new Set(
    Object.keys(before).filter(
      (modelId) => !library[modelId] || !isSameNeed(before[modelId], library[modelId]),
    ),
  );
  const filaments = Object.entries(grams ?? {}).map(([filament, rows]) => {
    const kept = Object.entries(rows).filter(([modelId]) => !changed.has(modelId));

    return [filament, Object.fromEntries(kept)] as const;
  });

  return Object.fromEntries(filaments);
}

/** Whether two rows say the same about what the model needs; the name and picture don't count. */
function isSameNeed(first: KeptGramRow, second: KeptGramRow): boolean {
  const need = ({ section, row }: KeptGramRow) =>
    JSON.stringify([
      section,
      row.grams,
      row.plate?.plate_id,
      row.plates_total,
      row.source,
      row.material,
      row.colour_name,
      row.estimate_state,
    ]);

  // Counts of matching plates belong to their limit, so they are compared only at the same one.
  const isSameCount =
    first.limit !== second.limit ||
    first.row.more_matching_plates === second.row.more_matching_plates;

  return need(first) === need(second) && isSameCount;
}

/**
 * An answer without grams only speaks for limits up to its own, so it doesn't replace a row that
 * was kept for a higher one. The next read of the whole library replaces the row over all filament,
 * and drops the rows of a chosen filament for models that changed.
 */
function saysLess(fresh: KeptGramRow, kept: KeptGramRow | undefined): boolean {
  return (
    !!kept &&
    fresh.section !== 'matches' &&
    toThousandths(fresh.limit)! < toThousandths(kept.limit)!
  );
}
