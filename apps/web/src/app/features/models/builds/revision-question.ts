/**
 * "Keep the one I have" or "Print it again" (Q7, Q24.12): good pieces of a revision that is no
 * longer in use don't count in this build until the owner says so, once for all its prints.
 */
import { Component, computed, inject, input } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { randomId } from '../../../core/api/random-id';
import { Button } from '../../../shared/ui/button/button';
import { Note } from '../../../shared/ui/feedback';
import { Toasts } from '../../../shared/ui/toast';
import { countWords } from '../parts/part-words';
import { ModelStore } from '../data/model-store';
import { BuildRequest, BuildRequests, whenEnded } from './build-requests';

type Question = components['schemas']['RevisionQuestionView'];

type ProgressChanged = components['schemas']['ProgressChanged'];

type Answer = components['schemas']['RevisionAnswer'];

@Component({
  selector: 'app-revision-question',
  imports: [Button, Note],
  host: { class: 'panel col g12 p-4', role: 'group', '[attr.aria-label]': 'title()' },
  template: `
    <h3 class="b wrap-anywhere">{{ title() }}</h3>

    <p class="s m">
      {{ pieces() }} of revision {{ question().revision_label }}
      {{ question().pieces === 1 ? 'doesn’t' : 'don’t' }} count in this build now.
    </p>

    @if (request().problem(); as problem) {
      <app-note kind="bad" [heading]="problem.heading" [body]="problem.body" role="alert" />
    }

    <div class="row g8 wrap">
      <button appButton [saving]="request().busy()" (click)="answer(true)">
        {{ question().pieces === 1 ? 'Keep the one I have' : 'Keep the good ones' }}
      </button>

      <button appButton [saving]="request().busy()" (click)="answer(false)">
        {{ question().pieces === 1 ? 'Print it again' : 'Print all again' }}
      </button>
    </div>
  `,
})
export class RevisionQuestion {
  private readonly api = inject(ApiClient);

  private readonly requests = inject(BuildRequests);

  private readonly store = inject(ModelStore);

  private readonly toasts = inject(Toasts);

  readonly projectId = input.required<string>();

  readonly question = input.required<Question>();

  protected readonly request = computed<BuildRequest<Answer, ProgressChanged>>(() =>
    this.requests.of(
      `revision:${this.projectId()}:${this.question().revision_id}`,
      'Nothing was changed',
    ),
  );

  private readonly part = computed(() => this.question().part_name ?? 'This part');

  protected readonly title = computed(
    () => `${this.part()} is revision ${this.question().in_use_label} now`,
  );

  protected readonly pieces = computed(() => countWords(this.question().pieces, 'good piece'));

  constructor() {
    whenEnded(
      () => this.request(),
      (end) => {
        if (end.kind === 'done') {
          const eventId = end.saved?.event_id;
          const isKept = end.body.counts;

          this.toasts.success(
            `${this.part()}: revision ${this.question().revision_label} ${isKept ? 'counts' : 'is printed again'}`,
            { action: eventId ? { label: 'Undo', run: () => this.undo(eventId) } : undefined },
          );
        }

        this.store.reload();
      },
    );
  }

  protected async answer(counts: boolean): Promise<void> {
    const request = this.request();

    if (request.isUnanswered) {
      await request.checkAgain();
      return;
    }

    const body: Answer = { counts, may_be_printed: false };

    await request.send(body, (idempotencyKey) =>
      this.api.post('/api/v1/planner/projects/{project_id}/revisions/{revision_id}', {
        path: { project_id: this.projectId(), revision_id: this.question().revision_id },
        body,
        idempotencyKey,
      }),
    );
  }

  private undo(eventId: string): void {
    this.api
      .post('/api/v1/planner/undo/{event_id}', {
        path: { event_id: eventId },
        idempotencyKey: randomId(),
      })
      .subscribe({
        next: () => {
          this.toasts.success('Undone');
          this.store.reload();
        },
        error: () => this.toasts.error('That couldn’t be undone. See Activity.'),
      });
  }
}
