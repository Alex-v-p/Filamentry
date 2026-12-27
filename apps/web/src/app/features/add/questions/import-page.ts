/** `/add/:importId`: the one open question of the file, or "Check and add" when there is none. */
import { Component, effect, inject, input, signal, untracked } from '@angular/core';

import { ImportsApi } from '../data/imports-api';
import type { ImportDetail } from '../data/import-types';
import { ReviewPage } from '../review/review-page';
import { QuestionPage } from './question-page';

type View = 'loading' | 'question' | 'review';

export function viewFor(detail: ImportDetail): View {
  const isClosed = detail.status === 'added' || detail.status === 'discarded';

  // For a new plate without its contents the server sends no question; only that page takes them.
  const lacksContents =
    detail.review?.problem_code === 'plate_contents_needed' && !!detail.draft.belongs_to?.model_id;
  const isAsked = !!detail.next_question || lacksContents;

  return !isClosed && detail.review && isAsked ? 'question' : 'review';
}

@Component({
  selector: 'app-import-page',
  imports: [QuestionPage, ReviewPage],
  host: { class: 'block' },
  template: `
    @switch (view()) {
      @case ('question') {
        <app-question-page
          [importId]="importId()"
          (checkAsNew)="view.set('review')"
          (closed)="view.set('review')"
        />
      }
      @case ('review') {
        <app-review-page [importId]="importId()" />
      }
      @default {
        <p class="s m">Loading</p>
      }
    }
  `,
})
export class ImportPage {
  /** From the address. */
  readonly importId = input.required<string>();

  private readonly api = inject(ImportsApi);

  /** Decided once per file, so the page doesn't change while it is being answered. */
  protected readonly view = signal<View>('loading');

  constructor() {
    effect((onCleanup) => {
      const importId = this.importId();
      const asked = untracked(() => this.api.detail(importId)).subscribe({
        next: (detail) => this.view.set(viewFor(detail)),
        // The review page says why it didn't load and offers to try again.
        error: () => this.view.set('review'),
      });

      this.view.set('loading');
      onCleanup(() => asked.unsubscribe());
    });
  }
}
