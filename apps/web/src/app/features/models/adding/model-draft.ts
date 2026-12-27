/**
 * The temporary draft behind the form for adding files to a model (D2 1.6, D3). The server reads
 * the files and says what saving would do; nothing is added until "save".
 */
import { HttpClient, HttpEvent, HttpEventType, HttpHeaders } from '@angular/common/http';
import { Injectable, computed, inject, signal } from '@angular/core';
import {
  Observable,
  catchError,
  filter,
  firstValueFrom,
  map,
  switchMap,
  throwError,
  from,
} from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { RequestKey } from '../../../core/api/idempotency';
import { ApiProblem } from '../../../core/api/problem';
import { randomId } from '../../../core/api/random-id';
import { SendEvent, Upload, UploadQueue } from '../../../shared/adding/upload-queue';

type Schemas = components['schemas'];

export type ModelDraft = Schemas['ModelDraftOut'];

export type NewDraft = Schemas['NewModelDraftIn'];

export type DraftChanges = Partial<Schemas['ImportDraft']>;

export type RevisionWords = Schemas['RevisionWords'];

const WHILE_READING_MS = 2_000;

const DRAFT = '/api/v1/imports/model-drafts/{draft_id}';

/** One per open form. Call `destroy` when the form closes. */
@Injectable()
export class ModelDraftStore {
  private readonly api = inject(ApiClient);

  // Not the typed client: only the plain one tells how far an upload is.
  private readonly http = inject(HttpClient);

  private readonly createKey = randomId();

  private readonly saveKey = new RequestKey();

  private start!: NewDraft;

  private created: Promise<string> | null = null;

  private draftId: string | null = null;

  private timer: ReturnType<typeof setTimeout> | null = null;

  private isClosed = false;

  private isSaved = false;

  readonly draft = signal<ModelDraft | null>(null);

  /** Why the last change or "add" didn't happen; empty when it did. */
  readonly problem = signal('');

  /** Set after the server said that saving would now do something else than the form showed. */
  readonly isOutcomeChanged = signal(false);

  readonly isSaving = signal(false);

  readonly queue = new UploadQueue<ModelDraft>(
    (upload) => this.send(upload),
    () => 3,
  );

  readonly files = computed(() => this.draft()?.files ?? []);

  begin(start: NewDraft): void {
    this.start = start;
  }

  add(files: readonly File[]): void {
    this.queue.add(files);
  }

  /** The newest answer: three uploads at a time come back in any order. */
  async refresh(): Promise<void> {
    if (!this.draftId || this.isClosed) {
      return;
    }

    try {
      this.show(await firstValueFrom(this.api.get(DRAFT, { path: { draft_id: this.draftId } })));
    } catch (error) {
      this.problem.set(ApiProblem.from(error).detail);
    }
  }

  async change(changes: DraftChanges): Promise<void> {
    const draft = this.draft();

    if (!draft) {
      return;
    }

    this.problem.set('');

    try {
      this.show(
        await firstValueFrom(
          this.api.patch(DRAFT, {
            path: { draft_id: draft.id },
            body: { version: draft.version, changes: changes as Schemas['ImportDraft'], clear: [] },
            idempotencyKey: randomId(),
          }),
        ),
      );
    } catch (error) {
      this.problem.set(ApiProblem.from(error).detail);
      await this.refresh();
    }
  }

  /** True when the files are added. */
  async save(revision: RevisionWords | null): Promise<boolean> {
    const draft = this.draft();

    if (!draft || this.isSaving()) {
      return false;
    }

    const body = { version: draft.version, outcome_key: draft.outcome_key, revision };

    this.isSaving.set(true);
    this.problem.set('');
    this.isOutcomeChanged.set(false);

    try {
      await firstValueFrom(
        this.api.post('/api/v1/imports/model-drafts/{draft_id}/save', {
          path: { draft_id: draft.id },
          body,
          idempotencyKey: this.saveKey.keyFor(body),
        }),
      );
      this.isSaved = true;

      return true;
    } catch (error) {
      const problem = ApiProblem.from(error);

      if (problem.code === 'outcome_changed') {
        this.isOutcomeChanged.set(true);
      } else {
        this.problem.set(
          problem.isConnectionProblem
            ? 'No answer. It may have been added. Try again.'
            : problem.detail,
        );
      }

      await this.refresh();

      return false;
    } finally {
      this.isSaving.set(false);
    }
  }

  /** A form that is closed without adding throws its files away. */
  destroy(): void {
    this.isClosed = true;
    this.queue.destroy();
    clearTimeout(this.timer ?? undefined);

    if (this.isSaved || !this.created) {
      return;
    }

    void this.created.then((id) =>
      this.api
        .delete(DRAFT, { path: { draft_id: id }, idempotencyKey: randomId() })
        // The server drops an old draft by itself after a day.
        .subscribe({ error: () => undefined }),
    );
  }

  private show(draft: ModelDraft): void {
    this.draft.set(draft);
    clearTimeout(this.timer ?? undefined);

    if (!this.isClosed && draft.waiting_for.includes('reading')) {
      this.timer = setTimeout(() => void this.refresh(), WHILE_READING_MS);
    }
  }

  private ensureDraft(): Promise<string> {
    this.created ??= firstValueFrom(
      this.api.post('/api/v1/imports/model-drafts', {
        body: this.start,
        idempotencyKey: this.createKey,
      }),
    ).then(
      (draft) => {
        this.draftId = draft.id;
        this.show(draft);

        return draft.id;
      },
      (error: unknown) => {
        // The next try creates it again, with the same key.
        this.created = null;
        throw error;
      },
    );

    return this.created;
  }

  private send(upload: Upload): Observable<SendEvent<ModelDraft>> {
    return from(this.ensureDraft()).pipe(
      switchMap((id) => {
        const body = new FormData();

        body.append('file', upload.file);

        return this.http.post<ModelDraft>(`/api/v1/imports/uploads/model-drafts/${id}`, body, {
          headers: new HttpHeaders({ 'Idempotency-Key': upload.key }),
          reportProgress: true,
          observe: 'events',
        });
      }),
      map((event: HttpEvent<ModelDraft>): SendEvent<ModelDraft> | null => {
        if (event.type === HttpEventType.UploadProgress) {
          return { kind: 'progress', loaded: event.loaded };
        }

        if (event.type === HttpEventType.Response && event.body) {
          void this.refresh();

          return { kind: 'done', result: event.body };
        }

        return null;
      }),
      filter((event) => event !== null),
      catchError((error: unknown) => throwError(() => ApiProblem.from(error))),
    );
  }
}
