/**
 * The open list without a connection: the models on this device, narrowed by what the device can
 * answer itself and by the kept answers about filament.
 */
import type { components } from '../../../core/api/generated/api';
import { toThousandths } from '../../../core/format/decimal';
import type { StoredLibrary } from './device-storage';
import { ANY_FILAMENT, KeptFacts, KeptGramRow, filamentKey, fitsChoiceKey } from './kept-facts';
import type { LibraryFilters } from './library-filters';
import type { LibraryQuestion } from './library-query';
import type { ModelSummary } from './library-types';
import { searchCopy } from './offline-search';

type Schemas = components['schemas'];

export type OfflineFitRow = Schemas['FitRow'] & {
  /** No answer of "Fits" was kept for this model. */
  isUnchecked?: boolean;

  /** What is kept can't say whether it is under the limit of "Filament needed". */
  isWithoutFigures?: boolean;
};

export interface OfflineFits {
  fits: OfflineFitRow[];

  cannot_judge: OfflineFitRow[];

  does_not_fit: OfflineFitRow[];
}

export interface OfflineView {
  /** A filter that nothing kept can answer: what takes it off. Null: the list itself waits. */
  missing: Partial<LibraryFilters> | null;

  /** The models that count, in their order: those that match and, with "Fits", fit. */
  models: ModelSummary[];

  fits: OfflineFits | null;

  grams: Schemas['GramsAnswer'] | null;

  /** The models that "Filament needed" has no figures for, without "Fits". */
  unchecked: OfflineFitRow[];

  /** When the oldest verdict on screen was given. */
  filamentAt: number | null;
}

const NOTHING: OfflineView = {
  missing: null,
  models: [],
  fits: null,
  grams: null,
  unchecked: [],
  filamentAt: null,
};

export function offlineView(copy: StoredLibrary, question: LibraryQuestion): OfflineView {
  const { filters } = question;
  const now = Date.now();
  const demoNow = now + (copy.demoClockOffsetMs ?? 0);
  const facts = copy.facts ?? {};
  const keptFits = filters.fits
    ? facts.fits?.[fitsChoiceKey(filters.fits, filters.loaded)]
    : undefined;

  if (filters.fits && !keptFits) {
    return { ...NOTHING, missing: { fits: '', loaded: false } };
  }

  if (filters.estimate.some((choice) => !facts.estimates?.[choice])) {
    return { ...NOTHING, missing: { estimate: [] } };
  }

  if (filters.maxg && !gramFigures(facts, filters)) {
    return { ...NOTHING, missing: { maxg: '' } };
  }

  // With a limit, material and colour are about the same filament as the grams, so the kept
  // figures answer them, as on the server.
  const ownQuestion = filters.maxg
    ? { ...question, filters: { ...filters, material: [], colour: [] } }
    : question;
  let models = searchCopy(copy.models, ownQuestion, copy.tags, copy.grams, { now, demoNow });

  if (filters.estimate.length > 0) {
    const chosen = new Set(filters.estimate.flatMap((choice) => facts.estimates![choice]!));

    models = models.filter((model) => chosen.has(model.id));
  }

  const grams = filters.maxg ? gramAnswer(models, question, facts) : null;

  if (grams) {
    models = grams.matching;
  }

  if (!keptFits) {
    return {
      ...NOTHING,
      models,
      grams: grams?.answer ?? null,
      unchecked: grams?.unchecked.map(withoutFiguresRow) ?? [],
    };
  }

  const rows = models.map((model) => {
    const verdict = keptFits.models[model.id]?.verdict;

    return verdict ? { model: modelRow(model), verdict } : uncheckedRow(model);
  });
  const inState = (state: Schemas['MaterialState']) =>
    rows.filter((row) => row.verdict.state === state);
  const fits = {
    fits: inState('fits'),
    cannot_judge: [...inState('cannot_judge'), ...(grams?.unchecked.map(withoutFiguresRow) ?? [])],
    does_not_fit: inState('does_not_fit'),
  };
  const fitting = new Set(fits.fits.map((row) => row.model.id));
  const times = models.flatMap((model) => keptFits.models[model.id]?.at ?? []);

  return {
    ...NOTHING,
    models: models.filter((model) => fitting.has(model.id)),
    fits,
    grams: grams && {
      ...grams.answer,
      matches: grams.answer.matches.filter((row) => fitting.has(row.model.id)),
    },
    filamentAt: times.length > 0 ? Math.min(...times) : keptFits.at,
  };
}

function gramFigures(facts: KeptFacts, { material, colour }: LibraryFilters): boolean {
  return !!(facts.grams?.[filamentKey(material, colour)] ?? facts.grams?.[ANY_FILAMENT]);
}

/**
 * "No estimate yet" and "Material unknown" say that no plate was under the limit that was asked.
 * That says nothing about a higher limit. A match stays a figure for any limit.
 */
function isUsable({ section, limit }: KeptGramRow, asked: bigint): boolean {
  return section === 'matches' || asked <= toThousandths(limit)!;
}

/** Whether the plate of this row is certainly of the chosen material and colour. */
function isChosen({ row }: KeptGramRow, { material, colour }: LibraryFilters): boolean {
  const isOneOf = (wanted: readonly string[], value: string | null) =>
    wanted.length === 0 || (value !== null && wanted.includes(value));

  return isOneOf(material, row.material) && isOneOf(colour, row.colour_name);
}

/** Only the material is missing. A plate of several colours names neither, so it isn't this. */
function lacksOnlyMaterial({ row }: KeptGramRow, { material, colour }: LibraryFilters): boolean {
  const isColourRight = colour.length === 0 || colour.includes(row.colour_name ?? '');

  return material.length > 0 && row.material === null && row.colour_name !== null && isColourRight;
}

