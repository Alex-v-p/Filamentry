import { Component, computed, inject, output } from '@angular/core';
import { RouterLink } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import { keepFresh } from '../../../core/data/freshness';
import { createResource } from '../../../core/data/resource';
import { formatTime } from '../../../core/format/instant';
import { QuickPrintActions } from '../../../shared/prints/result-form/quick-print-actions';
import { SavedMessages } from '../../../shared/prints/result-form/saved-messages';
import { printName } from '../../../shared/prints/result-form/words';
import { printerLinks } from '../printer-links';

@Component({
  selector: 'app-manual-prints',
  imports: [QuickPrintActions, RouterLink],
  host: { class: 'col g12 empty:hidden' },
  template: `
    @for (print of manual(); track print.id) {
      <section class="panel col g8 p-5">
        <h2 class="t2">
          <a class="link" [routerLink]="links.print(print.id)">{{ name(print) }}</a>
        </h2>
        <p>{{ print.started_at ? 'Printing since ' + time(print.started_at) : 'Printing' }}</p>
        <app-quick-print-actions
          [input]="{ use: 'confirm', printId: print.id, version: print.version }"
          (changed)="refresh()"
        />
        @if (messages.lastSaved(); as last) {
          @if (last.id === print.id && last.undo_id && last.version === print.version) {
            <button
              type="button"
              class="btn min-h-11"
              (click)="messages.undo(name(print), last.undo_id)"
            >
              Undo
            </button>
          }
        }
      </section>
    }
  `,
})
export class ManualPrints {
  readonly changed = output<void>();

  private readonly api = inject(ApiClient);
  protected readonly messages = inject(SavedMessages);
  protected readonly links = printerLinks;
  protected readonly name = printName;
  protected readonly time = formatTime;

  private readonly running = createResource({
    params: () => ({ revision: this.messages.revision(), last: this.messages.lastSaved()?.id }),
    load: () => this.api.get('/api/v1/printer/attempts', { query: { state: 'running' } }),
  });

  protected readonly manual = computed(
    () => this.running.data()?.items.filter((one) => one.origin === 'manual') ?? [],
  );

  constructor() {
    keepFresh(this.running, { everyMs: null });
  }

  protected refresh(): void {
    this.running.reload();
    this.changed.emit();
  }
}
