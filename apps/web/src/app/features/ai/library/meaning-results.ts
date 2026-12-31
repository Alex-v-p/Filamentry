import { Component, computed, inject } from '@angular/core';
import { RouterLink } from '@angular/router';

import type { components } from '../../../core/api/generated/api';
import { SampleMark } from '../../../shared/ui/numbers/sample-mark';
import { MovesFocusOn } from '../../../shared/ui/surface';
import { libraryLinks } from '../../library/data/library-links';
import { SearchAnswer } from '../../library/search/search-answer';
import { MeaningSwitch } from './meaning-switch';

const FIELDS: Record<components['schemas']['MeaningField'], string> = {
  name: 'the name',
  other_name: 'another name',
  tag: 'a tag',
  note: 'a note',
  part_name: 'a part name',
};

@Component({
  selector: 'app-meaning-results',
  imports: [MeaningSwitch, MovesFocusOn, RouterLink, SampleMark],
  host: { class: 'block' },
  templateUrl: './meaning-results.html',
})
export class MeaningResults {
  private readonly search = inject(SearchAnswer);

  protected readonly meaning = this.search.meaning;

  protected readonly links = libraryLinks;

  protected readonly fields = FIELDS;

  protected readonly items = computed(() => {
    const models = new Set(this.search.models().map((model) => model.id));

    return (
      this.meaning.result()?.items.filter((item) => {
        return item.reason?.word && item.reason.text && !models.has(item.model_id);
      }) ?? []
    );
  });

  protected readonly largeFirst = computed(() => {
    const result = this.meaning.result();

    return (
      this.search.total() === 0 &&
      !!result?.is_first_clearly_closest &&
      result.items[0]?.model_id === this.items()[0]?.model_id
    );
  });

  protected readonly announcement = computed(() => {
    const count = this.items().length;

    return count ? `${count} more ${count === 1 ? 'model' : 'models'} close in meaning` : '';
  });
}