/** The only plate of the model is known to be of another filament. */
function rulesOutChosen(
  figure: KeptGramRow,
  { material, colour }: LibraryFilters,
  noEstimate: ReadonlySet<string>,
): boolean {
  const { row } = figure;
  const isOther = (wanted: readonly string[], value: string | null) =>
    wanted.length > 0 && value !== null && !wanted.includes(value);

  return (
    row.plates_total === 1 &&
    !mayMissPart(figure, noEstimate) &&
    (isOther(material, row.material) || isOther(colour, row.colour_name))
  );
}

/** What is kept about one model for the chosen filament: a row, "none of it", or nothing. */
function figureOf(
  modelId: string,
  facts: KeptFacts,
  filters: LibraryFilters,
  asked: bigint,
  noEstimate: ReadonlySet<string>,
): KeptGramRow | 'ruled_out' | undefined {
  const chosen = facts.grams?.[filamentKey(filters.material, filters.colour)]?.[modelId];

  if (chosen && isUsable(chosen, asked)) {
    return chosen;
  }

  // The figure over all filament is of one plate, so its own material and colour decide.
  const overall = facts.grams?.[ANY_FILAMENT]?.[modelId];

  if (!overall || !isUsable(overall, asked)) {
    return undefined;
  }

  if (isChosen(overall, filters)) {
    return overall;
  }

  const grams = toThousandths(overall.row.grams);

  // The row is of the plate that needs the least, so another plate may still name the material.
  const isWholeModel = overall.row.plates_total === 1 && !mayMissPart(overall, noEstimate);

  if (isWholeModel && lacksOnlyMaterial(overall, filters) && grams !== null && grams < asked) {
    return { ...overall, section: 'material_unknown' };
  }

  return rulesOutChosen(overall, filters, noEstimate) ? 'ruled_out' : undefined;
}

/** A needed part that is on no plate has no estimate either. */
function mayMissPart({ row }: KeptGramRow, noEstimate: ReadonlySet<string>): boolean {
  return row.source !== 'last_print' && noEstimate.has(row.model.id);
}

/**
 * For a model whose smallest known plate isn't under the limit: whether that rules it out. It
 * doesn't while another plate of it may have no estimate.
 */
function isEveryPlateKnown(figure: KeptGramRow, noEstimate: ReadonlySet<string>): boolean {
  const { row } = figure;
  // Every plate was counted as under the limit of its answer, so every one has grams.
  const isEveryPlateCounted = row.more_matching_plates + 1 === row.plates_total;

  return isEveryPlateCounted && !mayMissPart(figure, noEstimate);
}

/** The kept row for the limit of now, without a count that belongs to another limit. */
function rowForLimit({ section, row, limit }: KeptGramRow, asked: bigint): Schemas['GramRow'] {
  // Without an estimate the count is of the plates without one, whatever the limit.
  const isSameCount = section === 'no_estimate' || toThousandths(limit) === asked;

  // A copy stored earlier can still hold a plan, which may be gone or past by now.
  const need = { ...row, planned: null };

  return isSameCount ? need : { ...need, more_matching_plates: 0 };
}

function gramAnswer(models: ModelSummary[], { filters, order }: LibraryQuestion, facts: KeptFacts) {
  const answer: Schemas['GramsAnswer'] = { matches: [], no_estimate: [], material_unknown: [] };
  const unchecked: ModelSummary[] = [];
  const limit = toThousandths(filters.maxg)!;
  const byId = new Map(models.map((model) => [model.id, model]));
  const noEstimate = new Set(facts.estimates?.none);

  for (const model of models) {
    const figure = figureOf(model.id, facts, filters, limit, noEstimate);

    if (figure === 'ruled_out') {
      continue;
    }

    if (!figure) {
      unchecked.push(model);
      continue;
    }

    const grams = toThousandths(figure.row.grams);
    const isUnder = grams !== null && grams < limit;

    if (figure.section === 'no_estimate' || isUnder) {
      answer[figure.section].push({ ...rowForLimit(figure, limit), model: modelRow(model) });
    } else if (!isEveryPlateKnown(figure, noEstimate)) {
      unchecked.push(model);
    }
  }

  if (order.order === 'least_filament') {
    const direction = order.reversed ? -1 : 1;

    answer.matches.sort(
      (first, second) => (Number(first.grams) - Number(second.grams)) * direction,
    );
  }

  return { answer, unchecked, matching: answer.matches.map((row) => byId.get(row.model.id)!) };
}

function modelRow(model: ModelSummary): Schemas['ModelRow'] {
  return {
    id: model.id,
    name: model.name,
    favourite: model.favourite,
    is_demo: model.is_demo,
    good_prints: model.standing.good_prints,
    has_file: model.standing.has_file,
    needed_parts: model.standing.needed_parts,
    preview_file_id: model.preview_file_id,
    preview_state: model.preview_state,
  };
}

function uncheckedRow(model: ModelSummary): OfflineFitRow {
  return {
    model: modelRow(model),
    isUnchecked: true,
    verdict: {
      model_id: model.id,
      state: 'cannot_judge',
      plates_total: 0,
      distinct_plates: 0,
      plates_fitting: null,
      left_out_optional: [],
      other_spool_has_enough: false,
      colour_change_waste_missing: false,
    },
  };
}

function withoutFiguresRow(model: ModelSummary): OfflineFitRow {
  return { ...uncheckedRow(model), isUnchecked: false, isWithoutFigures: true };
}
