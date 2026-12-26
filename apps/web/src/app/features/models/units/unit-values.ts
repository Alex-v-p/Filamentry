/** What each answer to "Which unit is this file in?" gives (M30). */
import type { FieldDescriptions, FieldGroup } from '../../../shared/ui/forms/form/merge';
import { sizeText } from '../../../shared/viewer/size-text';
import type { ModelPageView, SizeView } from '../data/model-types';
import { SIDES, SIDE_NAMES } from './measured';

export type UnitChoice = 'mm' | 'cm' | 'inch' | 'measured' | 'unknown';

export const MM_PER_UNIT = { mm: 1, cm: 10, inch: 25.4 } as const;

const COMPARED_TO: readonly (readonly [number, string])[] = [
  [8, 'a pea'],
  [25, 'a wine cork'],
  [65, 'a tennis ball'],
  [120, 'a CD'],
  [300, 'a sheet of paper'],
  [600, 'a chair seat'],
];

const LARGEST_COMPARED_MM = 1000;

/** "About as wide as a wine cork", by the largest side; nothing above a metre (D2). */
export function comparedWith(largestMm: number): string | null {
  if (largestMm > LARGEST_COMPARED_MM) {
    return null;
  }

  const nearest = COMPARED_TO.reduce((best, one) =>
    Math.abs(one[0] - largestMm) < Math.abs(best[0] - largestMm) ? one : best,
  );

  return `About as wide as ${nearest[1]}`;
}

/** `null` when the numbers of the file aren't known. */
export function sizeInUnit(
  fileNumbers: readonly number[] | null,
  unit: keyof typeof MM_PER_UNIT,
): { size: string; comparison: string | null } | null {
  if (!fileNumbers) {
    return null;
  }

  const millimetres = fileNumbers.map((number) => number * MM_PER_UNIT[unit]);

  return {
    size: sizeText(millimetres),
    comparison: comparedWith(Math.max(...millimetres)),
  };
}

/** Another revision that has no unit yet: "Also for revision a". */
export interface OtherRevision {
  id: string;

  label: string;
}

export interface UnitValues {
  choice: UnitChoice | null;

  x: string;

  y: string;

  z: string;

  also: boolean;

  /**
   * Not on screen as a field: the revisions that `also` is about. They stand here so that the same
   * save sent again names the same ones, also when the page was read again since.
   */
  others: readonly OtherRevision[];
}

export const NO_UNIT_VALUES: UnitValues = {
  choice: null,
  x: '',
  y: '',
  z: '',
  also: true,
  others: [],
};

const CHOICE_NAMES: Record<UnitChoice, string> = {
  mm: 'Millimetres',
  cm: 'Centimetres',
  inch: 'Inches',
  measured: 'Measured by you',
  unknown: 'I don’t know',
};

export const UNIT_FIELDS: FieldDescriptions<UnitValues> = {
  choice: {
    label: 'Unit',
    noun: 'the unit',
    show: (choice) => (choice ? CHOICE_NAMES[choice] : 'Not chosen'),
  },
  x: { label: SIDE_NAMES.x, noun: 'the width' },
  y: { label: SIDE_NAMES.y, noun: 'the depth' },
  z: { label: SIDE_NAMES.z, noun: 'the height' },
  also: { label: 'Other revisions', noun: 'the other revisions' },
  others: { label: 'Which revisions', noun: 'the revisions', same: () => true },
};

/** Sides from two devices never end up in one size that nobody measured. */
export const UNIT_GROUPS: readonly FieldGroup<UnitValues>[] = [
  { keys: ['x', 'y', 'z'], label: 'Measured size', noun: 'the measured size' },
];

/** What the dialog can ask about a size. */
export type UnitQuestion =
  /** The file has numbers without a unit. */
  | 'unit'
  /** The model has no revision yet, so there is no file to ask about. */
  | 'model_size'
  /** The file says its unit, or there is no shape to measure in: only the owner's own size. */
  | 'own_size';

export function questionAbout(
  size: SizeView | null | undefined,
  hasRevision: boolean,
): UnitQuestion {
  if (!hasRevision) {
    return 'model_size';
  }

  return size?.file_numbers && !size.file_has_unit ? 'unit' : 'own_size';
}

/** `null` when the revision isn't there (any more). */
export function sizeFor(page: ModelPageView, revisionId: string | null): SizeView | null {
  return revisionId === null
    ? page.size
    : (page.revisions.find((one) => one.id === revisionId)?.size ?? null);
}

/** What is stored now, so that a change on another device is noticed and can be asked about. */
export function storedUnit(page: ModelPageView, revisionId: string | null): UnitValues {
  const size = sizeFor(page, revisionId);
  const measured = size?.measured;
  const side = (name: (typeof SIDES)[number]) =>
    measured?.[name] ? String(Number(measured[name])) : '';
  const question = questionAbout(size, revisionId !== null);

  return {
    choice: question === 'own_size' ? 'measured' : storedChoice(size),
    x: side('x'),
    y: side('y'),
    z: side('z'),
    also: true,
    others:
      question === 'unit'
        ? page.revisions
            .filter((one) => one.id !== revisionId && one.size.origin === 'assumed_mm')
            .map(({ id, label }) => ({ id, label }))
        : [],
  };
}

function storedChoice(size: SizeView | null): UnitChoice | null {
  switch (size?.origin) {
    case 'measured':
      return 'measured';
    case 'set_by_you':
      return unitOf(size.mm_per_unit);
    case 'assumed_mm':
      return null;
    default:
      // Numbers without a size: the owner said that he doesn't know the unit.
      return size?.file_numbers ? 'unknown' : null;
  }
}

function unitOf(mmPerUnit: string | null): UnitChoice | null {
  const units = Object.keys(MM_PER_UNIT) as (keyof typeof MM_PER_UNIT)[];

  return units.find((unit) => MM_PER_UNIT[unit] === Number(mmPerUnit)) ?? null;
}
