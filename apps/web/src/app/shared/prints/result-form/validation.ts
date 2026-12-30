/** What has to be answered before a form is saved (D6, "Result form"). */
import { parsePrintGrams } from './print-grams';
import { formatTime } from '../../../core/format/instant';
import type { Answers } from './answers';
import { FormContext, FormState } from './form-state';
import { partsProblem } from './parts-rules';
import { MomentProblem, instantOf, momentProblem, shownMoment } from './print-times';

export interface Problems {
  name?: string;
  kept?: string;

  samePrint?: string;

  result?: string;

  parts?: string;

  started?: MomentProblem;

  ended?: MomentProblem;

  /** By line key: the question about a weighing. */
  weighing: Record<string, string>;

  /** By line key: the grams. */
  lines: Record<string, string>;
}

export function hasProblems(problems: Problems): boolean {
  const { weighing, lines, ...rest } = problems;

  return (
    Object.keys(rest).length > 0 ||
    Object.keys(weighing).length > 0 ||
    Object.keys(lines).length > 0
  );
}

export function problemsOf(
  context: FormContext,
  state: FormState,
  answers: Answers,
  latestStart: number | null,
  latestEnd: number | null,
): Problems {
  const problems: Problems = { weighing: {}, lines: {} };
  if ((answers.printed?.name.length ?? 0) > 300) {
    problems.name = 'Use at most 300 characters for the name.';
  }

  if (state.leftOver.length) {
    problems.kept =
      'Re-enter the earlier grams on the right line or change back. Discard any amount you no longer need.';
  }

  const counts = state.parts.map((part) => ({
    id: part.line.revision_id,
    copies: part.line.copies,
  }));
  const goods = Object.fromEntries(state.parts.map((part) => [part.line.revision_id, part.good]));
  const partsMistake = state.shown.parts ? partsProblem(state.result, counts, goods) : null;

  if (partsMistake) {
    problems.parts = partsMistake;
  }

  if (state.shown.times) {
    addTimeProblems(problems, context, state, answers, latestStart, latestEnd);
  }

  for (const { state: line } of state.lines) {
    if (state.shown.spoolOnly) {
      continue;
    }

    const { problem } = parsePrintGrams(line.grams);
    if (problem) {
      problems.lines[line.key] = problem;
    } else if (
      line.leftOut &&
      !(line.retainedTotal && !line.leftOut.after && line.canKeepSavedTotal) &&
      !line.grams.trim() &&
      !line.isUnknown
    ) {
      // A displaced entry is different from a fresh blank. Never silently lose it.
      problems.lines[line.key] = 'Fill in the grams for this line or clear the earlier amount.';
    }
  }

  const seen = new Set<string>();
  for (const { state: line } of state.lines) {
    if (!line.spool) {
      continue;
    }
    const place = line.spool.spool_id + ':' + line.channel;
    if (seen.has(place)) {
      problems.lines[line.key] = 'This spool is already on this channel. Combine the amounts.';
    }
    seen.add(place);
  }

  return problems;
}

function addTimeProblems(
  problems: Problems,
  context: FormContext,
  state: FormState,
  answers: Answers,
  latestStart: number | null,
  latestEnd: number | null,
): void {
  const startedProblem = momentProblem(shownMoment(context, answers, 'started'), latestStart);

  if (startedProblem) {
    problems.started = startedProblem;
  }

  // Its field isn't there while it still prints.
  if (state.result === 'running') {
    return;
  }

  const endedProblem = momentProblem(shownMoment(context, answers, 'ended'), latestEnd);

  if (endedProblem) {
    problems.ended = endedProblem;
    return;
  }

  const started = instantOf(context, answers, 'started');
  const ended = instantOf(context, answers, 'ended');

  if (started && ended && Date.parse(ended) < Date.parse(started)) {
    problems.ended = { time: `That’s before it started, ${formatTime(started)}.` };
  }
}
