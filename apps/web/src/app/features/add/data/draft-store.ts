import { Signal, computed, signal } from '@angular/core';
import { Subscription, firstValueFrom } from 'rxjs';

import { RequestKey } from '../../../core/api/idempotency';
import { ApiProblem } from '../../../core/api/problem';
import { isStale, keepsChanging } from '../../../core/saves/save-rules';
import type { ImportDetail, ImportDraft } from './import-types';
import type { ImportsApi } from './imports-api';

const SAVE_AFTER_MS = 500;

const TRY_AGAIN_AFTER_MS = 5_000;

/** After this many newer versions in a row the app stops saving again by itself (D0). */
const MOST_REFUSALS_IN_A_ROW = 4;

type Field = keyof ImportDraft;

/** A change that was sent and has no answer yet. It goes again exactly as it was. */
interface SentChange {
  changes: Partial<ImportDraft>;
  body: { version: number; changes: ImportDraft; clear: string[] };
  key: string;

  /** The server's draft that the change was made on. */
  base: Partial<ImportDraft>;
}

/**
 * One import and the changes to its draft that aren't on the server yet. One change is under way at
 * a time, and a change that got no answer goes again with the same body and key.
 */
export class DraftStore {
  private readonly answer = signal<ImportDetail | null>(null);

  private readonly waiting = signal<Partial<ImportDraft>>({});

  private readonly loadProblem = signal<ApiProblem | null>(null);

  private readonly saveProblem = signal<ApiProblem | null>(null);

  private readonly said = signal('');

  private readonly busy = signal(false);

  private readonly inQuestion = signal<readonly Field[]>([]);

  private readonly key = new RequestKey();

  private unanswered: SentChange | null = null;

  private refusals = 0;

  private timer: ReturnType<typeof setTimeout> | undefined;

  private sending: Promise<void> | null = null;

  private loading: Subscription | null = null;

  readonly detail = this.answer.asReadonly();

  readonly problem = this.loadProblem.asReadonly();

  /** Why the last change isn't saved; null when it is. */
  readonly notSaved = this.saveProblem.asReadonly();

  readonly notice = this.said.asReadonly();

  readonly isSaving = this.busy.asReadonly();

  /** Fields changed here and on another device: the owner says which value counts (P18). */
  readonly conflicts = this.inQuestion.asReadonly();

  /**
   * Part names as typed, by the objects of the part. They live here so that a newer answer of the
   * server doesn't wipe them. The server only takes them once the parts are confirmed.
   */
  readonly partNames = signal<Readonly<Record<string, string>>>({});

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

    if (this.hasSomethingToSend() && this.answer()) {
      this.sending = this.send();
      await this.sending;
      this.sending = null;
    }

    return Object.keys(this.waiting()).length === 0;
  }

  /** The answer to the question about fields that both sides changed. */
  settle(use: 'mine' | 'theirs'): void {
    const fields = this.inQuestion();

    this.inQuestion.set([]);

    if (use === 'theirs') {
      this.drop(fields);
    }

    void this.flush();
  }

  /** For the page that goes away: a change that still rests is sent now. */
  destroy(): void {
    this.loading?.unsubscribe();
    void this.flush().then(() => clearTimeout(this.timer));
  }

  private hasSomethingToSend(): boolean {
    return !!this.unanswered || Object.keys(this.sendable()).length > 0;
  }

  /** What waits, without the fields that are in question. */
  private sendable(): Partial<ImportDraft> {
    const changes = { ...this.waiting() };

    for (const field of this.inQuestion()) {
      delete changes[field];
    }

    return changes;
  }

  private nextChange(): SentChange {
    const changes = this.sendable();
    const body = {
      version: this.answer()!.version,
      changes: changes as ImportDraft,
      clear: [],
    };

    return { changes, body, key: this.key.keyFor(body), base: { ...this.answer()!.draft } };
  }

  private async send(): Promise<void> {
    const sent = this.unanswered ?? this.nextChange();

    this.unanswered = sent;
    this.busy.set(true);
    // An answer that is still on its way is older than what this change brings.
    this.loading?.unsubscribe();

    try {
      const detail = await firstValueFrom(this.api.changeDraft(this.importId, sent.body, sent.key));

      this.answered();
      this.refusals = 0;
      this.forget(sent.changes);
      this.saveProblem.set(null);
      this.set(detail);
      this.sendTheRest();
    } catch (error) {
      await this.failed(ApiProblem.from(error), sent);
    } finally {
      this.busy.set(false);
    }
  }

  private answered(): void {
    this.unanswered = null;
    this.key.reset();
  }

  /** Typed while the last change was under way. */
  private sendTheRest(): void {
    if (this.hasSomethingToSend()) {
      this.timer = setTimeout(() => void this.flush(), 0);
    }
  }

  private async failed(problem: ApiProblem, sent: SentChange): Promise<void> {
    if (isStale(problem)) {
      this.answered();
      await this.combine(problem, sent.base);
      return;
    }

    this.saveProblem.set(problem);

    if (problem.isConnectionProblem) {
      this.timer = setTimeout(() => void this.flush(), TRY_AGAIN_AFTER_MS);
    } else {
      this.answered();
    }
  }

  /**
   * A newer version came first. A field that only this side changed is saved again on top of it,
   * one that both sides changed is asked about.
   */
  private async combine(problem: ApiProblem, base: Partial<ImportDraft>): Promise<void> {
    let newer: ImportDetail;

    try {
      newer = await firstValueFrom(this.api.detail(this.importId));
    } catch (error) {
      this.saveProblem.set(ApiProblem.from(error));
      this.timer = setTimeout(() => void this.flush(), TRY_AGAIN_AFTER_MS);
      return;
    }

    const mine = this.waiting();
    const theirs: Partial<ImportDraft> = newer.draft;
    const fields = Object.keys(mine) as Field[];
    const same = fields.filter((field) => asText(theirs[field]) === asText(mine[field]));
    // An open question stays: the base may already hold the other side's value of that field.
    const open = this.inQuestion();
    const both = fields.filter(
      (field) =>
        !same.includes(field) &&
        (open.includes(field) || asText(theirs[field]) !== asText(base[field])),
    );

    this.set(newer);
    this.drop(same);
    this.inQuestion.set(both);
    this.refusals += 1;

    if (this.refusals >= MOST_REFUSALS_IN_A_ROW) {
      this.refusals = 0;
      this.saveProblem.set(keepsChanging(problem));
      return;
    }

    this.saveProblem.set(null);
    this.sendTheRest();
  }

  private drop(fields: readonly Field[]): void {
    this.waiting.update((now) => {
      const left = { ...now };

      for (const field of fields) {
        delete left[field];
      }

      return left;
    });
  }

  /** Only what was sent; a field typed in again meanwhile stays. */
  private forget(sent: Partial<ImportDraft>): void {
    const now = this.waiting();
    const fields = Object.keys(sent) as Field[];

    this.drop(fields.filter((field) => now[field] === sent[field]));
  }
}

/** For comparing values: a missing field, null and a null inside an object are the same. */
function asText(value: unknown): string {
  return JSON.stringify(value ?? null, (_key, inner: unknown) => {
    if (!inner || typeof inner !== 'object' || Array.isArray(inner)) {
      return inner;
    }

    const entries = Object.entries(inner).filter(([, one]) => one !== null);

    return Object.fromEntries(entries.sort(([first], [second]) => first.localeCompare(second)));
  });
}
