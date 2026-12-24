/** The box under the weights that says what they give (H4, H16). */
import { Component, computed, input, output } from '@angular/core';

import { SpoolGlyph } from '../../../shared/ui/filament';
import type { components } from '../../../core/api/generated/api';
import { exactGrams, isLess, takeGrams } from '../forms/preview-grams';
import type { AddValues } from './add-values';

type SimilarEmptyWeight = components['schemas']['SimilarEmptyWeight'];

@Component({
  selector: 'app-filament-left',
  imports: [SpoolGlyph],
  host: { class: 'panel col g8 p-4' },
  template: `
    <div class="row g12">
      <app-spool-glyph [size]="56" [colour]="colour()" [netGrams]="left() === null ? null : 500" />

      <div>
        <p class="s m">Filament left</p>

        <p class="t2" role="status">{{ text() }}</p>
      </div>
    </div>

    @if (weighedGross(); as gross) {
      <p class="s m">
        We keep the {{ gross }}. Once you know the empty weight, the rest is worked out. Until then,
        plans don’t use this spool.
      </p>
    }

    @if (offer(); as similar) {
      <button type="button" class="btn sm" (click)="use.emit(similar)">
        Use {{ weightOf(similar) }}, like {{ similar.label }}. Marked as rough.
      </button>
    }
  `,
})
export class FilamentLeft {
  readonly values = input.required<AddValues>();

  readonly colour = input<string | null>(null);

  readonly similar = input<SimilarEmptyWeight | null>(null);

  readonly use = output<SimilarEmptyWeight>();

  protected readonly left = computed(() => {
    const { howMuch, gross, tare, tareAnswer, rough } = this.values();

    if (howMuch === 'rough') {
      return rough;
    }

    if (howMuch !== 'weigh' || tareAnswer !== 'know' || isLess(gross, tare)) {
      return null;
    }

    return takeGrams(gross, tare);
  });

  protected readonly text = computed(() => {
    const left = this.left();

    return left === null ? 'Unknown' : exactGrams(left);
  });

  /** The weight that is kept while the empty weight isn't known. */
  protected readonly weighedGross = computed(() => {
    const { howMuch, gross, tareAnswer } = this.values();
    const isKept = howMuch === 'weigh' && tareAnswer === 'unknown' && gross !== null;

    return isKept ? exactGrams(gross) : null;
  });

  protected readonly offer = computed(() => {
    const { howMuch, tareCopiedFrom } = this.values();

    return howMuch === 'weigh' && tareCopiedFrom === null ? this.similar() : null;
  });

  protected weightOf(similar: SimilarEmptyWeight): string {
    return exactGrams(similar.tare_g);
  }
}
