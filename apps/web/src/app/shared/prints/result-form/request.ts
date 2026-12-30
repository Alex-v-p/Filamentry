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
    patch: true,
    override_tokens: [],
    version: attempt.version,
    basis: context.facts.basis,
    result: result ?? 'unknown',
    lines: linesOf(state),
    contents: contentsOf(state, result === attempt.owner_result ? answers : undefined),
    not_used: [],
  };

  // A note or fit edit must not rebook existing lines or adopt a new estimate.
  const dropsEstimate =
    result !== attempt.owner_result &&
    result !== 'good' &&
    context.facts.saved?.lines.some(
      (line) => line.grams != null && !['manual', 'measured'].includes(line.provenance),
    );
  if (
    (attempt.usage_confirmed ||
      (context.input.use === 'change' && result === attempt.owner_result)) &&
    !answers.added.length &&
    !Object.keys(answers.lines).length &&
    !answers.started &&
    !answers.ended &&
    !dropsEstimate
  ) {
    delete request.lines;
  }

  if (
    request.lines &&
    attempt.usage_confirmed &&
    result === attempt.owner_result &&
    !answers.started &&
    !answers.ended &&
    state.lines.every(({ state }) => !!state.lineId)
  ) {
    request.lines = request.lines.filter((_, index) => {
      const row = state.lines[index];
      return !row.source || !!answers.lines[row.state.key];
    });
    if (!request.lines.length) delete request.lines;
  }

  if (!Object.keys(answers.parts).length && attempt.owner_result === result) {
    delete request.contents;
  }

  if (context.input.use === 'change' && attempt.origin === 'manual' && answers.printed)
    Object.assign(request, { name: answers.printed.name.trim() });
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
    model_id: printed?.modelId ?? null,
    outside_plan: input.outsidePlan ?? !plannedRunOf(input, printed),
    plate_id: printed?.plateId ?? null,
    revision_id: printed?.plateId ? null : (printed?.revisionId ?? null),
    planned_run_id: plannedRunOf(input, printed),
    copies: 1,
    imported: false,
    override_tokens: [],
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
    model_id: printed?.modelId ?? null,
    outside_plan: context.input.outsidePlan ?? !plannedRunOf(context.input, printed),
    basis: context.facts.basis,
    plate_id: printed?.plateId ?? null,
    revision_id: printed?.plateId ? null : (printed?.revisionId ?? null),
    copies: 1,
    imported: false,
    override_tokens: [],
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
    const seen = context.startAsShown;
    if (request.planned_run_id && seen && (seen.ids?.length || seen.spools?.length === 0)) {
      // An actionable card can also explicitly show “Spool unknown”. A
      // suggestion returned after the tap is not the spool the owner saw.
      const shown = (seen.ids ?? []).map((id, index) => ({
        spool_id: id || null,
        channel: seen.channels?.[index] ?? null,
      }));
      // A late draft can fill in missing colours, never replace choices seen
      // at the tap. One unknown position still describes one physical line.
      const remaining = [...context.facts.lines];
      for (const row of shown) {
        const index = remaining.findIndex((line) => line.channel === row.channel);
        if (index >= 0) remaining.splice(index, 1);
      }
      while (shown.length < context.facts.lines.length) {
        const line = remaining.shift();
        shown.push({
          spool_id: null,
          channel: context.facts.lines.length > 1 ? (line?.channel ?? null) : null,
        });
      }
      if (!shown.length) shown.push({ spool_id: null, channel: null });
      request.lines = shown.map(
        (row) =>
          ({
            ...row,
            grams: null,
            provenance: 'manual',
          }) as UsageLineRequest,
      );
    }
  } else {
    request.result = state.result === 'running' ? null : (state.result ?? 'unknown');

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
  if (input.use !== 'log' || input.outsidePlan) {
    return null;
  }

  const about = input.about;

  return about?.plannedRunId && printed?.plateId === about.plateId ? about.plannedRunId : null;
}

function linesOf(state: FormState): UsageLineRequest[] {
  return state.lines.map(({ state: line, source }) => {
    const request = usageLine(line, source);

    // While it prints only the spool is known.
    return state.shown.spoolOnly ? { ...request, grams: null } : request;
  });
}

function contentsOf(state: FormState, patch?: Answers): ContentResultRequest[] {
  return state.parts.flatMap<ContentResultRequest>(({ line, good, fit, showsFit }) => {
    const change = patch?.parts[line.revision_id];
    if (patch && !change) {
      return [];
    }
    if (change?.fit !== undefined && change.good === undefined) {
      return [{ revision_id: line.revision_id, fit: change.fit }];
    }
    if (good === null) {
      return change?.good === null
        ? [{ revision_id: line.revision_id, good: null, failed: null }]
        : [];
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
