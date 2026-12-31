/** Each part is as wide as its grams, at least 4 px. */
import { Component, input } from '@angular/core';

import { Hatch } from '../../../shared/ui/numbers';
import type { ShareBar, SharePart } from './share-parts';

const PART_CLASS: Record<SharePart['kind'], string> = {
  use: 'bg-ink',
  extra: 'hatch border border-line-strong',
  free: 'border border-dashed border-line-strong bg-surface',
};

export const WEIGH_TO_SEE = 'Weigh it to see what is left. Plans leave this spool out until then.';

@Component({
  selector: 'app-share-bar',
  imports: [Hatch],
  host: { class: 'col g12' },
  template: `
    @if (bar(); as bar) {
      <div class="flex h-14 gap-0.5 max-md:h-12" aria-hidden="true">
        @for (part of bar.parts; track part.kind) {
          <span
            class="min-w-1 basis-0 rounded-s"
            [class]="classOf[part.kind]"
            [style.flex-grow]="part.width"
          ></span>
        }
      </div>

      <ul class="row g16 wrap s">
        @for (part of bar.parts; track part.kind) {
          <li class="row g8">
            <span
              class="inline-block size-3.5 rounded-s"
              [class]="classOf[part.kind]"
              aria-hidden="true"
            ></span>

            <span>
              <b>{{ part.grams }}</b>
              {{ part.words }}
            </span>
          </li>
        }
      </ul>

      @if (bar.sentence) {
        <p class="s m max-w-[70ch]">{{ bar.sentence }}</p>
      }
    } @else if (isUnknown()) {
      <app-hatch class="h-14 w-full max-md:h-12" />

      <p class="s m">{{ unknownText() }}</p>
    }
  `,
})
export class ShareBarView {
  readonly bar = input.required<ShareBar | null>();

  readonly isUnknown = input(false);

  /** Why it is unknown, and what makes it known. */
  readonly unknownText = input(
    'Weigh it to see what is left. Plans leave this spool out until then.',
  );

  protected readonly classOf = PART_CLASS;
}
