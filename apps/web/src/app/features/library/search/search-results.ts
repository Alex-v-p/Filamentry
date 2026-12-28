/** The results of a search: boards A3, A5, G22 to G24, G28, G75 and G76. */
import { Component, computed, inject } from '@angular/core';

import { Viewport } from '../../../core/shell/viewport';
import { Note, ProblemBlock } from '../../../shared/ui/feedback';
import { Icon } from '../../../shared/ui/icon/icon';
import { ShowMore } from '../../../shared/ui/lists/show-more';
import { SampleMark } from '../../../shared/ui/numbers/sample-mark';
import { MovesFocusOn } from '../../../shared/ui/surface';
import { LibraryAi } from '../../ai/library/library-ai';
import { MeaningResults } from '../../ai/library/meaning-results';
import { LibraryAddress } from '../data/library-address';
import { LibraryStore } from '../data/library-store';
import { ModelTable } from '../list/model-table';
import { ModelTile } from '../tiles/model-tile';
import { LargeMatch } from './large-match';
import { NothingFound } from './nothing-found';
import { SearchAnswer } from './search-answer';
import { SearchOpenings } from './search-openings';
import { reasonPhrase } from './search-words';

/** At most this many models under "Related". */
const MOST_RELATED = 6;

@Component({
  selector: 'app-search-results',
  imports: [
    Icon,
    LargeMatch,
    MeaningResults,
    ModelTable,
    ModelTile,
    MovesFocusOn,
    Note,
    NothingFound,
    ProblemBlock,
    SampleMark,
    ShowMore,
  ],
  templateUrl: './search-results.html',
  host: { class: 'block', '(click)': 'onClick($event)' },
})
export class SearchResults {
  /** The title and what else stands above the chips is `app-search-heading`. */
  protected readonly answer = inject(SearchAnswer);

  protected readonly address = inject(LibraryAddress);

  protected readonly store = inject(LibraryStore);

  protected readonly viewport = inject(Viewport);

  protected readonly ai = inject(LibraryAi);

  private readonly openings = inject(SearchOpenings);

  protected readonly showsList = computed(
    () => this.address.view() === 'list' && !this.viewport.isPhone(),
  );

  private readonly related = computed(() => this.answer.models().slice(1, 1 + MOST_RELATED));

  protected readonly tiles = computed(() =>
    (this.answer.clearMatch() ? this.related() : this.answer.models()).map((model) => ({
      model,
      phrase: model.reasons[0] ? reasonPhrase(model.reasons[0]) : null,
    })),
  );

  protected showMore(): void {
    if (this.store.moreFailed()) {
      this.store.list.reload();
      return;
    }

    void this.address.showMore();
  }

  /** A model opened from the results is remembered with the words that led there. */
  protected onClick(event: Event): void {
    // The picture of a large match opens the model too, without being the link Back returns to.
    const link = (event.target as Element).closest('[data-model-link], [data-opens-model]');
    const modelId = link?.getAttribute('data-model-link') ?? link?.getAttribute('data-opens-model');

    if (modelId) {
      this.openings.opened(modelId, this.answer.text());
    }
  }
}
