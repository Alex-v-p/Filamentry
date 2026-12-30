/** The one form for the result of a print (D6, "Result form"): it reads what it is filled with. */
import { NgTemplateOutlet } from '@angular/common';
import { Component, computed, inject, input, linkedSignal, output, signal } from '@angular/core';
import { Observable, forkJoin, map } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Icon } from '../../ui/icon/icon';
import { SurfaceFrame } from '../../ui/surface';
import type { AttemptView, LogAttemptRequest, ResultFormFacts } from './api-types';
import type { FormContext } from './form-state';
import { draftRequest } from './request';
import { startingAnswers } from './result-controller';
import { ResultSheet } from './result-sheet';
import type { ResultFormHost, ResultFormInput, ResultFormOutcome } from './result-form-types';

type Asked =
  { use: 'log'; body: LogAttemptRequest } | { use: 'confirm' | 'change'; printId: string };

interface Loaded {
  facts: ResultFormFacts;

  attempt: AttemptView | null;

  draft?: LogAttemptRequest;
}

@Component({
  selector: 'app-print-result-form',
  imports: [Icon, NgTemplateOutlet, ResultSheet, SurfaceFrame],
  template: `
    @if (context(); as context) {
      <!-- Another use, or another print, is another form. -->
      @for (form of [context.input.use + ' ' + (context.attempt?.id ?? '')]; track form) {
        <app-result-sheet
          [context]="context"
          [host]="host()"
          [startAt]="startAt()"
          [factsState]="factsState()"
          [factsProblem]="resource.problem()?.detail ?? null"
          (editing)="editing.emit()"
          (outcome)="outcome.emit($event)"
          (reload)="resource.reload()"
          (draftChanged)="draft.set($event)"
          [previousAnswers]="previous()"
          (changeAsked)="previous.set($event); isChanging.set(true)"
        />
      }
    } @else if (host() === 'drawer') {
      <app-surface-frame>
        <ng-container [ngTemplateOutlet]="waiting" />
      </app-surface-frame>
    } @else {
      <ng-container [ngTemplateOutlet]="waiting" />
    }

    <ng-template #waiting>
      @if (resource.problem()?.status === 404) {
        <p class="b">This print isn’t here</p>
        <p class="s m">
          {{ resource.problem()?.detail || 'Check the plate or print and try again.' }}
        </p>
        <button type="button" class="btn" (click)="resource.reload()">Try again</button>
      } @else if (resource.status() === 'failed') {
        <div class="col g8" role="alert">
          <p class="st bad"><app-icon name="warn" />Your prints didn’t load</p>
          <p>{{ resource.problem()?.detail }}</p>

          <button type="button" class="btn sm self-start" (click)="resource.reload()">
            Try again
          </button>
        </div>
      } @else {
        <p class="row g8 s m" role="status">
          <span class="spin"></span>
          Loading
        </p>
      }
    </ng-template>
  `,
  // The frame of a drawer is as high as what is around it: without a height here the drawer grows
  // with the form, and nothing in it scrolls.
  host: { class: 'block', '[class.h-full]': "host() === 'drawer'" },
})
export class PrintResultForm {
  readonly input = input.required<ResultFormInput>();

  readonly host = input.required<ResultFormHost>();

  readonly outcome = output<ResultFormOutcome>();
  readonly editing = output<void>();

  private readonly api = inject(ApiClient);

  /** "Change what I confirmed" was pressed. */
  protected readonly previous = linkedSignal<import('./answers').Answers | undefined>(() => {
    this.input();
    return undefined;
  });
  protected readonly isChanging = linkedSignal(() => {
    this.input();

    return false;
  });

  /** What the log asks the lines for; it follows the printed thing and the times. */
  protected readonly draft = signal<LogAttemptRequest | null>(null);

  protected readonly resource = createResource<Asked, Loaded>({
    params: (): Asked => {
      const asked = this.input();

      if (asked.use === 'log') {
        return {
          use: asked.use,
          body: this.draft() ?? draftRequest(asked, startingAnswers(asked)),
        };
      }

      return { use: asked.use, printId: asked.printId };
    },
    load: (params): Observable<Loaded> => {
      if ('body' in params) {
        return this.api
          .post('/api/v1/printer/attempts/draft-form', { body: params.body })
          .pipe(map((facts) => ({ facts, attempt: null, draft: params.body })));
      }

      const path = { attempt_id: params.printId };

      return forkJoin({
        facts: this.api.get('/api/v1/printer/attempts/{attempt_id}/form', { path }),
        attempt: this.api.get('/api/v1/printer/attempts/{attempt_id}', { path }),
      });
    },
    keepPrevious: true,
  });

  /**
   * A print that is confirmed with a line still open is changed, not confirmed again. Decided once
   * per print, so that the form doesn't turn into another one while it is open.
   */
  private readonly openLine = linkedSignal<
    AttemptView | null,
    { printId: string; isOpen: boolean } | null
  >({
    source: () => this.resource.data()?.attempt ?? null,
    computation: (attempt, previous) => {
      if (!attempt) {
        return null;
      }

      if (previous?.value?.printId === attempt.id) {
        return previous.value;
      }

      const isOpen =
        !!attempt.confirmed_at &&
        !attempt.waiting_because &&
        attempt.owner_result !== 'unknown' &&
        !attempt.settlement_complete;

      return { printId: attempt.id, isOpen };
    },
  });

  protected readonly context = computed<FormContext | null>(() => {
    const data = this.resource.data();

    const asked = this.input();

    // The answer for another print never stands in for this one.
    if (!data || (asked.use !== 'log' && this.resource.outdated())) {
      return null;
    }

    const isChange =
      asked.use === 'confirm' && (this.isChanging() || this.openLine()?.isOpen === true);
    const input: ResultFormInput = isChange
      ? { use: 'change', printId: asked.printId, startAt: 'first-open-line' }
      : asked;

    return { input, ...data };
  });

  /** The log keeps showing the lines of the earlier draft, but they can't be saved. */
  protected readonly factsState = computed(() => {
    if (this.input().use !== 'log' || !this.resource.outdated()) {
      return 'current';
    }

    return this.resource.refreshFailed() ? 'failed' : 'loading';
  });

  protected readonly startAt = computed(() => {
    const input = this.context()?.input;

    return input?.use === 'change' ? input.startAt : undefined;
  });
}
