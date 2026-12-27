/** Which alerts you get (boards C20, C21 and C34). Turning a kind off asks for how long. */
import { Component, computed, effect, inject, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import { keepFresh } from '../../../core/data/freshness';
import { createResource } from '../../../core/data/resource';
import { Connection } from '../../../core/shell/connection';
import { LoadContent, LoadSkeleton, LoadState } from '../../../shared/ui/feedback';
import { Icon } from '../../../shared/ui/icon/icon';
import { Surfaces } from '../../../shared/ui/surface';
import { AlertActions } from '../data/alert-actions';
import { alertLinks } from '../data/alert-links';
import type { AlertKind, KindChoiceView } from '../data/alert-types';
import { openMuteDialog } from '../details/mute-dialog';
import { KIND_WORDS, mutedUntilWords } from '../text/alert-text';

/** What an alert of each kind says, as an example. */
const EXAMPLES: Record<AlertKind, string> = {
  possible_problem: 'Possible loose strands',
  printer_failure: 'A print failed at 51 %',
  needs_attention: 'Paused, look at the printer',
  temperature: 'Nozzle dropped 30 °C',
  camera: 'No camera picture',
  status: 'No printer status',
  hours: 'A print now ends outside your hours',
  filament: 'A spool is short for a plate',
  ended: 'A print finished',
  folders: 'A watched folder can’t be reached',
};

@Component({
  selector: 'app-kinds-page',
  imports: [Icon, LoadContent, LoadSkeleton, LoadState, RouterLink],
  host: { class: 'col g16' },
  template: `
    <h1 class="t1" tabindex="-1">Which alerts you get</h1>

    <p class="m">
      Alerts appear only here, in Filamentry. A muted kind is still written down in Activity.
    </p>

    <app-load-state
      [resource]="choices"
      failedTitle="Your choices didn’t load"
      safeText="All alerts keep arriving as you set them."
      what="Loading which alerts you get"
    >
      <ng-template appLoadSkeleton>
        <div class="col g12" aria-hidden="true">
          <div class="skel h-14"></div>
          <div class="skel h-14"></div>
          <div class="skel h-14"></div>
        </div>
      </ng-template>

      <ng-template appLoadContent>
        <ul class="panel">
          @for (row of rows(); track row.choice.kind) {
            <li
              class="border-line flex flex-wrap items-center gap-x-6 gap-y-2 border-b p-4 last:border-b-0"
            >
              <span class="min-w-48 flex-1">
                <span class="b block" [id]="'kind-' + row.choice.kind">{{ row.name }}</span>

                <span class="s m block">{{ row.example }}</span>

                @if (row.unavailable) {
                  <span class="s m block">
                    {{ row.unavailable }}

                    @if (links.detection) {
                      <a class="link" [routerLink]="links.detection">Detection settings</a>
                    }
                  </span>
                }
              </span>

              <span class="s">{{ row.now }}</span>

              <button
                type="button"
                class="switch"
                role="switch"
                [attr.aria-checked]="row.isOn"
                [attr.aria-labelledby]="'kind-' + row.choice.kind"
                [attr.aria-disabled]="offline() || row.unavailable ? true : null"
                (click)="toggle(row.choice, row.isOn, !!row.unavailable, $event)"
              ></button>
            </li>
          }
        </ul>
      </ng-template>
    </app-load-state>

    <a class="link self-start" [routerLink]="links.inbox">
      <app-icon name="left" />
      Alerts
    </a>
  `,
})
export class KindsPage {
  private readonly api = inject(ApiClient);

  private readonly actions = inject(AlertActions);

  private readonly surfaces = inject(Surfaces);

  private readonly connection = inject(Connection);

  protected readonly links = alertLinks;

  protected readonly offline = computed(() => this.connection.isOffline());

  protected readonly choices = createResource({
    params: () => true,
    load: () => this.api.get('/api/v1/alerts/kinds'),
  });

  /** Says whether detection is on; without it the switches still work. */
  private readonly watched = createResource({
    params: () => true,
    load: () => this.api.get('/api/v1/inbox/watched'),
  });

  protected readonly rows = computed(() => {
    const detectionIsOff = this.watched.data()?.detection.is_on === false;

    return (this.choices.data()?.items ?? []).map((choice) => {
      const unavailable =
        choice.kind === 'possible_problem' && detectionIsOff && !choice.muted
          ? 'Needs camera detection, which is off'
          : null;

      return {
        choice,
        name: KIND_WORDS[choice.kind].name,
        example: EXAMPLES[choice.kind],
        unavailable,
        isOn: !choice.muted,
        now: choice.muted
          ? `Muted ${mutedUntilWords({ until: choice.muted_until, until_attempt_id: choice.until_attempt_id })}`
          : unavailable
            ? ''
            : 'You get these',
      };
    });
  });

  constructor() {
    keepFresh(this.choices);

    effect(() => {
      if (this.actions.revision()) {
        untracked(() => this.choices.reload());
      }
    });
  }

  protected toggle(
    choice: KindChoiceView,
    isOn: boolean,
    isUnavailable: boolean,
    event: Event,
  ): void {
    if (this.offline() || isUnavailable) {
      return;
    }

    if (isOn) {
      void openMuteDialog(this.surfaces, choice.kind, event.currentTarget as HTMLElement);
    } else {
      this.actions.unmute(choice, KIND_WORDS[choice.kind].name);
    }
  }
}
