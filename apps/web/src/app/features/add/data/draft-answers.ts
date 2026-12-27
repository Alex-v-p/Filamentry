/** What a draft says about its place, and the answers that belong to that place. */
import type { components } from '../../../core/api/generated/api';
import type { BelongsTo, ImportDetail, ImportDraft } from './import-types';

type FileForPlate = components['schemas']['FileForPlateIn'];

/** Answers about the chosen place. The server drops them when the place changes. */
const ANSWERS = [
  'shapes',
  'files',
  'which_project',
  'shape_sliced',
  'use_new_figures',
  'keep_figures',
  'ticks',
] as const;

const PLACE_FIELDS = ['kind', 'model_id', 'part_id', 'revision_id', 'plate_id'] as const;

/** A missing field and null are the same. What is on a new plate doesn't make it another place. */
export function placeKey(place: BelongsTo | null | undefined): string {
  return JSON.stringify(place ? PLACE_FIELDS.map((field) => place[field] ?? null) : null);
}

/** To send along with the proposed place: they were given for it, so they still count. */
export function answersGiven(
  draft: Partial<ImportDraft>,
  areTicksCleared: boolean,
): Partial<ImportDraft> {
  const given = ANSWERS.filter((field) => {
    const answer = draft[field];
    const isEmpty = Array.isArray(answer) ? answer.length === 0 : !answer;

    return !isEmpty && !(areTicksCleared && field === 'ticks');
  });

  return Object.fromEntries(given.map((field) => [field, draft[field]]));
}

export function plateFileName(detail: ImportDetail | null, file: FileForPlate): string {
  const known = detail?.goes_with.find((one) => one.id === file.import_id) ?? detail;
  const name = known?.file_name ?? '';

  return file.sliced_plate ? `${name}, plate ${file.sliced_plate}` : name;
}
