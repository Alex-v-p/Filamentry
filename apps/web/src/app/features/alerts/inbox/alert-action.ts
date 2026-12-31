import { Component, booleanAttribute, computed, inject, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { PrintForms } from '../../printer/prints/print-forms';
import { AlertActions } from '../data/alert-actions';
import { followOf } from '../data/alert-follow';
import type { InboxRow } from '../data/alert-types';
import { actionWords } from '../text/alert-text';

/** The one button of an alert, in a row, the large block and the drawer. */
@Component({
  selector: 'app-alert-action',
  imports: [RouterLink],
  // Above the link that covers the whole row.
  host: { class: 'relative z-10 inline-flex empty:hidden' },
  template: `
    @if (follow(); as follow) {
      @if (follow.use === 'link') {
        <a
          class="btn"
          [class.pri]="primary()"
          [class.sm]="!primary()"
          [routerLink]="follow.path"
          [queryParams]="follow.query"
        >
          {{ words() }}
        </a>
      } @else {
        <button
          type="button"
          class="btn"
          [class.pri]="primary()"
          [class.sm]="!primary()"
          (click)="openForm(follow.printId, $event)"
        >
          {{ words() }}
        </button>
      }
    }
  `,
})
export class AlertAction {
  private readonly forms = inject(PrintForms);

  private readonly actions = inject(AlertActions);

  readonly row = input.required<InboxRow>();

  readonly primary = input(false, { transform: booleanAttribute });

  /** Instead of the usual words, such as "Look at the pictures". */
  readonly label = input<string>();

  protected readonly follow = computed(() => followOf(this.row()));

  protected readonly words = computed(() => this.label() ?? actionWords(this.row()));

  protected async openForm(printId: string, event: Event): Promise<void> {
    await this.forms.open({ use: 'confirm', printId }, event.currentTarget as HTMLElement);

    this.actions.changed();
  }
}
