/** A line with the words that matched marked (board G22). */
import { Component, computed, input } from '@angular/core';

import type { TextRange } from '../data/library-types';

interface Piece {
  text: string;

  isMarked: boolean;
}

@Component({
  selector: 'app-marked-text',
  host: { class: 'inline' },
  template: `
    @for (piece of pieces(); track $index) {
      @if (piece.isMarked) {
        <mark class="rounded-[3px] bg-[var(--selected)] text-inherit">{{ piece.text }}</mark>
      } @else {
        <span>{{ piece.text }}</span>
      }
    }
  `,
})
export class MarkedText {
  readonly text = input.required<string>();

  readonly ranges = input<readonly TextRange[]>([]);

  protected readonly pieces = computed<Piece[]>(() => {
    const text = this.text();
    const pieces: Piece[] = [];
    let end = 0;

    for (const range of this.ranges()) {
      pieces.push(
        { text: text.slice(end, range.start), isMarked: false },
        { text: text.slice(range.start, range.end), isMarked: true },
      );
      end = range.end;
    }

    pieces.push({ text: text.slice(end), isMarked: false });

    return pieces.filter((piece) => piece.text);
  });
}
