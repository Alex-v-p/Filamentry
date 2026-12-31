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

/** A change that depends on the answers already there is built when it is sent. */
export type Change = DraftChanges | ((answers: Schemas['ImportDraft']) => DraftChanges);

export type RevisionWords = Schemas['RevisionWords'];

const WHILE_READING_MS = 2_000;

const DRAFT = '/api/v1/imports/model-drafts/{draft_id}';

function applied(answers: Schemas['ImportDraft'], change: Change): Schemas['ImportDraft'] {
  const changes = typeof change === 'function' ? change(answers) : change;

  return { ...answers, ...changes } as Schemas['ImportDraft'];
}

/** The name, note and use of a new revision, which don't decide where the files go. */
function isAboutWords(change: Change): boolean {
  const changes = typeof change === 'function' ? change({} as Schemas['ImportDraft']) : change;

  return Object.keys(changes).every((field) => field === 'revision');
}

/** What the form shows of what adding does. The key of the outcome also changes with a name. */
function outcomeOnScreen(draft: ModelDraft): string {
  return JSON.stringify([draft.outcomes, draft.questions, draft.files, draft.revisions.length]);
}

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

  // Changes the server hasn't answered yet, oldest first.
  private readonly pending = signal<Change[]>([]);

  private lastChange: Promise<boolean> = Promise.resolve(true);

  /** The answers as the form shows them: the server's, with the changes on their way. */
  readonly answers = computed(() => {
    const draft = this.draft();

    return draft ? this.pending().reduce(applied, draft.draft) : undefined;
  });

  /** Another place, plate or file is being compared, so nobody has seen yet what adding does. */
  readonly isComparing = computed(() => this.pending().some((change) => !isAboutWords(change)));

  /** Why the last change or "add" didn't happen; empty when it did. */
  readonly problem = signal('');

  /** Set after the server said that saving would now do something else than the form showed. */
  readonly isOutcomeChanged = signal(false);

  readonly isSaving = signal(false);

  /** "Add" got no answer and the server couldn't say since, so the files may be added. */
  readonly isInDoubt = signal(false);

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
      this.readAgainWhileReading();
    }
  }

  /** One at a time: each needs the version that the one before it gave the draft. */
  change(change: Change): Promise<boolean> {
    if (!this.draft()) {
      return Promise.resolve(false);
    }

    this.problem.set('');

    // A refusal that was already shown doesn't count against what comes after it.
    if (this.pending().length === 0) {
      this.lastChange = Promise.resolve(true);
    }

    this.pending.update((changes) => [...changes, change]);
    this.lastChange = this.lastChange.then((wereSaved) =>
      this.sendChange(change).then((isSaved) => wereSaved && isSaved),
    );

    return this.lastChange;
  }

  /** True when the files are added. */
  async save(revision: RevisionWords | null): Promise<boolean> {
    const draft = this.draft();

    if (!draft || this.isSaving() || this.isComparing()) {
      return false;
    }

    const shown = outcomeOnScreen(draft);

    this.isSaving.set(true);
    this.isOutcomeChanged.set(false);

    try {
      // A field that was just left is still being sent. A refused change stops the adding.
      const isChanged = this.pending().length > 0 ? await this.lastChange : true;
      const newest = this.draft()!;

      if (!isChanged || !newest.can_save || this.isComparing()) {
        return false;
      }

      if (outcomeOnScreen(newest) !== shown) {
        this.isOutcomeChanged.set(true);

        return false;
      }

      const body = { version: newest.version, outcome_key: newest.outcome_key, revision };

      this.problem.set('');
      await firstValueFrom(
        this.api.post('/api/v1/imports/model-drafts/{draft_id}/save', {
          path: { draft_id: draft.id },
          body,
          idempotencyKey: this.saveKey.keyFor(body),
        }),
      );
      this.isSaved = true;
      this.isInDoubt.set(false);

      return true;
    } catch (error) {
      const problem = ApiProblem.from(error);

      await this.refresh();

      // The answer can be lost after the files were saved, so look what is there.
      if (this.files().some((file) => file.state === 'added')) {
        this.isSaved = true;
        this.isInDoubt.set(false);

        return true;
      }

      this.isInDoubt.set(problem.kind !== 'problem');

      if (problem.code === 'outcome_changed') {
        this.isOutcomeChanged.set(true);
      } else {
        // Pressing "Add" again sends the same key, so nothing is added twice.
        this.problem.set(
          problem.isConnectionProblem
            ? 'No answer. It may have been added. Try again.'
            : problem.detail,
        );
      }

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

  private async sendChange(change: Change): Promise<boolean> {
    const draft = this.draft()!;

    if (this.isClosed) {
      return false;
    }

    try {
      const changes = typeof change === 'function' ? change(draft.draft) : change;

      this.show(
        await firstValueFrom(
          this.api.patch(DRAFT, {
            path: { draft_id: draft.id },
            body: { version: draft.version, changes: changes as Schemas['ImportDraft'], clear: [] },
            idempotencyKey: randomId(),
          }),
        ),
      );
      this.pending.update((changes) => changes.slice(1));

      return true;
    } catch (error) {
      const detail = ApiProblem.from(error).detail;

      await this.refresh();
      this.pending.update((changes) => changes.slice(1));
      this.problem.set(detail);

      return false;
    }
  }

  private show(draft: ModelDraft): void {
    // An answer that was asked for before the last change may arrive after it.
    if (draft.version < (this.draft()?.version ?? 0)) {
      return;
    }

    this.draft.set(draft);
    this.readAgainWhileReading();
  }

  private readAgainWhileReading(): void {
    clearTimeout(this.timer ?? undefined);

    if (!this.isClosed && this.draft()?.waiting_for.includes('reading')) {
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
