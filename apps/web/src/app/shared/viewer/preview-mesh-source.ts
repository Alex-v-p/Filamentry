import { HttpClient, HttpErrorResponse, HttpEventType } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, catchError, filter, map, throwError } from 'rxjs';

import { ApiProblem } from '../../core/api/problem';

/** `light` is the simplified preview, `full` has every triangle of the original. */
export type MeshVersion = 'light' | 'full';

export type MeshDownload =
  /** `total` is `null` when the server doesn't say. */
  { kind: 'progress'; loaded: number; total: number | null } | { kind: 'done'; data: ArrayBuffer };

@Injectable({ providedIn: 'root' })
export class PreviewMeshSource {
  private readonly http = inject(HttpClient);

  /**
   * The GLB preview of a stored file. Unsubscribing cancels the request. A failure is the
   * `ApiProblem` of the preview, which says why. When it is still being made, `waited_ms` in the
   * context is how long that has been going on, if the server says so.
   */
  load(storedFileId: string, version: MeshVersion = 'light'): Observable<MeshDownload> {
    const url = `/api/v1/library/files/${encodeURIComponent(storedFileId)}/preview`;

    return this.http
      .get(url, {
        responseType: 'arraybuffer',
        observe: 'events',
        reportProgress: true,
        ...(version === 'full' && { params: { version } }),
      })
      .pipe(
        map((event): MeshDownload | null => {
          if (event.type === HttpEventType.DownloadProgress) {
            return { kind: 'progress', loaded: event.loaded, total: event.total ?? null };
          }

          return event.type === HttpEventType.Response && event.body
            ? { kind: 'done', data: event.body }
            : null;
        }),
        filter((download) => download !== null),
        catchError((error: unknown) => throwError(() => previewProblem(error))),
      );
  }
}

/** Both times come from the server, because the clock of this device may be wrong. */
function previewProblem(error: unknown): ApiProblem {
  const problem = ApiProblem.from(error);

  if (!(error instanceof HttpErrorResponse)) {
    return problem;
  }

  const answeredAt = Date.parse(error.headers.get('Date') ?? '');
  const since = Date.parse(String(problem.context['since']));
  const waitedMs = answeredAt - since;

  return Number.isNaN(waitedMs)
    ? problem
    : new ApiProblem({ ...problem, context: { ...problem.context, waited_ms: waitedMs } });
}
