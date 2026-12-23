import { ApiProblem } from '../api/problem';

/* What an answer proves about a save (docs/design/D0.md, "What comes back, and the key"). */

/** The key can't save anything any more, so its request never did. */
export const REQUEST_CLOSED = 'request_closed';

/** Nothing was stored, because the request didn't arrive. */
export const NEVER_ARRIVED = 'never_arrived';

/** The API says these when it doesn't know what happened, or not about this request. */
const PROVES_NOTHING = new Set(['internal_error', 'idempotency_key_reused']);

/** The API refused in its own words, so on a first try nothing was stored. */
export function hasKnownReason(problem: ApiProblem): boolean {
  return problem.kind === 'problem' && problem.status !== 500 && !PROVES_NOTHING.has(problem.code);
}

/**
 * The refusal that an error proves, or null when the save may have worked all the same. After a try
 * without an answer only an error about the key itself proves something.
 */
export function provenRefusal(problem: ApiProblem, isFirstTry: boolean): ApiProblem | null {
  const isProof = hasKnownReason(problem) && (isFirstTry || problem.isAboutKey);

  return isProof ? problem : null;
}

/** The session ended before the server looked at the request. */
export function needsSignIn(problem: ApiProblem): boolean {
  return problem.status === 401 && problem.code === 'not_signed_in';
}

/** Another device saved a newer version first. */
export function isStale(problem: ApiProblem): boolean {
  return problem.status === 409 && problem.code === 'changed_elsewhere';
}

/**
 * Another device changed other fields first. The form already holds both changes and starts from the
 * newest version, so the server's own advice, to reload, would only lose what was typed.
 *
 * ASSUMPTION(combined-save-text): D0.md has no words for this yet.
 */
export function combinedWithNewest({ status, code, correlationId }: ApiProblem): ApiProblem {
  return new ApiProblem({
    kind: 'problem',
    status,
    code,
    detail: 'Something else in it changed on another device. Save again to keep both changes.',
    correlationId,
  });
}

export function neverArrived(): ApiProblem {
  return new ApiProblem({
    kind: 'problem',
    status: 0,
    code: NEVER_ARRIVED,
    detail: 'It didn’t reach the server.',
  });
}

/** A refusal that was looked up: it is certain that nothing was stored, whatever the reason is. */
export function lookedUpRefusal(body: unknown): ApiProblem {
  const problem = ApiProblem.fromBody(body);

  if (problem && hasKnownReason(problem)) {
    return problem;
  }

  return new ApiProblem({
    kind: 'problem',
    status: problem?.status ?? 500,
    code: problem?.code ?? 'internal_error',
    detail: 'Something went wrong on the server. Try again.',
    correlationId: problem?.correlationId,
  });
}
