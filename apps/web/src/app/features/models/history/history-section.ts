/** "Print history" on the model page: the five newest prints and a way to the rest. */
import { Component, computed, inject } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Connection } from '../../../core/shell/connection';
import { PrintResultForms } from '../../../shared/prints/result-form/print-result-forms';
import { Button } from '../../../shared/ui/button/button';
import { modelLinks } from '../data/model-links';
import { ModelStore } from '../data/model-store';
import { HistoryList } from './history-list';
import { NEWEST_ON_MODEL_PAGE, historyRows, totals, totalsText } from './history-values';

@Component({
  selector: 'app-history-section',
  imports: [Button, HistoryList, RouterLink],
  template: `
    <section aria-labelledby="history-title">
      <h2 id="history-title" class="t3 mb-2">Print history</h2>

      @if (store.detail.data()) {
        @if (rows().length === 0) {
          <p class="m">Not printed yet.</p>
        } @else {
          <p class="s m">{{ summary() }}</p>

          <app-history-list [modelId]="store.modelId()!" [rows]="newest()" />
        }

        <div class="row g12 mt-2 wrap">
          @if (rows().length) {
            <a class="link" [routerLink]="historyLink()">
              {{ confirmed() > 5 ? 'See all ' + confirmed() : 'See all' }}
            </a>
          }

          <button
            appButton
            small
            [unavailable]="connection.isOffline()"
            (click)="log($event.currentTarget)"
          >
            Log a print
          </button>
        </div>
      } @else if (store.detail.problem()) {
        <p class="m" role="alert">The print history didn’t load.</p>

        <button appButton small (click)="store.detail.reload()">Try again</button>
      } @else {
        <div class="skel h-24 w-full" role="status" aria-label="Loading"></div>
      }
    </section>
  `,
})
export class HistorySection {
  protected readonly store = inject(ModelStore);

  protected readonly connection = inject(Connection);

  private readonly results = inject(PrintResultForms);

  protected readonly rows = computed(() => {
    const detail = this.store.detail.data();

    return detail ? historyRows(detail) : [];
  });

  protected readonly newest = computed(() => this.rows().slice(0, NEWEST_ON_MODEL_PAGE));

  protected readonly confirmed = computed(() => totals(this.rows()).confirmed);

  protected readonly summary = computed(() => totalsText(totals(this.rows())));

  protected readonly historyLink = computed(() => modelLinks.prints(this.store.modelId()!));

  protected async log(origin: EventTarget | null): Promise<void> {
    await this.results.open(
      { use: 'log', about: { modelId: this.store.modelId()! } },
      origin as HTMLElement,
    );
    this.store.reload();
  }
}
