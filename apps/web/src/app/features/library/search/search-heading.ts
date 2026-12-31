/**
 * The title block of every search page: what was found, the fields that matched and the corrected
 * word (boards A3, A5, G22, G23 and G75). It stands above the chips; on a phone below them, beside
 * the sort button.
 */
import { DOCUMENT } from '@angular/common';
import { Component, computed, inject } from '@angular/core';

import { focusPageTitle } from '../../../core/shell/page-title-focus';
import { ShellSearch } from '../../../core/shell/shell-search';
import { Viewport } from '../../../core/shell/viewport';
import { MovesFocusOn } from '../../../shared/ui/surface';
import { SearchAnswer } from './search-answer';

@Component({
  selector: 'app-search-heading',
  imports: [MovesFocusOn],
  templateUrl: './search-heading.html',
  host: { class: 'block' },
})
export class SearchHeading {
  protected readonly answer = inject(SearchAnswer);

  protected readonly viewport = inject(Viewport);

  private readonly search = inject(ShellSearch);

  private readonly document = inject(DOCUMENT);

  /**
   * On a phone the "Nothing matches" block holds its own title, under its icon (board G76). The
   * pages with sections don't have that block.
   */
  private readonly hasOwnBlock = computed(
    () => this.viewport.isPhone() && !this.answer.hasOwnSections(),
  );

  protected readonly isShown = computed(() => {
    const isOwnBlock = this.hasOwnBlock() && this.answer.total() === 0;

    return !!this.answer.title() && !this.answer.hasFailed() && !isOwnBlock;
  });

  /** Next to the title; the "Nothing matches" block of a phone has its own button. */
  protected readonly hasClearSearch = computed(
    () => this.answer.total() === 0 && !this.hasOwnBlock(),
  );

  protected clearSearch(): void {
    // The title of the list only shows once the words are gone.
    void this.search.showAllModels().then(() => setTimeout(() => focusPageTitle(this.document)));
  }
}
