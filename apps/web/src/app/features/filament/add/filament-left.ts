/** The box under the weights that says what they give (H4, H16). */
import { Component, computed, inject, input, output } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { SpoolGlyph } from '../../../shared/ui/filament';
import { MovesFocusOn } from '../../../shared/ui/surface';
import type { components } from '../../../core/api/generated/api';
import type { AddValues } from './add-values';
import { isLess } from '../text/compare-grams';
import { exactGrams } from '../text/amount-text';

type SimilarEmptyWeight = components['schemas']['SimilarEmptyWeight'];

@Component({
  selector: 'app-filament-left',
  imports: [MovesFocusOn, SpoolGlyph],
  host: { class: 'panel col g8 p-4' },
  template: `
    <div class="row g12">
      <app-spool-glyph [size]="56" [colour]="colour()" [netGrams]="glyphGrams()" />

      <div>
        <p class="s m">Filament left</p>

        <p class="t2" role="status" data-filament-left>{{ text() }}</p>

        @if (hasFailed()) {
          <p class="s m" role="alert">Couldn’t work this out. You can still add the spool.</p>

          <button
            type="button"
            class="btn sm mt-2"
            appMovesFocusOn="[data-filament-left]"
            (click)="weighed.reload()"
          >
            Try again
          </button>
        }
      </div>
    </div>

    @if (belowEmpty()) {
      <p class="s m">Below the empty weight. This reading won’t count towards stock.</p>
    }

    @if (weighedGross(); as gross) {
      <p class="s m">
        We keep the {{ gross }}. Once you know the empty weight, the rest is worked out. Until then,
        plans don’t use this spool.
      </p>
    }

    @if (offer(); as similar) {
      <button
        type="button"
        class="btn min-h-11"
        appMovesFocusOn="[data-filament-left]"
        (click)="use.emit(similar)"
      >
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

  private readonly api = inject(ApiClient);

  protected readonly belowEmpty = computed(() => {
    const { howMuch, gross, tare, tareAnswer } = this.values();
    return howMuch === 'weigh' && tareAnswer === 'know' && isLess(gross, tare);
  });

  /** Both weights, once they can give an amount. */
  private readonly weights = computed(() => {
    const { howMuch, gross, tare, tareAnswer } = this.values();

    if (howMuch !== 'weigh' || tareAnswer !== 'know' || gross === null || tare === null) {
      return undefined;
    }

    return isLess(gross, tare) ? undefined : { gross_g: gross, tare_g: tare };
  });

  protected readonly weighed = createResource({
    params: () => this.weights(),
    load: (query) => this.api.get('/api/v1/filament/new-spool/filament-left', { query }),
  });

  /** No answer: the weights themselves are fine, so nothing stops the form. */
  protected readonly hasFailed = computed(() => this.weighed.problem() !== null);

  protected readonly left = computed(() => {
    const { howMuch, rough, full } = this.values();

    if (howMuch === 'full') {
      return full;
    }

    if (howMuch === 'rough') {
      return rough;
    }

    return this.weights() ? (this.weighed.data()?.net_g ?? null) : null;
  });

  protected readonly glyphGrams = computed(() => {
    const grams = this.left();
    return grams === null ? null : Number(grams);
  });

  protected readonly text = computed(() => {
    const left = this.left();

    if (left !== null) {
      const { howMuch, tareCopiedFrom } = this.values();
      const rough = howMuch !== 'weigh' || tareCopiedFrom !== null;
      return `${rough ? '≈' : ''}${exactGrams(left)}`;
    }

    // Nothing while the answer isn't there: that is not the same as unknown.
    return this.weights() ? '' : 'Unknown';
  });

  /** The weight that is kept while the empty weight isn't known. */
  protected readonly weighedGross = computed(() => {
    const { howMuch, gross, tare, tareAnswer } = this.values();
    const isKept =
      howMuch === 'weigh' && (tareAnswer === 'unknown' || tare === null) && gross !== null;

    return isKept ? exactGrams(gross) : null;
  });

  protected readonly offer = computed(() => {
    const { howMuch, tareCopiedFrom } = this.values();

    return howMuch === 'weigh' && tareCopiedFrom === null ? this.similar() : null;
  });

  protected weightOf(similar: SimilarEmptyWeight): string {
    return `≈${exactGrams(similar.tare_g)}`;
  }
}
