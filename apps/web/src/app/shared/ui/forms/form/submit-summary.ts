import { Component, computed, input, linkedSignal } from '@angular/core';

import { RouterLink } from '@angular/router';
import { SubmitFeedback } from './submit-feedback';

@Component({
  selector: 'app-submit-summary',
  imports: [RouterLink],
  host: { class: 'block min-w-0 w-full' },
  template: `
    <span class="sr" aria-live="polite" aria-atomic="true">{{ feedback().announcement() }}</span>

    @if (feedback().waiting()) {
      <div class="note warn">
        <p>No answer yet. It may have worked.</p>
        <button type="button" class="link min-h-11" (click)="feedback().submit()">
          Check again
        </button>
      </div>
    } @else if (feedback().issues().length) {
      <div class="max-h-[28dvh] overflow-y-auto overscroll-contain">
        @if (feedback().errors().length) {
          <div class="note bad">
            <div class="col min-w-0 grow">
              <p class="b">
                {{ hasFields() ? 'To save, complete these fields' : 'Couldn’t save' }}
              </p>

              @for (issue of shown(); track $index) {
                @if (feedback().canFocus(issue)) {
                  <button
                    type="button"
                    class="link min-h-11 text-left"
                    (click)="feedback().focus([issue])"
                  >
                    {{ issue.message }}
                  </button>
                } @else {
                  <p class="s wrap-anywhere">{{ issue.message }}</p>

                  @switch (issue.action) {
                    @case ('Free up space') {
                      <a class="link flex min-h-11 items-center" routerLink="/storage"
                        >Free up space</a
                      >
                    }
                    @case ('Sign in') {
                      <a class="link flex min-h-11 items-center" routerLink="/sign-in">Sign in</a>
                    }
                    @default {
                      @if (issue.action === 'Review changes' && feedback().canReview) {
                        <button
                          type="button"
                          class="link min-h-11 text-left"
                          (click)="feedback().review()"
                        >
                          Review changes
                        </button>
                      } @else if (issue.field && !issue.retry) {
                        <p class="s wrap-anywhere">Check {{ issue.field.replaceAll('_', ' ') }}.</p>
                      } @else {
                        <button
                          type="button"
                          class="link min-h-11 text-left"
                          (click)="issue.retry ? issue.retry() : feedback().submit()"
                        >
                          Try again
                        </button>
                      }
                    }
                  }
                }
              }

              @if (remaining() > 0) {
                <button type="button" class="link min-h-11 text-left" (click)="expanded.set(true)">
                  and {{ remaining() }} more
                </button>
              }
            </div>
          </div>
        }

        @if (feedback().warnings().length) {
          <div class="note warn">
            <div class="col grow">
              @for (warning of feedback().warnings(); track $index) {
                <p class="s">{{ warning.message }}</p>
              }

              @if (!feedback().errors().length && overridable()) {
                <button type="button" class="btn min-h-11" (click)="feedback().submit(true)">
                  Do it anyway
                </button>
              }
            </div>
          </div>
        }
      </div>
    } @else if (feedback().notice()) {
      <p class="s m">{{ feedback().notice() }}</p>
    }
  `,
})
export class SubmitSummary {
  readonly feedback = input.required<SubmitFeedback>();

  protected readonly expanded = linkedSignal({
    source: () => this.feedback().attempt(),
    computation: () => false,
  });
  protected readonly shown = computed(() => {
    const errors = this.feedback().errors();
    return this.expanded() ? errors : errors.slice(0, 3);
  });
  protected readonly hasFields = computed(() =>
    this.feedback()
      .errors()
      .some((issue) => this.feedback().canFocus(issue)),
  );
  protected readonly remaining = computed(
    () => this.feedback().errors().length - this.shown().length,
  );
  protected readonly overridable = computed(() =>
    this.feedback()
      .warnings()
      .every((issue) => !!issue.token),
  );
}
