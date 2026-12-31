import { Injectable, computed, inject, signal } from '@angular/core';
import { EMPTY, catchError, defaultIfEmpty, expand, filter, map, of, take } from 'rxjs';

import { AiState } from '../../../core/ai/ai-state';
import { Ask } from '../../../core/ai/ask';
import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { withAnswerLimit } from '../../../core/saves/answer-limit';
import type { SearchRow } from '../../../core/shell/search-suggestions';

const RECENT_AT_ONCE = 24;

// The API’s model_text argument is shorter than the question field.
const MAX_MODEL_NAME = 100;

@Injectable({ providedIn: 'root' })
export class LibraryAi {
  private readonly ai = inject(AiState);

  private readonly ask = inject(Ask);

  private readonly api = inject(ApiClient);

  private readonly exampleOpening = signal(0);

  readonly answers = this.ai.answers;

  readonly sample = this.ai.sample;

  private readonly recentModel = createResource({
    params: () => this.examplesFor(),
    load: () =>
      withAnswerLimit(
        this.recentPage(0).pipe(
          expand((page) => {
            const next = page.offset + page.items.length;

            return this.withRevisions(page) || !page.items.length || next >= page.total
              ? EMPTY
              : this.recentPage(next);
          }),
          map((page) => this.withRevisions(page)),
          filter((model) => !!model),
          take(1),
          defaultIfEmpty(null),
        ),
      ).pipe(catchError(() => of(null))),
    keepPrevious: true,
  });

  private readonly lastPrint = createResource({
    params: () => this.examplesFor(),
    load: () =>
      withAnswerLimit(
        this.api.get('/api/v1/printer/prints', {
          query: {
            order: 'newest',
            result: ['good', 'partly_good', 'failed', 'cancelled', 'unknown'],
            limit: 1,
          },
        }),
      ).pipe(
        map(({ items }) => items[0] ?? null),
        catchError(() => of(null)),
      ),
    keepPrevious: true,
  });

  readonly examples = computed(() => {
    if (!this.answers()) {
      return [];
    }

    const sample = this.sample();
    const model = this.recentModel.data();
    const print = this.lastPrint.data();
    const spools = !sample || print?.is_demo ? print?.spools : undefined;
    const filament = spools?.length === 1 ? spools[0] : null;
    const revision =
      model &&
      (!sample || model.is_demo) &&
      [...model.name].length <= MAX_MODEL_NAME &&
      `Which revision of ${model.name} fits?`;
    const grams =
      filament?.colour_name &&
      `What can I print with less than 50 g of ${filament.colour_name} ${filament.material}?`;

    const questions = [
      revision && this.fitsField(revision) ? revision : 'What did I print last?',
      grams && this.fitsField(grams) ? grams : 'What can I print with less than 50 g?',
      'Why can’t I fit this job?',
    ];

    return questions.map((question, index) => this.row(`ask-example-${index}`, question, question));
  });

  readExamples(): void {
    this.exampleOpening.update((opening) => opening + 1);
  }

  about(words: string): SearchRow[] {
    return this.canAsk(words) ? [this.row('ask-about', `Ask AI about “${words}”`, words)] : [];
  }

  canAsk(words: string): boolean {
    return this.answers() && this.fitsField(words);
  }

  open(words: string): void {
    this.ask.open(words);
  }

  private fitsField(words: string): boolean {
    return words.length > 0 && [...words].length <= 200;
  }

  private examplesFor(): number | undefined {
    return this.answers() ? this.exampleOpening() || undefined : undefined;
  }

  private recentPage(offset: number) {
    return this.api.get('/api/v1/catalogue/models', {
      query: { recent_only: true, sort: 'recent', offset, limit: RECENT_AT_ONCE },
    });
  }

  private withRevisions(page: components['schemas']['CatalogueList']) {
    return page.items.find(
      (model) =>
        model.last_opened_at &&
        (model.revisions_with_file ?? 0) >= 2 &&
        (!this.sample() || model.is_demo),
    );
  }

  private row(id: string, label: string, words: string): SearchRow {
    return {
      id,
      label: { text: label, ranges: [] },
      icon: 'ai',
      isSample: this.sample(),
      run: () => this.open(words),
    };
  }
}
