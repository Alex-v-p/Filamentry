/** Started and Ended of a print logged by hand (D6, "Result form", field 5). */
import { localDay, parseInstant } from '../../../core/format/instant';
import { localMoment, resolveLocalTime } from '../../ui/forms';
import { missingTimeProblem } from '../../ui/forms/values/local-time';
import type { Answers, MomentAnswer } from './answers';
import type { FormContext } from './form-state';

export type WhichMoment = 'started' | 'ended';

/** The mistake at each of the two fields. Empty when the field shows what is wrong itself. */
export interface MomentProblem {
  day?: string;

  time?: string;
}

/** What the server knows. A print that still runs has no end, whatever was reported last. */
function savedInstant(context: FormContext, which: WhichMoment): string | null {
  const { attempt, facts } = context;

  if (!attempt) {
    return null;
  }

  if (which === 'started') {
    return attempt.started_at;
  }

  return attempt.state === 'running' ? null : facts.end.ended_by;
}

function asMoment(instant: string | null): MomentAnswer {
  const milliseconds = parseInstant(instant);

  return milliseconds === null ? { day: null, time: null } : localMoment(milliseconds);
}

/** What stands in the two fields: what the owner filled in, else what was saved. */
export function shownMoment(
  context: FormContext,
  answers: Answers,
  which: WhichMoment,
): MomentAnswer {
  return answers[which] ?? asMoment(savedInstant(context, which));
}

/** Null when it is empty or can't be read; `momentProblem` tells which. */
export function momentInstant(moment: MomentAnswer | undefined): string | null {
  if (!moment?.day || !moment.time) {
    return null;
  }

  const resolved = resolveLocalTime(moment.day, moment.time);

  return resolved.exists ? resolved.instant : null;
}

/** The moment to save. The same minute as before keeps its seconds. */
export function instantOf(
  context: FormContext,
  answers: Answers,
  which: WhichMoment,
): string | null {
  const saved = savedInstant(context, which);
  const shown = shownMoment(context, answers, which);

  return isSameMoment(shown, asMoment(saved)) ? saved : momentInstant(shown);
}

/** Whether the owner gave the print another start or end than the server knows. */
export function hasOtherTimes(context: FormContext, answers: Answers): boolean {
  return (['started', 'ended'] as const).some(
    (which) => instantOf(context, answers, which) !== savedInstant(context, which),
  );
}

export function isSameMoment(first: MomentAnswer, second: MomentAnswer): boolean {
  return (
    first.day === second.day &&
    first.time === second.time &&
    !!first.isUnreadable === !!second.isUnreadable
  );
}

/** Both empty is fine: the times are optional. */
export function momentProblem(
  { day, time, isUnreadable }: MomentAnswer,
  latestMs: number | null = null,
): MomentProblem | null {
  if (isUnreadable) {
    return {};
  }

  if (!day && !time) {
    return null;
  }

  if (!day) {
    return { day: 'Enter the day.' };
  }

  const future = 'A print cannot be logged in the future.';
  const latestDay = latestMs === null ? null : localDay(new Date(latestMs).toISOString());

  if (latestDay && day > latestDay) {
    return { day: future };
  }

  if (!time) {
    return { time: 'Enter the time.' };
  }

  const missing = missingTimeProblem(day, time);

  if (missing) {
    return { time: missing };
  }

  const instant = momentInstant({ day, time });

  return latestMs !== null && instant !== null && Date.parse(instant) > latestMs
    ? { time: future }
    : null;
}
