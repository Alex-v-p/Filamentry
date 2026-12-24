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
  /** No answer of the server was kept for this model. */
  isUnchecked?: boolean;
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

  let models = searchCopy(copy.models, question, copy.tags, copy.grams);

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
      unchecked: grams?.unchecked.map(uncheckedRow) ?? [],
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
    cannot_judge: [...inState('cannot_judge'), ...(grams?.unchecked.map(uncheckedRow) ?? [])],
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
 * The figure of one model for the chosen material and colour. The figure over all filament only
 * says it for a model with one filament.
 */
function figureOf(
  model: ModelSummary,
  facts: KeptFacts,
  { material, colour }: LibraryFilters,
): KeptGramRow | undefined {
  const chosen = facts.grams?.[filamentKey(material, colour)]?.[model.id];

  if (chosen || model.filaments.length !== 1) {
    return chosen;
  }

  return facts.grams?.[ANY_FILAMENT]?.[model.id];
}

function gramAnswer(models: ModelSummary[], { filters, order }: LibraryQuestion, facts: KeptFacts) {
  const answer: Schemas['GramsAnswer'] = { matches: [], no_estimate: [], material_unknown: [] };
  const unchecked: ModelSummary[] = [];
  const limit = toThousandths(filters.maxg)!;
  const byId = new Map(models.map((model) => [model.id, model]));

  for (const model of models) {
    const figure = figureOf(model, facts, filters);

    if (!figure) {
      unchecked.push(model);
      continue;
    }

    const grams = toThousandths(figure.row.grams);
    const isUnder = grams !== null && grams < limit;

    if (figure.section !== 'matches' || isUnder) {
      answer[figure.section].push({ ...figure.row, model: modelRow(model) });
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
      plates_fitting: null,
      left_out_optional: [],
      other_spool_has_enough: false,
      colour_change_waste_missing: false,
    },
  };
}
