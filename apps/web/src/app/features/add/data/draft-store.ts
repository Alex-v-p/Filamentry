import { Signal, computed, signal } from '@angular/core';
import { Subscription, firstValueFrom } from 'rxjs';

import { RequestKey } from '../../../core/api/idempotency';
import { ApiProblem } from '../../../core/api/problem';
import type { ImportDetail, ImportDraft } from './import-types';
import type { ImportsApi } from './imports-api';

const SAVE_AFTER_MS = 500;

const TRY_AGAIN_AFTER_MS = 5_000;

export const CHANGED_ELSEWHERE =
  'This was changed on another device. Check the choices and make your change again.';

/**
 * One import and the changes to its draft that aren't on the server yet. One change is under way at
 * a time, and a change that got no answer goes again with the same key.
 */
export class DraftStore {
  private readonly answer = signal<ImportDetail | null>(null);

  private readonly waiting = signal<Partial<ImportDraft>>({});

  private readonly loadProblem = signal<ApiProblem | null>(null);

  private readonly saveProblem = signal<ApiProblem | null>(null);

  private readonly said = signal('');

  private readonly busy = signal(false);

  private readonly key = new RequestKey();

  private timer: ReturnType<typeof setTimeout> | undefined;

  private sending: Promise<void> | null = null;

  private loading: Subscription | null = null;

  readonly detail = this.answer.asReadonly();

  readonly problem = this.loadProblem.asReadonly();

  /** Why the last change isn't saved; null when it is. */
  readonly notSaved = this.saveProblem.asReadonly();

  readonly notice = this.said.asReadonly();

  readonly isSaving = this.busy.asReadonly();

  /** The server's draft with what was typed since. */
  readonly draft: Signal<Partial<ImportDraft>> = computed(() => ({
    ...this.answer()?.draft,
    ...this.waiting(),
  }));

  readonly hasUnsaved = computed(() => Object.keys(this.waiting()).length > 0 || this.busy());

  constructor(
    private readonly api: ImportsApi,
    private readonly importId: string,
  ) {
    this.load();
  }

  load(): void {
    this.loading?.unsubscribe();
    this.loading = this.api.detail(this.importId).subscribe({
      next: (detail) => this.set(detail),
      error: (error: unknown) => this.loadProblem.set(ApiProblem.from(error)),
    });
  }

  set(detail: ImportDetail): void {
    this.answer.set(detail);
    this.loadProblem.set(null);
  }

  say(text: string): void {
    this.said.set(text);
  }

  /** `atOnce` for a choice; typing is saved after a short rest. */
  change(changes: Partial<ImportDraft>, atOnce = false): void {
    this.said.set('');
    this.waiting.update((before) => ({ ...before, ...changes }));
    clearTimeout(this.timer);

    if (atOnce) {
      void this.flush();
    } else {
      this.timer = setTimeout(() => void this.flush(), SAVE_AFTER_MS);
    }
  }

  /** Sends what waits, such as on leaving a field or before adding. True when all is saved. */
  async flush(): Promise<boolean> {
    clearTimeout(this.timer);

    while (this.sending) {
      await this.sending;
    }

    if (Object.keys(this.waiting()).length > 0 && this.answer()) {
      this.sending = this.send();
      await this.sending;
      this.sending = null;
    }

    return Object.keys(this.waiting()).length === 0;
  }

  /** For the page that goes away: a change that still rests is sent now. */
  destroy(): void {
    this.loading?.unsubscribe();
    void this.flush().then(() => clearTimeout(this.timer));
  }

  private async send(): Promise<void> {
    const changes = this.waiting();
    const body = { version: this.answer()!.version, changes: changes as ImportDraft, clear: [] };

    this.busy.set(true);
    // An answer that is still on its way is older than what this change brings.
    this.loading?.unsubscribe();

    try {
      const detail = await firstValueFrom(
        this.api.changeDraft(this.importId, body, this.key.keyFor(body)),
      );

      this.key.reset();
      this.forget(changes);
      this.saveProblem.set(null);
      this.set(detail);

      // Typed while this one was under way.
      if (Object.keys(this.waiting()).length > 0) {
        this.timer = setTimeout(() => void this.flush(), 0);
      }
    } catch (error) {
      this.failed(ApiProblem.from(error), changes);
    } finally {
      this.busy.set(false);
    }
  }

  private failed(problem: ApiProblem, changes: Partial<ImportDraft>): void {
    if (problem.code === 'changed_elsewhere') {
      this.key.reset();
      this.forget(changes);
      this.saveProblem.set(null);
      this.said.set(CHANGED_ELSEWHERE);
      this.load();
      return;
    }

    this.saveProblem.set(problem);

    if (problem.isConnectionProblem) {
      this.timer = setTimeout(() => void this.flush(), TRY_AGAIN_AFTER_MS);
    }
  }

  /** Only what was sent; a field typed in again meanwhile stays. */
  private forget(sent: Partial<ImportDraft>): void {
    this.waiting.update((now) => {
      const left = { ...now };

      for (const field of Object.keys(sent) as (keyof ImportDraft)[]) {
        if (left[field] === sent[field]) {
          delete left[field];
        }
      }

      return left;
    });
  }
}
