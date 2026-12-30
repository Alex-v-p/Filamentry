import { Component, input, output } from '@angular/core';

import { ErrorText, SubmitFieldDirective } from '../../ui/forms';
import { Icon } from '../../ui/icon/icon';
import type { FitResult } from './api-types';
import { FitQuestion } from './fit-question';
import type { PartState } from './form-state';

export interface PartFit {
  revisionId: string;

  fit: FitResult;
}

export interface PartGood {
  revisionId: string;

  good: number | null;
  typed?: string;
}

/** "What came out?": Good or Failed per part, or the number that is good. */
@Component({
  selector: 'app-parts-question',
  imports: [SubmitFieldDirective, ErrorText, FitQuestion, Icon],
  host: { class: 'col g8' },
  template: `
    <p class="lab">What came out?</p>

    <ul class="col g8">
      @for (part of parts(); track part.line.revision_id) {
        <li class="panel col g12 px-4 py-3.5">
          <div class="row g12 flex-wrap">
            <div class="grow">
              <p class="b">{{ nameOf(part) }}</p>

              @if (part.line.copies > 1) {
                <p class="s m">{{ part.line.copies }} pieces</p>
              }
            </div>

            @if (part.line.copies === 1) {
              <div class="seg grow basis-48" role="group" [attr.aria-label]="nameOf(part)">
                <button
                  type="button"
                  class="min-h-11 justify-center"
                  [attr.aria-pressed]="part.good === 1"
                  [attr.aria-disabled]="locked() || null"
                  (click)="answer(part, 1)"
                >
                  <app-icon name="check" />
                  Good
                </button>

                <button
                  type="button"
                  class="min-h-11 justify-center"
                  [attr.aria-pressed]="part.good === 0"
                  [attr.aria-disabled]="locked() || null"
                  (click)="answer(part, 0)"
                >
                  <app-icon name="x" />
                  Failed
                </button>
              </div>
            }
          </div>

          @if (part.line.copies > 1) {
            <div
              class="row sp"
              [appSubmitField]="'contents.' + part.line.revision_id + '.good'"
              submitTarget="input"
            >
              <span class="lab">How many are good?</span>

              <div class="row g8" role="group" [attr.aria-label]="'Good pieces of ' + nameOf(part)">
                <button
                  type="button"
                  class="btn icon"
                  aria-label="One less"
                  [attr.aria-disabled]="locked() || part.good === 0 || null"
                  (click)="step(part, -1)"
                >
                  <app-icon name="minus" />
                </button>

                <input
                  class="input min-h-11 w-14 text-center"
                  type="text"
                  inputmode="numeric"
                  [attr.aria-label]="'Good pieces of ' + nameOf(part)"
                  [readOnly]="locked()"
                  [value]="part.typed ?? part.good ?? ''"
                  (input)="type(part, $event)"
                />

                <button
                  type="button"
                  class="btn icon"
                  aria-label="One more"
                  [attr.aria-disabled]="locked() || part.good === part.line.copies || null"
                  (click)="step(part, 1)"
                >
                  <app-icon name="plus" />
                </button>
              </div>
            </div>

            <p class="s" [class.m]="part.good === null">
              {{
                part.good === null
                  ? 'Not answered yet'
                  : part.good < 0 || part.good > part.line.copies
                    ? 'Check the number of pieces'
                    : part.good + ' good, ' + (part.line.copies - part.good) + ' failed'
              }}
            </p>
          }

          @if (part.showsFit) {
            <app-fit-question
              [fit]="part.fit"
              [part]="nameOf(part)"
              [locked]="locked()"
              (chosen)="fitted.emit({ revisionId: part.line.revision_id, fit: $event })"
            />
          }
        </li>
      }

      @for (object of unrecognised(); track $index) {
        <li class="panel col g4 px-4 py-3.5">
          <p class="b">{{ object }}</p>
          <p class="s m">Not linked to a part, counts for none</p>
        </li>
      }
    </ul>

    @if (error()) {
      <app-error-text>{{ error() }}</app-error-text>
    }
  `,
})
export class PartsQuestion {
  readonly parts = input.required<readonly PartState[]>();

  readonly unrecognised = input<readonly string[]>([]);

  readonly locked = input(false);

  readonly error = input<string | null>(null);

  readonly answered = output<PartGood>();

  readonly fitted = output<PartFit>();

  protected nameOf({ line }: PartState): string {
    return line.part_name ?? line.model_name ?? 'Unnamed part';
  }

  protected answer(part: PartState, good: number | null): void {
    if (!this.locked()) {
      this.answered.emit({ revisionId: part.line.revision_id, good });
    }
  }

  protected step(part: PartState, by: number): void {
    const next = (part.good ?? (by > 0 ? 0 : 1)) + by;

    this.answer(part, Math.min(part.line.copies, Math.max(0, next)));
  }

  protected type(part: PartState, event: Event): void {
    const field = event.target as HTMLInputElement;
    if (this.locked()) {
      return;
    }
    const typed = field.value;
    const value = typed.trim();
    const good = value === '' ? null : /^\d+$/.test(value) ? Number(value) : -1;
    this.answered.emit({ revisionId: part.line.revision_id, good, typed });
  }
}
