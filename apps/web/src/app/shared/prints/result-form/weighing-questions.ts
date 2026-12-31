/**
 * The question about a weighing for a spool that the owner chose, or with other times than the
 * server knows (D6, "Weighed during the print"). The facts of the form only have it for the spools
 * and times of the print itself, so these are asked for apart.
 */
import { Observable, catchError, map, throwError } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { ApiProblem } from '../../../core/api/problem';
import { parseInstant } from '../../../core/format/instant';
import type { Answers, FoundWeighings, LineAnswer } from './answers';
import type { ConfirmRequest, FormLine, UsageLineRequest, WeighingQuestion } from './api-types';
import type { FormContext } from './form-state';
import { formLineKeys, isSpoolOf } from './line-values';
import { hasOtherTimes, instantOf } from './print-times';
import { draftRequest } from './request';

type Questions = FoundWeighings['questions'];

/** An exact end orders the weighing even when the start is unknown. */
export function answerFromTimes(
  context: FormContext,
  answers: Answers,
  question: WeighingQuestion | null,
): 'yes' | 'no' | null {
  const weighedAt = parseInstant(question?.effective_weighed_at);

  if (weighedAt === null) {
    return null;
  }

  const { facts, input } = context;
  const entered = input.use === 'log' || answers.ended !== undefined;
  const end = entered ? instantOf(context, answers, 'ended') : facts.end.ended_by;
  const latest = parseInstant(end);

  if (latest !== null && latest <= weighedAt) {
    return 'yes';
  }

  if (question?.seen_running) {
    // This form asks whether the owner knows the amount after the weighing.
    return null;
  }

  const earliest = entered || facts.end.is_seen ? latest : parseInstant(facts.end.earliest_at);

  return earliest !== null && weighedAt < earliest ? 'no' : null;
}

/** The ledger only looks for a weighing when something comes off. Nothing of this is stored. */
const A_LITTLE_G = '0.001';

/** The question about the spool that is on a line now; `server` is null for an added line. */
export function questionAbout(
  context: FormContext,
  answers: Answers,
  server: FormLine | null,
  answer: LineAnswer,
): WeighingQuestion | null {
  const spool = answer.spool !== undefined ? answer.spool : server?.spool;

  if (!spool) {
    return null;
  }

  const { weighings } = answers;
  const found =
    weighings?.about === weighingsKey(context, answers)
      ? weighings.questions[spool.spool_id]
      : undefined;

  if (found) {
    return found;
  }

  const isAsServerKnows =
    !!server && isSpoolOf(server, answer) && !hasUncoveredTimes(context, answers);

  return isAsServerKnows ? (server.question ?? null) : null;
}

/** What an answer about weighings is good for: the facts of the form and the times in it. */
export function weighingsKey(context: FormContext, answers: Answers): string {
  return JSON.stringify([
    context.facts.basis,
    instantOf(context, answers, 'started'),
    instantOf(context, answers, 'ended'),
  ]);
}

/** The spools whose weighings the form's own facts say nothing about. */
export function spoolsToAskAbout(context: FormContext, answers: Answers): string[] {
  const { lines } = context.facts;
  const keys = formLineKeys(lines);
  const isAskingAll = hasUncoveredTimes(context, answers);

  const onLines = lines.flatMap((server, index) => {
    const answer = answers.lines[keys[index]] ?? {};
    const spool = answer.spool !== undefined ? answer.spool : server.spool;

    return spool && (isAskingAll || !isSpoolOf(server, answer)) ? [spool.spool_id] : [];
  });
  const added = answers.added.flatMap(({ spool }) => (spool ? [spool.spool_id] : []));

  return [...new Set([...onLines, ...added])].sort();
}

/** The facts of the log are always asked with the times in the form, those of a print never. */
function hasUncoveredTimes(context: FormContext, answers: Answers): boolean {
  return context.input.use !== 'log' && hasOtherTimes(context, answers);
}

export function askAboutWeighings(
  api: ApiClient,
  context: FormContext,
  answers: Answers,
  spoolIds: readonly string[],
): Observable<Questions> {
  return context.input.use === 'log'
    ? askWithDraft(api, context, answers, spoolIds)
    : askWithPreview(api, context, answers, spoolIds, {});
}

