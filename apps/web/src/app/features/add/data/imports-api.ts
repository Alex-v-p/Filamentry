import { HttpClient, HttpEvent, HttpEventType, HttpHeaders } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, OperatorFunction, catchError, filter, map, throwError } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { ApiProblem } from '../../../core/api/problem';
import type { SendEvent, Upload } from '../../../shared/adding/upload-queue';
import type { components } from '../../../core/api/generated/api';
import type { Added, ImportDetail, ImportList, ImportRow } from './import-types';

type DraftChange = components['schemas']['DraftChangeIn'];

const FILES = '/api/v1/imports/files';

/** How far an upload is, then its answer; errors as `ApiProblem`. */
function asSendEvents<Result>(): OperatorFunction<HttpEvent<Result>, SendEvent<Result>> {
  return (events) =>
    events.pipe(
      map((event): SendEvent<Result> | null => {
        if (event.type === HttpEventType.UploadProgress) {
          return { kind: 'progress', loaded: event.loaded };
        }

        if (event.type === HttpEventType.Response && event.body) {
          return { kind: 'done', result: event.body };
        }

        return null;
      }),
      filter((event) => event !== null),
      catchError((error: unknown) => throwError(() => ApiProblem.from(error))),
    );
}

/** The calls of adding files. Changes take the `Idempotency-Key` of the button that makes them. */
@Injectable({ providedIn: 'root' })
export class ImportsApi {
  private readonly api = inject(ApiClient);

  // Not the typed client: only the plain one tells how far an upload is.
  private readonly http = inject(HttpClient);

  upload(upload: Upload, device: 'computer' | 'phone'): Observable<SendEvent<ImportRow>> {
    const body = new FormData();

    body.append('file', upload.file);
    body.append('drop_id', upload.dropId);
    body.append('device', device);

    return this.http
      .post<ImportRow>('/api/v1/imports/uploads/files', body, {
        headers: new HttpHeaders({ 'Idempotency-Key': upload.key }),
        reportProgress: true,
        observe: 'events',
      })
      .pipe(asSendEvents());
  }

  /** "Add the .gcode" on a review. */
  addSliced(importId: string, upload: Upload): Observable<SendEvent<ImportDetail>> {
    const body = new FormData();

    body.append('file', upload.file);

    return this.http
      .post<ImportDetail>(`/api/v1/imports/uploads/files/${importId}/sliced`, body, {
        headers: new HttpHeaders({ 'Idempotency-Key': upload.key }),
        reportProgress: true,
        observe: 'events',
      })
      .pipe(asSendEvents());
  }

  list(query: { ids?: string[]; limit?: number }): Observable<ImportList> {
    return this.api.get(FILES, { query });
  }

  detail(importId: string): Observable<ImportDetail> {
    return this.api.get(`${FILES}/{import_id}`, { path: { import_id: importId } });
  }

  changeDraft(importId: string, body: DraftChange, key: string): Observable<ImportDetail> {
    return this.api.patch(`${FILES}/{import_id}/draft`, {
      path: { import_id: importId },
      body,
      idempotencyKey: key,
    });
  }

  add(importId: string, version: number, outcomeKey: string, key: string): Observable<Added> {
    return this.api.post(`${FILES}/{import_id}/add`, {
      path: { import_id: importId },
      body: { version, outcome_key: outcomeKey },
      idempotencyKey: key,
    });
  }

  takeBack(importId: string, key: string): Observable<ImportDetail> {
    return this.api.post(`${FILES}/{import_id}/take-back`, {
      path: { import_id: importId },
      idempotencyKey: key,
    });
  }

  readAgain(importId: string, key: string): Observable<ImportDetail> {
    return this.api.post(`${FILES}/{import_id}/read-again`, {
      path: { import_id: importId },
      idempotencyKey: key,
    });
  }

  discard(ids: string[], key: string): Observable<unknown> {
    return this.api.post(`${FILES}/discard`, { body: { ids }, idempotencyKey: key });
  }

  putBack(ids: string[], key: string): Observable<unknown> {
    return this.api.post(`${FILES}/put-back`, { body: { ids }, idempotencyKey: key });
  }
}
