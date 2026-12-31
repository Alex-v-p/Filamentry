/** What the form shows now: the server's facts with the owner's answers on top. Pure. */
import type { Answers, Choice, LeftOut } from './answers';
import type {
  AttemptView,
  FitResult,
  LogAttemptRequest,
  PartLine,
  ResultFormFacts,
  SavedResult,
} from './api-types';
import { carriedOver, linesWithKeptGrams } from './carried-over';
import { ShownFields, shownFields } from './fields-shown';
import {
  LineSource,
  LineState,
  addedLineState,
  leftOutOf,
  formLineKeys,
  lineKeys,
  lineState,
} from './line-values';
import { Goods, goodsForResult } from './parts-rules';
import type { ResultFormInput } from './result-form-types';
import { questionAbout, answerFromTimes } from './weighing-questions';

export interface FormContext {
  input: ResultFormInput;

  /** Only a direct card action can supply answers. A sheet uses the owner's edits. */
  startAsShown?: ResultFormInput['displayed'];

  facts: ResultFormFacts;

  /** Null while a print is being logged. */
  attempt: AttemptView | null;

  /** In the log: what the facts were asked for. */
  draft?: LogAttemptRequest;
}

export interface PartState {
  typed?: string;
  line: PartLine;

  good: number | null;

  fit: FitResult;

  /** In the list of parts: "Does it fit?" stands under this one. */
  showsFit: boolean;
}

export interface LineEntry {
  state: LineState;

  /** Null for a line that the owner added. */
  source: LineSource | null;
}

export interface FormState {
  result: Choice | null;

  parts: PartState[];

  lines: LineEntry[];

  /** Typed grams that no line has any more. */
  leftOver: readonly LeftOut[];

  shown: ShownFields;
}

/** What was saved before: the result that waits, else the one that counts. */
export function savedResult({ facts }: FormContext): SavedResult | null {
  return facts.proposal ?? facts.saved;
}

export function isByHand({ facts }: FormContext): boolean {
  return facts.said === 'by_hand';
}

export function isRunning({ attempt }: FormContext): boolean {
  return attempt?.state === 'running';
}

export function hasSeveralPieces({ facts, input }: FormContext): boolean {
  return (
    facts.parts.length > 1 ||
    (facts.parts[0]?.copies ?? 1) > 1 ||
    (input.focus === 'pieces' && facts.parts.length > 0)
  );
}

export function defaultResult(context: FormContext): Choice | null {
  const saved = savedResult(context);

  if (saved?.result) {
    return saved.result;
  }

  if (context.input.use === 'log') {
    return 'good';
  }

  switch (context.facts.said) {
    case 'finished':
      return 'good';
    case 'failed':
      return 'failed';
    case 'cancelled':
      return 'cancelled';
    default:
      // Ended unseen, or logged by hand without a result: nothing is chosen beforehand.
      return null;
  }
}

export function formState(context: FormContext, given: Answers): FormState {
  // Before anything is saved: the lines can have changed since the owner filled them in.
  const answers = carriedOver(given, context.facts.lines);
  const result = answers.result !== undefined ? answers.result : defaultResult(context);
  const parts = partStates(context, answers, result);

  return {
    result,
    parts,
    lines: lineEntries(context, answers, result),
    leftOver: leftOver(answers),
    shown: shownFields({
      use: context.input.use,
      result,
      hasSeveralPieces: hasSeveralPieces(context),
      isByHand: isByHand(context),
      isRunning: isByHand(context) && isRunning(context),
      hasSavedFit: !!savedResult(context)?.parts.some((part) => part.fit !== null),
      asksFit: context.facts.parts.some((part) => part.asks_fit),
      canWeigh: context.facts.can_weigh,
    }),
  };
}

function leftOver({ kept = [] }: Answers): LeftOut[] {
  return kept.flatMap(({ answer }) => {
    const leftOut = leftOutOf(answer.amount);

    return leftOut ? [{ ...leftOut, spool: answer.of?.label ?? 'another spool' }] : [];
  });
}

function partStates(context: FormContext, answers: Answers, result: Choice | null): PartState[] {
  const saved = savedResult(context);
  const lines = context.facts.parts;
  const counts = lines.map((line) => ({ id: line.revision_id, copies: line.copies }));

  const before: Goods = {};

  for (const line of lines) {
    const savedPart = saved?.parts.find((part) => part.revision_id === line.revision_id);

    before[line.revision_id] = savedPart ? savedPart.good : line.good;
  }

  const filled =
    saved && result === saved.result
      ? before
      : goodsForResult(result, counts, result === 'partly_good' ? {} : before);

  return lines.map((line) => {
    const answer = answers.parts[line.revision_id];
    const savedPart = saved?.parts.find((part) => part.revision_id === line.revision_id);

    const good = answer?.good !== undefined ? answer.good : (filled[line.revision_id] ?? null);
    // One part with one piece has its own question; here only what the plan waits for.
    const wasSaved = context.input.use === 'change' && !!savedPart && savedPart.fit !== null;

    return {
      line,
      good,
      typed: answer?.typed,
      fit: answer?.fit ?? savedPart?.fit ?? line.fit ?? 'untested',
      showsFit: hasSeveralPieces(context) && !!good && (line.asks_fit || wasSaved),
    };
  });
}

function lineSources(context: FormContext): LineSource[] {
  const result = savedResult(context);
  const saved = result?.lines ?? [];
  const suggested = context.attempt?.suggested_lines ?? [];
  const savedIds = saved.map((line) => (line as { line_id?: string | null }).line_id);
  const savedKeys = lineKeys(saved.map((line) => ({ ...line, spoolId: line.spool_id })));
  const keys = formLineKeys(context.facts.lines);

  return context.facts.lines.map((server, index) => {
    const id = (server as LineSource['server']).line_id;
    const savedIndex = id ? savedIds.indexOf(id) : savedKeys.indexOf(keys[index]);
    const spoolId = server.spool?.spool_id ?? null;

    return {
      key: keys[index],
      server,
      saved: isRunning(context) && !result?.result ? null : (saved[savedIndex] ?? null),
      savedAt: result?.saved_at ?? null,
      estimateProvenance:
        suggested.find((line) => line.spool_id === spoolId && line.channel === server.channel)
          ?.provenance ?? null,
    };
  });
}

function lineEntries(context: FormContext, answers: Answers, result: Choice | null): LineEntry[] {
  const held = linesWithKeptGrams(answers, context.facts.lines);
  const fromServer = lineSources(context).map((source) => {
    const answer = answers.lines[source.key] ?? {};
    const question = questionAbout(context, answers, source.server, answer);

    const timed = answerFromTimes(context, answers, question);

    return {
      source,
      state: lineState(source, answer, result, question, held.has(source.key), timed),
    };
  });
  const added = answers.added.map((line) => {
    const question = questionAbout(context, answers, null, line);

    return {
      source: null,
      state: addedLineState(line, question, answerFromTimes(context, answers, question)),
    };
  });

  return [...fromServer, ...added];
}
