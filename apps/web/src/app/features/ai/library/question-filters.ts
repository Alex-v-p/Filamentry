import { Component, computed, effect, inject, input, untracked } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { withAnswerLimit } from '../../../core/saves/answer-limit';
import { Connection } from '../../../core/shell/connection';
import { ShellSearch } from '../../../core/shell/shell-search';
import { SampleMark } from '../../../shared/ui/numbers/sample-mark';
import { MovesFocusOn } from '../../../shared/ui/surface';
import { LibraryAddress } from '../../library/data/library-address';
import type { AppliedFilter } from '../../library/filters/applied-filters';
import { FILTERS } from '../../library/filters/filter-catalogue';
import { OpenFilters } from '../../library/filters/open-filters';

@Component({
  selector: 'app-question-filters',
  imports: [MovesFocusOn, SampleMark],
  host: { class: 'block' },
  template: `
    @if (run(); as answer) {
      <div class="col g8 mb-4 [overflow-wrap:anywhere]">
        <div class="row g8 wrap">
          <h2 class="t2">Filters from your question</h2>

          @if (answer.sample) {
            <app-sample-mark />
          }
        </div>

        <p>“{{ answer.question }}”</p>

        @for (choice of interpretations(); track $index) {
          <p class="s m">I read “{{ choice.word }}” as {{ choice.values }}.</p>
        }

        @for (word of answer.filters?.unused_words ?? []; track $index) {
          <div class="row g8 wrap">
            <p class="s m">“{{ word }}” didn’t become a filter.</p>

            <button
              type="button"
              class="btn sm"
              appMovesFocusOn="[data-page-title]"
              (click)="searchFor(word)"
            >
              Search for “{{ word }}” too
            </button>
          </div>
        }

        <button
          #add
          type="button"
          class="btn sm self-start"
          (click)="openFilters.all(address, add)"
        >
          Add filter
        </button>
      </div>
    }
  `,
})
export class QuestionFilters {
  readonly applied = input.required<readonly AppliedFilter[]>();

  protected readonly address = inject(LibraryAddress);

  protected readonly openFilters = inject(OpenFilters);

  private readonly route = inject(ActivatedRoute);

  private readonly api = inject(ApiClient);

  private readonly connection = inject(Connection);

  private readonly params = toSignal(this.route.queryParamMap, {
    initialValue: this.route.snapshot.queryParamMap,
  });

  private readonly runId = computed(() => this.params().get('question'));

  private readonly lookup = createResource({
    params: () => (this.connection.isOffline() ? undefined : (this.runId() ?? undefined)),
    load: (run_id) =>
      withAnswerLimit(this.api.get('/api/v1/ai/questions/{run_id}', { path: { run_id } })),
  });

  protected readonly run = computed(() => {
    const run = this.lookup.data();

    return run && run.run_id === this.runId() && run.question && run.filters ? run : null;
  });

  protected readonly interpretations = computed(() =>
    (this.run()?.filters?.taken_for ?? []).flatMap(({ word, filter }) => {
      const definition = FILTERS.find((one) =>
        one.addressNames.some((name) => name === filter.name),
      );
      const match = this.applied().find((one) => one.id === (definition?.id ?? filter.name));

      return match ? [{ word, values: match.values.join(', ') }] : [];
    }),
  );

  constructor() {
    const search = inject(ShellSearch);

    effect(() => {
      const question = this.run()?.question;

      if (question && !untracked(search.text)) {
        search.setText(question);
      }
    });
  }

  protected searchFor(word: string): void {
    const words = [this.address.filters().q.trim(), word].filter(Boolean).join(' ');

    void this.address.set({ q: words });
  }
}