/** The form of a print that is being logged takes the chosen spools, and answers in full. */
function askWithDraft(
  api: ApiClient,
  { input }: FormContext,
  answers: Answers,
  spoolIds: readonly string[],
): Observable<Questions> {
  const body = {
    ...draftRequest(input, answers),
    lines: spoolIds.map((spoolId) => usageOf(spoolId, null)),
  };

  return api
    .post('/api/v1/printer/attempts/draft-form', { body })
    .pipe(
      map(({ lines }) =>
        Object.fromEntries(
          lines.flatMap(({ spool, question }) =>
            spool && question ? [[spool.spool_id, question] as const] : [],
          ),
        ),
      ),
    );
}

/**
 * The form of a known print takes no spools or times, but trying to save them says which weighing is
 * in the way, one spool at a time.
 */
function askWithPreview(
  api: ApiClient,
  context: FormContext,
  answers: Answers,
  spoolIds: readonly string[],
  found: Questions,
): Observable<Questions> {
  const attempt = context.attempt!;
  const body: ConfirmRequest = {
    // This probe describes a hypothetical amount. Never inherit a saved split.
    patch: false,
    override_tokens: [],
    version: attempt.version,
    basis: context.facts.basis,
    result: 'unknown',
    lines: spoolIds.map((spoolId) => ({
      ...usageOf(spoolId, A_LITTLE_G),
      part_after_unknown: spoolId in found,
    })),
    contents: [],
    not_used: [],
  };

  if (hasUncoveredTimes(context, answers)) {
    body.times = {
      started_at: instantOf(context, answers, 'started'),
      ended_at: instantOf(context, answers, 'ended'),
    };
  }

  if (attempt.usage_confirmed) {
    body.corrects = attempt.settlement_number;
  }

  return api
    .post('/api/v1/printer/attempts/{attempt_id}/confirm/preview', {
      path: { attempt_id: attempt.id },
      body,
    })
    .pipe(
      map(() => found),
      catchError((error: unknown) => {
        const refused = questionInRefusal(ApiProblem.from(error), context);

        if (!refused || refused.spoolId in found) {
          return throwError(() => error);
        }

        return askWithPreview(api, context, answers, spoolIds, {
          ...found,
          [refused.spoolId]: refused.question,
        });
      }),
    );
}

function usageOf(spoolId: string, grams: string | null): UsageLineRequest {
  return {
    spool_id: spoolId,
    channel: null,
    grams,
    provenance: 'manual',
    after_weigh_in_g: null,
    part_after_unknown: false,
  };
}

/**
 * The question in a refused save or preview.
 *
 * ASSUMPTION(weighing-in-refusal): whether the print was seen running then follows from its end.
 * The refusal does not include usage before the weighing, so the total reads "at least".
 */
export function questionInRefusal(
  problem: ApiProblem,
  { facts }: FormContext,
): { spoolId: string; question: WeighingQuestion } | null {
  const {
    spool_id: spoolId,
    weigh_in_id: weighInId,
    weighed_at: weighedAt,
    effective_weighed_at: effectiveWeighedAt,
  } = problem.context;

  if (
    problem.code !== 'weigh_in_during_print' ||
    typeof spoolId !== 'string' ||
    typeof weighedAt !== 'string' ||
    typeof effectiveWeighedAt !== 'string'
  ) {
    return null;
  }

  const moment = Date.parse(effectiveWeighedAt);
  const known = facts.lines.find(
    ({ spool, question }) =>
      spool?.spool_id === spoolId &&
      !!question &&
      (typeof weighInId !== 'string' ||
        ('weigh_in_id' in question && question.weigh_in_id === weighInId)) &&
      Date.parse(question.weighed_at) === Date.parse(weighedAt) &&
      Date.parse(question.effective_weighed_at) === moment,
  );

  if (known) {
    return { spoolId, question: known.question! };
  }

  const seenRunningUntil = facts.said === 'by_hand' ? null : facts.end.earliest_at;

  return {
    spoolId,
    question: {
      weigh_in_id: typeof weighInId === 'string' ? weighInId : null,
      weighed_at: weighedAt.replace('+00:00', 'Z'),
      effective_weighed_at: effectiveWeighedAt.replace('+00:00', 'Z'),
      net_g: null,
      seen_running: seenRunningUntil !== null && moment < Date.parse(seenRunningUntil),
      first_part_g: null,
    },
  };
}
