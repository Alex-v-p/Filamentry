/**
 * The writes of the builds block, sent through `PendingSaves`: a lost answer is never shown as a
 * "no", and the same change isn't sent a second time while nobody knows what became of the first.
 */
import { Injectable, effect, inject, signal, untracked } from '@angular/core';
import { Observable, of } from 'rxjs';

import { RequestKey } from '../../../core/api/idempotency';
import { PendingSaves } from '../../../core/saves/pending-saves';
import type { SaveEnd, TrackedSave } from '../../../core/saves/tracked-save';

export interface RequestProblem {
  heading: string;

  body: string;
}

/** How a request ended. `saved` is null when only a look-up says that it was stored. */
export type RequestEnd<Body, Saved> =
  { kind: 'done'; body: Body; saved: Saved | null } | { kind: 'refused'; body: Body };

export class BuildRequest<Body = unknown, Saved = unknown> {
  private readonly key = new RequestKey();

  private unanswered: TrackedSave<Saved> | null = null;

  readonly busy = signal(false);

  readonly problem = signal<RequestProblem | null>(null);

  /** A result that no panel has shown yet. */
  readonly end = signal<RequestEnd<Body, Saved> | null>(null);

  constructor(
    private readonly pending: PendingSaves,
    /** The heading when the server says no: "Nothing was added". */
    private readonly refusedHeading: string,
  ) {}

  get isUnanswered(): boolean {
    return this.unanswered !== null;
  }

  async checkAgain(): Promise<void> {
    if (this.unanswered) {
      await this.pending.lookUp(this.unanswered);
    }
  }

  /** For what failed before anything was sent, so it is certain that nothing happened. */
  refuse(detail: string): void {
    this.problem.set({ heading: this.refusedHeading, body: detail });
  }

  /** When the panel opens again, an old refusal that was already shown is gone. */
  dismiss(): void {
    if (!this.unanswered && !this.end()) {
      this.problem.set(null);
    }
  }

  /** While an earlier try has no answer, this only asks what became of it. */
  async send(body: Body, request: (key: string) => Observable<Saved>): Promise<void> {
    if (this.busy()) {
      return;
    }

    if (this.unanswered) {
      await this.checkAgain();
      return;
    }

    this.busy.set(true);
    this.problem.set(null);

    const save = this.pending.start<Saved>({
      key: this.key.keyFor(body),
      send: request,
      readSaved: (result) => of(result as unknown as Saved),
    });

    void save.ended.then((end) => this.settle(body, end));

    const end = await save.send();

    this.busy.set(false);

    if (!end) {
      this.unanswered = save;
      this.problem.set({
        heading: 'No answer. It may have worked.',
        body: 'Filamentry looks it up as soon as the server answers.',
      });
    }
  }

  private settle(body: Body, end: SaveEnd<Saved>): void {
    this.unanswered = null;
    // The result is known, so the next request is a new one.
    this.key.reset();

    if (end.kind === 'done' || end.kind === 'removed') {
      this.problem.set(null);
      this.end.set({ kind: 'done', body, saved: end.kind === 'done' ? end.saved : null });
    } else {
      this.refuse(end.problem.detail);
      this.end.set({ kind: 'refused', body });
    }
  }
}

/** Kept outside the panels, so that closing one doesn't forget a request without an answer. */
@Injectable({ providedIn: 'root' })
export class BuildRequests {
  private readonly pending = inject(PendingSaves);

  private readonly found = new Map<string, unknown>();

  of<Body, Saved>(target: string, refusedHeading: string): BuildRequest<Body, Saved> {
    let request = this.found.get(target) as BuildRequest<Body, Saved> | undefined;

    if (!request) {
      request = new BuildRequest<Body, Saved>(this.pending, refusedHeading);
      this.found.set(target, request);
    }

    return request;
  }
}

/** Hands each result to the panel that shows the request, once. Call in an injection context. */
export function whenEnded<Body, Saved>(
  request: () => BuildRequest<Body, Saved> | null,
  handle: (end: RequestEnd<Body, Saved>) => void,
): void {
  effect(() => {
    const shown = request();
    const end = shown?.end();

    if (shown && end) {
      untracked(() => {
        shown.end.set(null);
        handle(end);
      });
    }
  });
}
