/** What has to be answered before a form is saved (D6, "Result form"). */
import { parseGrams } from '../../ui/forms';
import { formatTime } from '../../../core/format/instant';
import type { Answers } from './answers';
import { FormContext, FormState } from './form-state';
import { partsProblem } from './parts-rules';
import { MomentProblem, instantOf, momentProblem, shownMoment } from './print-times';

export interface Problems {
  name?: string;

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

export function problemsOf(context: FormContext, state: FormState, answers: Answers): Problems {
  const problems: Problems = { weighing: {}, lines: {} };
  const { use } = context.input;

  const printed = answers.printed;

  if (use === 'log' && !printed?.name.trim() && !printed?.plateId && !printed?.revisionId) {
    problems.name = 'Give the print a name.';
  }

  // The server insists only for a print the printer reported.
  const asksSamePrint = context.facts.same_print && context.attempt?.origin === 'observed';

  if (use === 'confirm' && asksSamePrint) {
    problems.samePrint = 'Choose an answer.';
  }

  if (state.result === null) {
    problems.result = 'Choose how it went, or Don’t know yet.';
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
    addTimeProblems(problems, context, state, answers);
  }

  for (const { state: line } of state.lines) {
    if (state.shown.spoolOnly) {
      continue;
    }

    if (line.asksWeighing && line.weighed === null) {
      problems.weighing[line.key] = 'Choose an answer.';
    }

    const { problem } = parseGrams(line.grams);

    if (problem !== null) {
      problems.lines[line.key] = problem;
    } else if (!line.isUnknown && line.grams.trim() === '' && use !== 'log') {
      // Only in the log an empty field simply counts as "Don't know yet".
      problems.lines[line.key] = 'Fill in the grams, or choose Don’t know yet.';
    }
  }

  return problems;
}

function addTimeProblems(
  problems: Problems,
  context: FormContext,
  state: FormState,
  answers: Answers,
): void {
  const startedProblem = momentProblem(shownMoment(context, answers, 'started'));

  if (startedProblem) {
    problems.started = startedProblem;
  }

  // Its field isn't there while it still prints.
  if (state.result === 'running') {
    return;
  }

  const endedProblem = momentProblem(shownMoment(context, answers, 'ended'));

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
