/** Turns the answer of `GET /catalogue/compare` into what the Compare page shows. */
import type { components } from '../../../core/api/generated/api';
import { fromThousandths, toThousandths } from '../../../core/format/decimal';
import { formatGramsAmount } from '../../../shared/ui/numbers';
import type {
  CompareAmount,
  CompareDifference,
  CompareRow,
  CompareSide,
  Comparison,
  PrintResult,
  RevisionChoice,
  UnitOrigin,
} from '../compare/compare-types';
import type { ModelPageView } from '../data/model-types';
import { REVISION_STATUS } from '../data/model-words';
import { materialText } from '../details/detail-rows';

type Answer = components['schemas']['ModelComparison'];

type Side = Answer['first'];

type RowAnswer = Answer['rows'][number];

type Difference = RowAnswer['differences'][number];

/** The newer one on the right: the one in use, against the next older one, else the next newer. */
export function defaultSides(page: ModelPageView): [string, string] | null {
  const ordered = [...page.revisions].sort((first, second) =>
    first.added_at.localeCompare(second.added_at),
  );
  const at = Math.max(
    ordered.findIndex((one) => one.is_in_use),
    0,
  );
  const inUse = ordered[at];
  const other = ordered[at - 1] ?? ordered[at + 1];

  return inUse && other ? [other.id, inUse.id] : null;
}

export function revisionChoices(page: ModelPageView): RevisionChoice[] {
  const newest = page.revisions
    .map((one) => one.added_at)
    .sort()
    .at(-1);

  return page.revisions.map((one) => ({
    revisionId: one.id,
    label: one.label,
    note: one.note,
    isNewest: one.added_at === newest,
  }));
}

export function comparisonOf(answer: Answer): Comparison {
  return {
    left: sideOf(answer.first),
    right: sideOf(answer.second),
    sameness: null,
    rows: answer.rows.map((row) => rowOf(row, answer.first, answer.second)),
  };
}

function sideOf(side: Side): CompareSide {
  const perUnit = side.size.mm_per_unit ? Number(side.size.mm_per_unit) : null;
  const storedFileId = side.view_stored_file_id;

  return {
    modelId: side.model_id,
    modelName: side.model_name,
    revisionId: side.revision_id,
    label: side.label,
    status: side.status,
    isInUse: side.is_in_use,
    view: storedFileId
      ? {
          title: `${side.model_name}, revision ${side.label}`,
          fileId: storedFileId,
          fileName: side.model_name,
          standing: { kind: 'readable' },
          pictureUrl: `/api/v1/library/files/${storedFileId}/thumbnail`,
          full: null,
          holeCount: null,
          isUnitAssumed: side.size.origin === 'assumed_mm',
        }
      : null,
    factor: perUnit,
    unitOrigin: unitOrigin(side, perUnit),
    unit: chosenUnit(side, perUnit),
  };
}

function unitOrigin(side: Side, perUnit: number | null): UnitOrigin {
  if (perUnit === null) {
    return 'unknown';
  }

  if (side.size.origin === 'assumed_mm') {
    return 'assumed';
  }

  return side.size.origin === 'set_by_you' ? 'owner' : 'file';
}

function chosenUnit(side: Side, perUnit: number | null): CompareSide['unit'] {
  if (side.size.origin !== 'set_by_you') {
    return null;
  }

  return perUnit === 1 ? 'mm' : perUnit === 10 ? 'cm' : perUnit === 25.4 ? 'inch' : null;
}

function rowOf(row: RowAnswer, first: Side, second: Side): CompareRow {
  return {
    key: row.row,
    left: amountOf(row.row, first),
    right: amountOf(row.row, second),
    difference: differenceOf(row),
  };
}

function amountOf(row: RowAnswer['row'], side: Side): CompareAmount | null {
  const size = side.size.value;

  switch (row) {
    case 'height':
      return size ? { kind: 'length', mm: Number(size.z) } : { kind: 'unknown' };
    case 'footprint':
      return size
        ? { kind: 'footprint', widthMm: Number(size.x), depthMm: Number(size.y) }
        : { kind: 'unknown' };
    case 'note':
      return side.note ? { kind: 'text', text: side.note } : null;
    case 'material': {
      const text = materialText(side.material);

      return text ? { kind: 'text', text } : { kind: 'unknown' };
    }
    case 'used':
      return side.used_g
        ? { kind: 'grams', grams: side.used_g, isExact: false }
        : { kind: side.last_good_print ? 'unknown' : 'no_good_print' };
    case 'estimate':
      return estimateOf(side);
    case 'print_time':
      return side.print_time_s === null
        ? { kind: 'unknown' }
        : { kind: 'seconds', seconds: side.print_time_s };
    case 'result':
      return resultAmount(side);
  }
}

function estimateOf({ estimate }: Side): CompareAmount {
  if (!estimate?.known_g) {
    return { kind: 'no_estimate' };
  }

  return estimate.is_complete
    ? { kind: 'grams', grams: estimate.known_g, isExact: true }
    : { kind: 'text', text: `At least ${formatGramsAmount(estimate.known_g, 'exact')}` };
}

/** A fit result can be given without a print, and then nothing says "Printed". */
function resultAmount(side: Side): CompareAmount {
  const hasFit = side.status === 'fits' || side.status === 'poor_fit';

  return hasFit && !side.last_good_print
    ? { kind: 'text', text: REVISION_STATUS[side.status].words }
    : { kind: 'result', result: resultOf(side) };
}

function resultOf(side: Side): PrintResult {
  switch (side.status) {
    case 'fits':
      return 'printed_fits';
    case 'poor_fit':
      return 'printed_poor_fit';
    case 'print_failed':
      return 'print_failed';
    default:
      return side.last_good_print ? 'good' : 'not_checked';
  }
}

/** The second one against the first: smaller and shorter count as negative. */
const NEGATIVE = new Set(['shorter', 'narrower', 'less_deep', 'less', 'less_long']);

function signed(difference: Difference): number {
  const amount = Number(difference.amount);

  return NEGATIVE.has(difference.code) ? -amount : amount;
}

function differenceOf(row: RowAnswer): CompareDifference | null {
  const [first] = row.differences;

  if (!first) {
    return null;
  }

  if (first.code === 'same' || first.code === 'different') {
    return { code: first.code };
  }

  if (first.code === 'cant_compare') {
    return { code: 'cannot_compare' };
  }

  switch (row.row) {
    case 'height':
      return { code: 'height', mm: signed(first) };
    case 'footprint': {
      const along = (codes: string[]) =>
        row.differences.filter((one) => codes.includes(one.code)).map(signed)[0] ?? 0;

      return {
        code: 'footprint',
        widthMm: along(['wider', 'narrower']),
        depthMm: along(['deeper', 'less_deep']),
      };
    }
    case 'print_time':
      return { code: 'seconds', seconds: signed(first) };
    default: {
      const thousandths = toThousandths(first.amount);
      const sign = NEGATIVE.has(first.code) ? -1n : 1n;

      return thousandths === null
        ? { code: 'cannot_compare' }
        : {
            code: 'grams',
            grams: fromThousandths(thousandths * sign, 3),
            isExact: row.row === 'estimate',
          };
    }
  }
}
