import { Component, Injector, afterNextRender, inject, input, viewChild } from '@angular/core';
import { FieldTree, FormField } from '@angular/forms/signals';

import { SubmitFieldDirective } from '../../../shared/ui/forms';
import { SpoolGramsField } from '../forms/spool-grams-field';
import type { HowMuch, TareAnswer } from './add-values';

@Component({
  selector: 'app-how-much-fields',
  imports: [FormField, SpoolGramsField, SubmitFieldDirective],
  host: { class: 'block' },
  template: `
    <fieldset class="col g12">
      <legend class="lab mb-2">How much is left?</legend>

      <div class="row g8 flex-wrap">
        @for (answer of answers; track answer.value) {
          <button
            type="button"
            class="btn min-h-11 grow"
            [attr.aria-pressed]="howMuch()().value() === answer.value"
            [disabled]="locked()"
            (click)="choose(answer.value)"
          >
            {{ answer.text }}
          </button>
        }
      </div>

      @switch (howMuch()().value()) {
        @case ('weigh') {
          <app-spool-grams-field
            appSubmitField="gross"
            label="Weight on the scale"
            hint="Spool and filament together"
            [formField]="gross()"
          />

          <app-spool-grams-field
            appSubmitField="tare"
            label="Empty weight"
            optional
            hint="Leave blank to weigh the empty spool later."
            [formField]="tare()"
          />
        }
        @case ('rough') {
          <app-spool-grams-field
            appSubmitField="rough"
            label="About how much?"
            hint="Saved as an estimate."
            [formField]="rough()"
          />
        }
        @case ('full') {
          <app-spool-grams-field
            appSubmitField="full"
            label="Full spool holds"
            hint="Use the amount on the label as an estimate."
            [formField]="full()"
          />
        }
        @default {
          <p class="s m">Amount unknown. You can weigh it later.</p>
        }
      }
    </fieldset>
  `,
})
export class HowMuchFields {
  readonly howMuch = input.required<FieldTree<HowMuch>>();
  readonly gross = input.required<FieldTree<string | null>>();
  readonly tareAnswer = input.required<FieldTree<TareAnswer>>();
  readonly tare = input.required<FieldTree<string | null>>();
  readonly rough = input.required<FieldTree<string | null>>();
  readonly full = input.required<FieldTree<string | null>>();
  readonly locked = input(false);

  private readonly injector = inject(Injector);
  private readonly first = viewChild(SpoolGramsField);

  protected readonly answers = [
    { value: 'full', text: 'Full' },
    { value: 'weigh', text: 'Weigh' },
    { value: 'rough', text: 'About' },
    { value: 'unknown', text: 'Unknown' },
  ] as const;

  protected choose(value: HowMuch): void {
    this.howMuch()().value.set(value);
    if (value === 'weigh') {
      this.tareAnswer()().value.set('know');
    }
    if (value !== 'full' || this.full()().value() === null) {
      afterNextRender(() => this.first()?.focus(), { injector: this.injector });
    }
  }
}
