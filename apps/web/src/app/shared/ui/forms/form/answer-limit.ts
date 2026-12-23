import { Observable, timeout } from 'rxjs';

import { ANSWER_LIMIT_MS } from '../../surface';

/**
 * No answer within 15 s counts as failed (P7.9). The server may still have done it; trying again
 * with the same idempotency key finds that out.
 */
export function withAnswerLimit<Result>(request: Observable<Result>): Observable<Result> {
  return request.pipe(timeout({ first: ANSWER_LIMIT_MS }));
}
