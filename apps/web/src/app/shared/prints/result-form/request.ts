/** The requests of the form. The page adds up no grams and decides no hold. */
import type { Answers, PhotoAnswer } from './answers';
import type {
  ConfirmRequest,
  ContentResultRequest,
  LogAttemptRequest,
  UsageLineRequest,
} from './api-types';
import { FormContext, FormState, isRunning } from './form-state';
import { usageLine } from './line-values';
import { instantOf } from './validation';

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
      started_at: answers.started ? instantOf(answers.started) : attempt.started_at,
      ended_at: answers.ended ? instantOf(answers.ended) : knownEnd(context),
    };
  }

  // A print that booked before is corrected, never booked beside its first booking.
  if (attempt.usage_confirmed) {
    request.corrects = attempt.settlement_number;
  }

  return request;
}

/** A print that still runs has no end, whatever the server stores as the last report. */
function knownEnd(context: FormContext): string | null {
  return isRunning(context) ? null : context.facts.end.ended_by;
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
    started_at: instantOf(answers.started),
    ended_at: isStillPrinting ? null : instantOf(answers.ended),
    lines: linesOf(state),
    contents: isStillPrinting ? [] : contentsOf(state),
    notes: answers.note ?? null,
  };

  if (context.input.use === 'log') {
    request.planned_run_id = context.input.about?.plannedRunId ?? null;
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

function linesOf(state: FormState): UsageLineRequest[] {
  return state.lines.map(({ state: line, source }) => {
    const request = usageLine(line, source);

    // While it prints only the spool is known.
    return state.shown.spoolOnly ? { ...request, grams: null } : request;
  });
}

function contentsOf(state: FormState): ContentResultRequest[] {
  return state.parts.flatMap(({ line, good, fit }) => {
    if (good === null) {
      return [];
    }

    const asks = line.asks_fit && good > 0 && state.shown.fit;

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
