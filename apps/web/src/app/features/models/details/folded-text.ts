/** A text of the owner that shows four lines first (D2, "What folds"). */
import { Component, computed, input, signal } from '@angular/core';

const LINES_SHOWN = 4;

/** Fewer than fit in the narrowest column, so that no text is ever cut without a way to open it. */
const CHARACTERS_PER_LINE = 36;

/** About as many lines as it takes on the screen, never too few. */
export function isFolded(text: string): boolean {
  const lines = text
    .split('\n')
    .map((line) => Math.max(1, Math.ceil(line.length / CHARACTERS_PER_LINE)));

  return lines.reduce((sum, count) => sum + count, 0) > LINES_SHOWN;
}

@Component({
  selector: 'app-folded-text',
  host: { class: 'block' },
  template: `
    <p
      class="[overflow-wrap:anywhere] whitespace-pre-line"
      [class.line-clamp-4]="canFold() && !isOpen()"
    >
      {{ text() }}
    </p>

    @if (canFold()) {
      <button
        type="button"
        class="link"
        [attr.aria-expanded]="isOpen()"
        [attr.aria-label]="(isOpen() ? 'Show fewer of the ' : 'Show all of the ') + name()"
        (click)="isOpen.set(!isOpen())"
      >
        {{ isOpen() ? 'Show fewer' : 'Show all' }}
      </button>
    }
  `,
})
export class FoldedText {
  readonly text = input.required<string>();

  /** "description", for who can't see where the button stands. */
  readonly name = input.required<string>();

  protected readonly isOpen = signal(false);

  protected readonly canFold = computed(() => isFolded(this.text()));
}
