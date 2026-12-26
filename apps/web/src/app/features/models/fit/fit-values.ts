/** The fields of "Did it fit?" (M16, M17): what it opens with, and what it sends. */
import { localDay } from '../../../core/format/instant';
import type { components } from '../../../core/api/generated/api';
import type { LocalDay } from '../../../shared/ui/forms';
import type { Revision } from '../data/model-types';
import { SIDES, Side, measuredBody, parseSide } from '../units/measured';

export type Verdict = components['schemas']['FitResult'];

type Reason = components['schemas']['FitReason'];

export interface FitValues {
  verdict: Verdict | null;

  tooTight: boolean;

  tooLoose: boolean;

  somethingElse: boolean;

  /** The attempt tried, or `''` for none. */
  printId: string;

  date: LocalDay | null;

  note: string;

  x: string;

  y: string;

  z: string;

  useNow: boolean;
}

export interface PrintToTry {
  id: string;

  /** The day it ended, or `null` when that isn't known. */
  day: LocalDay | null;
}

/** The newest confirmed print, its day and the revision's note; stored answers win. */
export function firstValues(
  revision: Revision,
  prints: readonly PrintToTry[],
  otherFits: boolean,
  today: LocalDay,
): FitValues {
  const fit = revision.fit;
  const tried = prints[0];
  const measured = revision.size.measured;
  const isUntouched = !fit || fit.verdict === 'untested';

  return {
    verdict: isUntouched ? null : fit.verdict,
    tooTight: fit?.reasons.includes('too_tight') ?? false,
    tooLoose: fit?.reasons.includes('too_loose') ?? false,
    somethingElse: fit?.reasons.includes('something_else') ?? false,
    printId: fit ? (fit.attempt_id ?? '') : (tried?.id ?? ''),
    date: fit?.noted_on ?? tried?.day ?? today,
    note: revision.note ?? '',
    x: measured?.x ? String(Number(measured.x)) : '',
    y: measured?.y ? String(Number(measured.y)) : '',
    z: measured?.z ? String(Number(measured.z)) : '',
    // Ticked when this revision is in use or no other one fits.
    useNow: revision.is_in_use || !otherFits,
  };
}

export function fitBody(values: FitValues, version: number) {
  const verdict = values.verdict!;

  if (verdict === 'untested') {
    return { version, verdict, reasons: [], use_now: false };
  }

  const reasons: Reason[] = [];

  if (verdict === 'poor_fit') {
    if (values.tooTight) reasons.push('too_tight');
    if (values.tooLoose) reasons.push('too_loose');
    if (values.somethingElse) reasons.push('something_else');
  }

  return {
    version,
    verdict,
    reasons,
    note: values.note.trim() || null,
    noted_on: values.date,
    attempt_id: values.printId || null,
    measured_mm: measuredBody(values),
    use_now: verdict === 'fit_confirmed' && values.useNow,
  };
}

/** The day of a print, for the list and the date that follows the chosen one. */
export function dayOfPrint(finishedAt: string | null): LocalDay | null {
  return localDay(finishedAt);
}

const FAR_OFF_SHARE = 0.2;

const TYPED_IN_ANOTHER_UNIT = [25.4, 10] as const;

export type FarOff = { kind: 'convert'; factor: number } | { kind: 'scaled' } | null;

/** More than a fifth off: inches or centimetres typed as millimetres, or a scaled print. */
export function farOff(values: FitValues, fileMm: Record<Side, number> | null): FarOff {
  if (!fileMm) {
    return null;
  }

  const ratios = SIDES.flatMap((side) => {
    const measured = parseSide(values[side]);

    return measured ? [fileMm[side] / measured] : [];
  });

  if (!ratios.some((ratio) => Math.abs(1 / ratio - 1) > FAR_OFF_SHARE)) {
    return null;
  }

  const factor = TYPED_IN_ANOTHER_UNIT.find((one) =>
    ratios.every((ratio) => Math.abs(ratio / one - 1) <= FAR_OFF_SHARE),
  );

  return factor ? { kind: 'convert', factor } : { kind: 'scaled' };
}

export function converted(text: string, factor: number): string {
  const measured = parseSide(text);

  return measured ? String(Math.round(measured * factor * 1000) / 1000) : text;
}
