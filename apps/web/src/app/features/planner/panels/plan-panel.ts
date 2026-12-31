import { Component, computed, input, output } from '@angular/core';
import { RouterLink } from '@angular/router';

import { OFFLINE_REASON_ID } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import type { PanelView } from '../data/page-types';
import { plateLabel } from '../data/timeline-data';
import { type PanelCommand, panelButtons } from './panel-buttons';

/** The panel above the headline. The server chose it and wrote its sentences. */
@Component({
  selector: 'app-plan-panel',
  imports: [Button, RouterLink],
  host: { class: 'panel col g8 p-5' },
  template: `
    <h2 class="t3">{{ panel().title }}</h2>

    @for (sentence of panel().sentences; track $index) {
      <p>{{ sentence }}</p>
    }

    @if (showsPlates()) {
      <ul class="s">
        @for (plate of panel().plates; track plate.run_id) {
          <li>{{ label(plate) }}</li>
        }
      </ul>

      <p class="s m">Start and end: Unknown</p>
    }

    @if (buttons().length) {
      <div class="row wrap g8 mt-1">
        @for (button of buttons(); track button.text) {
          @if (button.link && !offline()) {
            <a
              class="btn"
              [class.pri]="button.primary"
              [routerLink]="button.link"
              [queryParams]="button.query ?? null"
            >
              {{ button.text }}
            </a>
          } @else {
            <button
              appButton
              [kind]="button.primary ? 'primary' : 'normal'"
              [unavailable]="offline()"
              [reasonId]="offline() ? offlineReason : null"
              (click)="!offline() && button.command && asked.emit(button.command)"
            >
              {{ button.text }}
            </button>
          }
        }
      </div>
    }
  `,
})
export class PlanPanel {
  readonly panel = input.required<PanelView>();

  readonly offline = input(false);

  readonly asked = output<PanelCommand>();

  protected readonly offlineReason = OFFLINE_REASON_ID;

  protected readonly buttons = computed(() => panelButtons(this.panel()));

  /** The order of what comes, when nobody knows the times. */
  protected readonly showsPlates = computed(() => this.panel().code === 'end_unknown');

  protected label = plateLabel;
}
