/** The sheet as it will come out, one page at a time (H10, H25.2, H30). */
import { Component, computed, inject, input, linkedSignal } from '@angular/core';

import { Viewport } from '../../../core/shell/viewport';
import { Icon } from '../../../shared/ui/icon/icon';
import type { SpoolLabel } from './label-data';
import { LabelPageView } from './label-page-view';
import type { LabelPage, Sheet } from './label-sheets';

@Component({
  selector: 'app-label-preview',
  imports: [Icon, LabelPageView],
  host: { class: 'col g12' },
  template: `
    <h2 class="t2">{{ viewport.isPhone() ? 'The sheet' : 'Preview' }}</h2>

    @if (pages().length > 1) {
      <div class="row g8">
        <button
          type="button"
          class="btn sm icon"
          aria-label="Previous page"
          [attr.aria-disabled]="shownPage() === 0 || null"
          (click)="turn(-1)"
        >
          <app-icon name="left" />
        </button>

        <span class="s m" role="status">{{ pageText() }}</span>

        <button
          type="button"
          class="btn sm icon"
          aria-label="Next page"
          [attr.aria-disabled]="shownPage() === pages().length - 1 || null"
          (click)="turn(1)"
        >
          <app-icon name="right" />
        </button>
      </div>
    } @else {
      <p class="s m">{{ pageText() }}</p>
    }

    <div class="@container w-full" [style.max-width.px]="previewWidth()">
      <app-label-page
        class="border border-line"
        [style]="'--mm: calc(100cqw / ' + sheet().pageWidth + ')'"
        [sheet]="sheet()"
        [page]="pages()[shownPage()]"
        [codesOnly]="viewport.isPhone() && sheet().id !== 'printer'"
        [usedWords]="viewport.isPhone() ? 'Used' : 'Already used'"
      />
    </div>

    @if (sheet().id !== 'printer') {
      <p class="s m">
        @if (sheet().hasCuttingLines) {
          The dashed lines are printed, so you can cut along them. Your browser asks which paper
          printer to use.
        } @else if (viewport.isPhone()) {
          The dashed lines aren’t printed.
        } @else {
          The dashed lines aren’t printed. Your browser asks which paper printer to use.
        }
      </p>
    }
  `,
})
export class LabelPreview {
  readonly sheet = input.required<Sheet>();

  /** At least one. */
  readonly pages = input.required<readonly LabelPage<SpoolLabel>[]>();

  protected readonly viewport = inject(Viewport);

  protected readonly shownPage = linkedSignal<number, number>({
    source: () => this.pages().length,
    computation: (count, previous) => Math.max(0, Math.min(previous?.value ?? 0, count - 1)),
  });

  protected readonly pageText = computed(() => {
    const noun = this.sheet().id === 'printer' ? 'Label' : 'Page';

    return `${noun} ${this.shownPage() + 1} of ${this.pages().length}`;
  });

  /** A label of the label printer is small: don't blow it up to the width of the page. */
  protected readonly previewWidth = computed(() => (this.sheet().id === 'printer' ? 320 : 680));

  protected turn(by: number): void {
    const last = this.pages().length - 1;

    this.shownPage.update((page) => Math.max(0, Math.min(page + by, last)));
  }
}
