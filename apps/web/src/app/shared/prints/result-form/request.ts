/**
 * The requests of the form. The page decides no hold, and adds up no grams except in `wholePrint`.
 */
import type { Answers, PhotoAnswer, PrintedThing } from './answers';
import type {
  ConfirmRequest,
  ContentResultRequest,
  LogAttemptRequest,
  UsageLineRequest,
} from './api-types';
import { FormContext, FormState } from './form-state';
import { usageLine } from './line-values';
import { instantOf, momentInstant } from './print-times';
import type { ResultFormInput } from './result-form-types';

export function confirmRequest(
  context: FormContext,
  state: FormState,
  answers: Answers,
): ConfirmRequest {
  const attempt = context.attempt!;
  const result = state.result === 'running' ? null : state.result;
  const request: ConfirmRequest = {
    version: attempt.version,
    basis: context.facts.basis,
    result,
    lines: linesOf(state),
    contents: contentsOf(state),
    not_used: [],
  };

  // Left out means unchanged.
  if (answers.note !== undefined) {
    request.notes = answers.note;
  }

  if (answers.photo) {
    request.photo = photoChoice(answers.photo);
  }

  if (state.shown.times && (answers.started || answers.ended)) {
    request.times = {
      started_at: instantOf(context, answers, 'started'),
      ended_at: instantOf(context, answers, 'ended'),
    };
  }

  // A print that booked before is corrected, never booked beside its first booking.
  if (attempt.usage_confirmed) {
    request.corrects = attempt.settlement_number;
  }

  return request;
}

/**
 * What the log asks its lines and parts for: the printed thing, its times and whether it still
 * prints. The rest of the form decides nothing about them.
 */
export function draftRequest(input: ResultFormInput, answers: Answers): LogAttemptRequest {
  const { printed, started, ended } = answers;
  const isStillPrinting = answers.result === 'running';

  return {
    name: null,
    plate_id: printed?.plateId ?? null,
    revision_id: printed?.plateId ? null : (printed?.revisionId ?? null),
    planned_run_id: plannedRunOf(input, printed),
    copies: 1,
    imported: false,
    started_at: momentInstant(started),
    ended_at: isStillPrinting ? null : momentInstant(ended),
    contents: [],
    ...(isStillPrinting ? { status: 'started' } : { result: 'good' }),
  };
}

export function logRequest(
  context: FormContext,
  state: FormState,
  answers: Answers,
): LogAttemptRequest {
  const printed = answers.printed;
  const isStillPrinting = state.result === 'running';
  const request: LogAttemptRequest = {
    name: printed?.name.trim() || null,
    plate_id: printed?.plateId ?? null,
    revision_id: printed?.plateId ? null : (printed?.revisionId ?? null),
    copies: 1,
    imported: false,
    started_at: instantOf(context, answers, 'started'),
    ended_at: isStillPrinting ? null : instantOf(context, answers, 'ended'),
    lines: linesOf(state),
    contents: isStillPrinting ? [] : contentsOf(state),
    notes: answers.note ?? null,
  };

  if (context.input.use === 'log') {
    request.planned_run_id = plannedRunOf(context.input, printed);
  }

  if (isStillPrinting) {
    request.status = 'started';
  } else {
    request.result = state.result === 'running' ? null : state.result;

    if (answers.photo) {
      request.photo = photoChoice(answers.photo);
    }
  }

  return request;
}

/**
 * The planned print that was asked about ("Mark as printed" in the planner), as long as its plate
 * is still the chosen one. Of a plate that is only chosen here the server says which planned print
 * it is: a print from before the plan is none.
 */
function plannedRunOf(input: ResultFormInput, printed: PrintedThing | undefined): string | null {
  if (input.use !== 'log') {
    return null;
  }

  const about = input.about;

  return about?.plannedRunId && printed?.plateId === about.plateId ? about.plannedRunId : null;
}

function linesOf(state: FormState): UsageLineRequest[] {
  const lines = state.lines.map(({ state: line, source }) => {
    const request = usageLine(line, source);

    // While it prints only the spool is known.
    return state.shown.spoolOnly ? { ...request, grams: null } : request;
  });

  return lines.filter((line, index) => !isSaidBefore(line, lines.slice(0, index)));
}

/**
 * The server takes a spool and slot once. Two colours whose spool and grams are both unknown say
 * the same thing, so they go as one line; with grams nothing is left out.
 */
function isSaidBefore(line: UsageLineRequest, earlier: readonly UsageLineRequest[]): boolean {
  const saysNothing = (one: UsageLineRequest) => one.spool_id === null && one.grams === null;

  return (
    saysNothing(line) && earlier.some((one) => saysNothing(one) && one.channel === line.channel)
  );
}

function contentsOf(state: FormState): ContentResultRequest[] {
  return state.parts.flatMap(({ line, good, fit, showsFit }) => {
    if (good === null) {
      return [];
    }

    const asks = state.shown.parts ? showsFit : line.asks_fit && good > 0 && state.shown.fit;

    return [
      {
        revision_id: line.revision_id,
        good,
        failed: line.copies - good,
        fit: asks ? fit : null,
      },
    ];
  });
}

function photoChoice(photo: PhotoAnswer): ConfirmRequest['photo'] {
  return photo.kind === 'camera'
    ? { use_camera_picture: true }
    : { upload_id: photo.uploadId, use_camera_picture: false };
}
