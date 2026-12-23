/** Grey shapes of the size of the content. They never move (docs/design/D0.md, "Loading"). */
import { Component, computed, input } from '@angular/core';

/** A library tile: picture, name and one line. */
@Component({
  selector: 'app-skeleton-tile',
  host: { class: 'block', 'aria-hidden': 'true' },
  template: `
    <span class="skel block aspect-[4/3] rounded-m"></span>
    <span class="skel mt-3.5 block h-[15px] w-[64%]"></span>
    <span class="skel mt-[9px] block h-3.5 w-[42%]"></span>
  `,
})
export class SkeletonTile {}

const MOST_ROWS = 5;

/** List rows: as many as last time, 5 at most. */
@Component({
  selector: 'app-skeleton-rows',
  host: { class: 'panel block px-5 py-1', 'aria-hidden': 'true' },
  template: `
    @for (row of shown(); track row) {
      <div class="row g16 py-4" [class.border-t]="row > 0" [class.border-line]="row > 0">
        <span class="skel size-11 flex-none rounded-full"></span>

        <span class="col g8 grow">
          <span class="skel h-3.5" [style.width.%]="46 - row * 4"></span>
          <span class="skel h-[13px]" [style.width.%]="28 - row * 2"></span>
        </span>

        <span class="skel h-3.5 w-[70px]"></span>
      </div>
    }
  `,
})
export class SkeletonRows {
  readonly count = input(MOST_ROWS);

  protected readonly shown = computed(() => {
    const count = Math.min(MOST_ROWS, Math.max(1, this.count()));

    return Array.from({ length: count }, (_, row) => row);
  });
}

/** Lines of text; the last one is shorter. */
@Component({
  selector: 'app-skeleton-text',
  host: { class: 'col g8', 'aria-hidden': 'true' },
  template: `
    @for (width of widths(); track $index) {
      <span class="skel block h-3.5" [style.width.%]="width"></span>
    }
  `,
})
export class SkeletonText {
  readonly lines = input(2);

  protected readonly widths = computed(() =>
    Array.from({ length: this.lines() }, (_, line) => (line === this.lines() - 1 ? 45 : 70)),
  );
}
