import { Component, computed, input, linkedSignal, output } from '@angular/core';

import {
  CheckGroupField,
  RadioField,
  type Choice,
  SubmitFeedback,
  SubmitFeedbackDirective,
  SubmitFieldDirective,
  SubmitSummary,
} from '../../../shared/ui/forms';

export type FilamentRule =
  | { kind: 'any' }
  | { kind: 'same'; brand: boolean; family: boolean; finish: boolean }
  | { kind: 'spool'; spoolId: string };

export type SameValue = 'brand' | 'family' | 'finish';

/** Which spools a plate may use (boards K26.10 and K26.29). Saves nothing. */
@Component({
  selector: 'app-filament-picker',
  imports: [
    SubmitFeedbackDirective,
    SubmitFieldDirective,
    SubmitSummary,
    CheckGroupField,
    RadioField,
  ],
  template: `
    <form class="col g12" [appSubmitFeedback]="feedback">
      <app-radio-field label="Filament" [choices]="choices()" [(value)]="pick" />

      @if (pick() === 'same') {
        <app-check-group-field
          appSubmitField="same"
          label="Same as now"
          [choices]="sameChoices()"
          [(value)]="same"
        />

        @if (matches(); as count) {
          <p class="s m" role="status">{{ count }}</p>
        }
      }

      <app-submit-summary [feedback]="feedback" />

      <div class="row g8 wrap">
        <button type="submit" class="btn pri">Done</button>

        <button type="button" class="btn" (click)="cancelled.emit()">Cancel</button>
      </div>
    </form>
  `,
})
export class FilamentPicker {
  readonly value = input.required<FilamentRule>();

  readonly spools = input.required<readonly { id: string; name: string }[]>();

  /** Such as "Any black PETG". */
  readonly anyText = input('Any spool of this colour and material');

  /** Values that are unknown on the compared spool: they can't be ticked. */
  readonly unknown = input<readonly SameValue[]>([]);

  /** Such as "2 spools match"; null when nobody can count them. */
  readonly matches = input<string | null>(null);

  readonly chosen = output<FilamentRule>();

  readonly cancelled = output<void>();

  protected readonly choices = computed<Choice<string>[]>(() => [
    { value: 'any', text: this.anyText() },
    { value: 'same', text: 'Only the same brand, family or finish…' },
    ...this.spools().map((spool) => ({ value: `spool:${spool.id}`, text: `Always ${spool.name}` })),
  ]);

  protected readonly sameChoices = computed<Choice<SameValue>[]>(() =>
    (
      [
        ['brand', 'Brand'],
        ['family', 'Family'],
        ['finish', 'Finish'],
      ] as const
    ).map(([value, text]) => ({
      value,
      text,
      unavailable: this.unknown().includes(value) ? 'Unknown on this spool' : undefined,
    })),
  );

  protected readonly pick = linkedSignal<string | null>(() => {
    const rule = this.value();

    return rule.kind === 'spool' ? `spool:${rule.spoolId}` : rule.kind;
  });

  protected readonly same = linkedSignal<readonly SameValue[]>(() => {
    const rule = this.value();

    return rule.kind === 'same'
      ? (['brand', 'family', 'finish'] as const).filter((value) => rule[value])
      : [];
  });

  /** For the host's closing question. */
  readonly isChanged = computed(() => JSON.stringify(this.rule()) !== JSON.stringify(this.value()));

  protected readonly mistake = computed(() =>
    this.pick() === 'same' && this.same().length === 0
      ? 'Tick at least one of the three.'
      : null,
  );

  protected readonly feedback = new SubmitFeedback({
    validate: () => {
      const message = this.mistake();
      return message ? [{ field: 'same', message }] : [];
    },
    submit: () => this.done(),
  });

  private done(): void {
    if (this.mistake() === null) {
      this.chosen.emit(this.rule());
    }
  }

  private rule(): FilamentRule {
    const pick = this.pick() ?? 'any';

    if (pick.startsWith('spool:')) {
      return { kind: 'spool', spoolId: pick.slice('spool:'.length) };
    }

    if (pick === 'same') {
      const same = this.same();

      return {
        kind: 'same',
        brand: same.includes('brand'),
        family: same.includes('family'),
        finish: same.includes('finish'),
      };
    }

    return { kind: 'any' };
  }
}
