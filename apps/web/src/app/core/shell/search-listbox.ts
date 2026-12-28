/** The list under the search field: boards G20, G21, G24, G26 and G27. */
import { Component, input, output, signal } from '@angular/core';

import { SpoolGlyph } from '../../shared/ui/filament';
import { Icon } from '../../shared/ui/icon/icon';
import { DemoMark } from '../../shared/ui/numbers/demo-mark';
import { SampleMark } from '../../shared/ui/numbers/sample-mark';
import { SearchGroup, SearchRow, SearchText } from './search-suggestions';

interface Piece {
  text: string;

  isMarked: boolean;
}

@Component({
  selector: 'app-search-listbox',
  imports: [DemoMark, Icon, SampleMark, SpoolGlyph],
  templateUrl: './search-listbox.html',
  host: { class: 'block' },
})
export class SearchListbox {
  readonly listId = input.required<string>();

  readonly hint = input<string | null>(null);

  readonly groups = input.required<readonly SearchGroup[]>();

  /** The row that Enter opens; nothing is marked until an arrow key is used. */
  readonly markedId = input<string | null>(null);

  readonly chosen = output<SearchRow>();

  /** Addresses of pictures that didn't load; their rows show the file icon. */
  protected readonly brokenPictures = signal<ReadonlySet<string>>(new Set());

  protected pictureFailed(url: string): void {
    this.brokenPictures.update((broken) => new Set([...broken, url]));
  }

  protected isChoice(row: SearchRow): boolean {
    return !!row.run || row.searchFor !== undefined;
  }

  protected optionId(row: SearchRow): string {
    return `${this.listId()}-${row.id}`;
  }

  protected pieces(value: SearchText | string): Piece[] {
    if (typeof value === 'string') {
      return [{ text: value, isMarked: false }];
    }

    const pieces: Piece[] = [];
    let end = 0;

    for (const range of value.ranges) {
      pieces.push(
        { text: value.text.slice(end, range.start), isMarked: false },
        { text: value.text.slice(range.start, range.end), isMarked: true },
      );
      end = range.end;
    }

    pieces.push({ text: value.text.slice(end), isMarked: false });

    return pieces.filter((piece) => piece.text);
  }
}
