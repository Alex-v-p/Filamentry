/**
 * The four figures of one spool with the share bar under them (H1, H36). On a phone the header has
 * the amount and the details have the rest, so only the expected grams and the bar stand here (H2).
 */
import { Component, computed, inject, input } from '@angular/core';

import { toThousandths } from '../../../core/format/decimal';
import { DemoState } from '../../../core/demo/demo-state';
import { Viewport } from '../../../core/shell/viewport';
import { Icon } from '../../../shared/ui/icon/icon';
import { Figure } from '../../../shared/ui/numbers';
import {
  WASTE_MISSING_TEXT,
  onSpoolText,
  reservedText,
  reservedWasteNote,
  roundedGrams,
} from '../text/amount-text';
import { SampleClock } from '../data/sample-clock';
import { expectedLeftText, freeText } from '../text/free-text';
import { ShareBarView, WEIGH_TO_SEE } from './share-bar';
import { shareBar } from './share-parts';
import { weightAge } from '../../../shared/ui/numbers/times';
import {
  SpoolData,
  expectedCaption,
  freeCaption,
  hasDifferentFreeAmount,
  onSpoolCaption,
  reservedCaption,
} from './spool-words';

@Component({
  selector: 'app-spool-figures',
  imports: [Figure, Icon, ShareBarView],
  host: { class: 'col g16' },
  template: `
    @if (!viewport.isPhone()) {
      <div class="grid grid-cols-2 gap-6 lg:grid-cols-4">
        <div>
          <p class="s m">On the spool</p>

          <app-figure [value]="onSpool()">
            {{ onSpoolNote() }}
          </app-figure>
        </div>

        <div>
          <p class="s m">Reserved</p>

          <app-figure [value]="reserved()">
            @if (wasteNote(); as note) {
              <span class="block">{{ note }}</span>
            }

            {{ reservedNote() }}
          </app-figure>
        </div>

        @if (showFree()) {
          <div>
            <p class="s m">Free to use</p>

            <app-figure [value]="free().text" [isShort]="free().isShort">
              @if (free().isShort) {
                <app-icon name="warn" [size]="14" />
              }

              {{ freeNote() }}
            </app-figure>
          </div>
        }

        @if (showExpected()) {
          <div>
            <p class="s m">Expected left</p>

            <app-figure [value]="expected().text" [isShort]="expected().isShort">
              {{ expectedNote() }}
            </app-figure>
          </div>
        }
      </div>
    } @else if (bar() && showExpected()) {
      <p class="b">{{ expectedSentence() }}</p>
    }

    <app-share-bar [bar]="bar()" [isUnknown]="isUnknown()" [unknownText]="unknownText()" />

    @if (missesWaste()) {
      <p class="s m row g8">
        <app-icon name="warn" [size]="14" />
        {{ wasteText }}
      </p>
    }
  `,
})
export class SpoolFigures {
  private readonly demoState = inject(DemoState);

  private readonly sampleClock = inject(SampleClock);

  protected readonly viewport = inject(Viewport);

  readonly data = input.required<SpoolData>();

  protected readonly wasteText = WASTE_MISSING_TEXT;

  private readonly page = computed(() => this.data().page);

  private readonly amount = computed(() => this.page().amount);

  protected readonly isUnknown = computed(() => this.amount().certainty === 'unknown');

  /** A weighing that only waits for the empty weight says so (H11.18). */
  protected readonly unknownText = computed(() => {
    const weighing = this.page().last_weighing;

    if (!weighing?.empty_weight_missing || weighing.gross_g === null) {
      return WEIGH_TO_SEE;
    }

    const now = this.sampleClock.nowFor(this.page().spool.is_demo, weighing.measured_at);
    const age = weightAge(weighing.measured_at, now)!.text;
    const gross = roundedGrams(weighing.gross_g, 'onSpool');

    return (
      `Weighed ${age}, ${gross} with the spool. ` +
      'It counts as soon as you enter the empty weight.'
    );
  });

  protected readonly onSpool = computed(() => onSpoolText(this.amount()));

  protected readonly onSpoolNote = computed(() => {
    const fullDates = this.page().spool.is_demo && this.demoState.usesFullDates();

    const measuredAt = this.page().last_weighing?.measured_at;
    const now = this.sampleClock.nowFor(this.page().spool.is_demo, measuredAt);

    return onSpoolCaption(this.page(), now, fullDates);
  });

  protected readonly reserved = computed(() => reservedText(this.amount(), 1));

  protected readonly wasteNote = computed(() => reservedWasteNote(this.amount()));

  protected readonly reservedNote = computed(() => reservedCaption(this.page()));

  protected readonly free = computed(() => freeText(this.amount()));

  protected readonly freeNote = computed(() => freeCaption(this.page()));

  protected readonly showFree = computed(() => hasDifferentFreeAmount(this.page()));

  protected readonly showExpected = computed(
    () => toThousandths(this.amount().expected_left_g) !== toThousandths(this.amount().net_g),
  );

  protected readonly expected = computed(() => expectedLeftText(this.amount()));

  protected readonly expectedNote = computed(() => expectedCaption(this.page()));

  protected readonly bar = computed(() => shareBar(this.page()));

  protected readonly expectedSentence = computed(
    () => `${expectedLeftText(this.amount(), { inRunningText: true }).text} left after your plan`,
  );

  protected readonly missesWaste = computed(
    () => this.amount().amount_misses_waste || this.amount().reserved_misses_waste,
  );
}
