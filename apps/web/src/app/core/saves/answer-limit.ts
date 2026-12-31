import { HttpEvent, HttpEventType, HttpResponse } from '@angular/common/http';
import { Observable, filter, map, timeout } from 'rxjs';

/** A change without an answer after this may have worked or not (docs/design/D0.md, "Forms"). */
export const ANSWER_LIMIT_MS = 15_000;

/** Fails with a `TimeoutError` when there is no answer within 15 s. */
export function withAnswerLimit<Result>(request: Observable<Result>): Observable<Result> {
  return request.pipe(timeout({ first: ANSWER_LIMIT_MS }));
}

/**
 * The same for an upload: 15 s without any progress, or 15 s after the last byte. Send the request
 * with `observe: 'events'` and `reportUploadProgress: true`.
 */
export function withUploadLimit<Result>(
  events: Observable<HttpEvent<Result>>,
): Observable<Result | null> {
  return events.pipe(
    timeout({ each: ANSWER_LIMIT_MS }),
    filter((event): event is HttpResponse<Result> => event.type === HttpEventType.Response),
    map(({ body }) => body),
  );
}
