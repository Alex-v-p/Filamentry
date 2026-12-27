import { Component, computed, input } from '@angular/core';

import { formatTime } from '../../core/format/instant';
import { SampleMark } from '../ui/numbers/sample-mark';
import { PrintCoverage, coverageWords } from './coverage-text';

const KIND_CLASSES = {
  checked: 'bg-ink',
  not_checked: 'hatch',
  paused: 'border border-line-strong',
} as const;

/**
 * How much of a print was checked: the words, and the time from its start to now or its end with
 * nothing cut out of it. Filled is checked, hatched is not checked, empty with a line is paused.
 * The recording's numbers always carry "Demo numbers".
 */
@Component({
  selector: 'app-coverage-bar',
  imports: [SampleMark],
  host: { class: 'col g8' },
  template: `
    <p class="b">{{ words().headline }}</p>

    @if (pieces().length) {
      <div class="flex h-4 w-full overflow-hidden rounded-s" aria-hidden="true">
        @for (piece of pieces(); track piece.key) {
          <span
            class="block h-full min-w-[2px]"
            [class]="piece.classes"
            [style.flex-grow]="piece.seconds"
            [style.flex-basis.px]="0"
          ></span>
        }
      </div>

      <p class="s m row sp">
        <span>{{ from() }}</span>

        <span>{{ until() }}</span>
      </p>
    }

    @if (words().count; as count) {
      <p class="s">{{ count }}</p>
    }

    @for (line of words().lines; track line) {
      <p class="s m">{{ line }}</p>
    }

    @if (coverage().is_demo) {
      <app-sample-mark class="self-start" words="Demo numbers" />
    }
  `,
})
export class CoverageBar {
  readonly coverage = input.required<PrintCoverage>();

  protected readonly words = computed(() => coverageWords(this.coverage()));

  protected readonly pieces = computed(() =>
    this.coverage().stretches.map((stretch) => ({
      key: `${stretch.kind} ${stretch.began_at}`,
      classes: KIND_CLASSES[stretch.kind],
      seconds: (Date.parse(stretch.ended_at) - Date.parse(stretch.began_at)) / 1000,
    })),
  );

  protected readonly from = computed(() => formatTime(this.coverage().stretches[0]?.began_at));

  protected readonly until = computed(() => formatTime(this.coverage().stretches.at(-1)?.ended_at));
}
