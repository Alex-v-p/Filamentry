import { ApiProblem } from '../api/problem';

/* What an answer proves about a save (docs/design/D0.md, "What comes back, and the key"). */

/** The key can't save anything any more, so its request never did. */
export const REQUEST_CLOSED = 'request_closed';

/** Nothing was stored, because the request didn't arrive. A form adds what to do now. */
export const NEVER_ARRIVED = 'never_arrived';

/** Newer versions kept coming first. Its text already says that what was typed is still here. */
export const KEEPS_CHANGING = 'keeps_changing';

/** A newer version came first while the form couldn't save again by itself. Says the same. */
export const CHANGED_ONCE = 'changed_once';

/** An earlier try, with other values, was stored after all. */
export const ALREADY_SAVED = 'already_saved';

/** What the texts of a form say about the values in it, unless something has to be filled in. */
export const STILL_HERE = 'What you typed is still here.';
export const TRY_AGAIN_STILL_HERE = 'Try again, what you typed is still here.';

/** The API says these when it doesn't know what happened, or not about this request. */
export const KEY_REUSED = 'idempotency_key_reused';

const PROVES_NOTHING = new Set(['internal_error', KEY_REUSED]);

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
 * Another device keeps saving first, and the change isn't sent again by itself any more. The form
 * already starts from the newest version, so the server's own advice, to reload, would only lose
 * what was typed.
 */
export function keepsChanging({ status, correlationId }: ApiProblem): ApiProblem {
  return new ApiProblem({
    kind: 'problem',
    status,
    code: KEEPS_CHANGING,
    detail: `It keeps changing on another device. ${TRY_AGAIN_STILL_HERE}`,
    correlationId,
  });
}

/**
 * The refusal was only looked up, for example while the form was closed, so nothing is sent again by
 * itself.
 */
export function changedOnce({ status, correlationId }: ApiProblem): ApiProblem {
  return new ApiProblem({
    kind: 'problem',
    status,
    code: CHANGED_ONCE,
    detail: `It changed on another device. ${TRY_AGAIN_STILL_HERE}`,
    correlationId,
  });
}

export function alreadySaved(): ApiProblem {
  return new ApiProblem({
    kind: 'problem',
    status: 0,
    code: ALREADY_SAVED,
    detail: 'An earlier try worked after all, with what you typed then.',
  });
}

/**
 * The key of the next save of a form, after this one ended without a save. A copy of the tab gets the
 * same one, so trying again in both still stores only one thing.
 */
export function keyAfter(key: string): string {
  const [, start, count] = /^(.*?)(?:\.(\d+))?$/.exec(key)!;

  return `${start}.${Number(count ?? 1) + 1}`;
}

export function neverArrived(): ApiProblem {
  return new ApiProblem({
    kind: 'problem',
    status: 0,
    code: NEVER_ARRIVED,
    detail: 'Something went wrong.',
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
    detail: 'Something went wrong. Try again.',
    correlationId: problem?.correlationId,
  });
}
