import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, catchError, map, throwError } from 'rxjs';

import { ApiProblem } from '../../core/api/problem';
import type { MeshFormat } from './viewer-types';

export interface PreviewMesh {
  data: ArrayBuffer;
  format: MeshFormat;
}

/** The preview cannot be had, but the original file may still be shown. */
const NO_PREVIEW_CODES = new Set(['preview_not_ready', 'preview_failed', 'not_found']);

@Injectable({ providedIn: 'root' })
export class PreviewMeshSource {
  private readonly http = inject(HttpClient);

  /**
   * The GLB preview of a stored file. `stlUrl` is the download of a binary STL to use when there
   * is no preview. A failure is the `ApiProblem` of the preview, which says why.
   */
  load(storedFileId: string, stlUrl: string | null = null): Observable<PreviewMesh> {
    const id = encodeURIComponent(storedFileId);

    return this.bytes(`/api/v1/library/files/${id}/preview`, 'glb').pipe(
      catchError((error: unknown) => {
        const problem = ApiProblem.from(error);

        if (!stlUrl || !NO_PREVIEW_CODES.has(problem.code)) {
          return throwError(() => problem);
        }

        return this.bytes(stlUrl, 'stl').pipe(catchError(() => throwError(() => problem)));
      }),
    );
  }

  private bytes(url: string, format: MeshFormat): Observable<PreviewMesh> {
    return this.http
      .get(url, { responseType: 'arraybuffer' })
      .pipe(map((data) => ({ data, format })));
  }
}
