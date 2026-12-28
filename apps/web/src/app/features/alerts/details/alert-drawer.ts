/** The details of an alert without pictures (boards C18, C19, C33). */
import { Component, computed, effect, inject, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';

import { DemoState } from '../../../core/demo/demo-state';
import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { CoverageBar } from '../../../shared/coverage/coverage-bar';
import { LoadContent, LoadSkeleton, LoadState } from '../../../shared/ui/feedback';
import { Icon } from '../../../shared/ui/icon/icon';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOpener,
  SurfaceOther,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { AlertAction } from '../inbox/alert-action';
import { AlertActions } from '../data/alert-actions';
import { alertLinks } from '../data/alert-links';
import { keepAlertUnits, rowState } from '../text/alert-text';
import { factsOf } from '../text/alert-facts';
import { fullTime } from '../text/alert-time';
import { openAlertMenu } from './alert-menu';

export interface AlertDrawerData {
  id: string;
}

@Component({
  selector: 'app-alert-drawer',
  imports: [
    AlertAction,
    CoverageBar,
    DemoMark,
    Icon,
    LoadContent,
    LoadSkeleton,
    LoadState,
    RouterLink,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
  ],
  template: `
    <app-surface-frame [heading]="alert.data() ? keepUnits(alert.data()!.title) : null">
      <app-load-state
        variant="part"
        [resource]="alert"
        failedTitle="The details didn’t load"
        safeText="The alert itself stays in the list."
        what="Loading an alert"
      >
        <ng-template appLoadSkeleton>
          <div class="col g12" aria-hidden="true">
            <div class="skel h-6"></div>
            <div class="skel h-24"></div>
          </div>
        </ng-template>

        <ng-template appLoadContent>
          @if (alert.data(); as data) {
            <div class="col g16">
              <div class="row g8 wrap">
                @if (state(); as state) {
                  <span class="st pill" [class]="state.tone">
                    <app-icon [name]="state.icon" />
                    {{ state.words }}
                  </span>
                }

                <app-demo-mark [demo]="data.is_demo" />

                <span class="s m ml-auto">{{ startedAt() }}</span>
              </div>

              @if (data.text) {
                <p>{{ keepUnits(data.text) }}</p>
              }

              @if (facts().rows.length) {
                <dl class="col g8">
                  @for (fact of facts().rows; track $index) {
                    <div class="row sp g12 border-b border-line pb-2">
                      <dt class="m">{{ fact.name }}</dt>
                      <dd class="b r [overflow-wrap:anywhere]">{{ keepUnits(fact.value) }}</dd>
                    </div>
                  }
                </dl>
              }

              @if (data.earlier_alert; as earlier) {
                <p>
                  Earlier alert:
                  <a class="link" [routerLink]="links.review(earlier.id)">{{ earlier.title }}</a>
                </p>
              }

              @if (coverage.data(); as covered) {
                <app-coverage-bar [coverage]="covered" />
              }

              @for (note of facts().notes; track note) {
                <p class="s m">{{ note }}</p>
              }
            </div>
          }
        </ng-template>
      </app-load-state>

      @if (alert.data(); as data) {
        <app-alert-action surfaceMain primary [row]="data" />
      }

      @if (alert.data(); as data) {
        <span surfaceOther class="row g8">
          @if (data.is_new) {
            <button type="button" class="btn" (click)="markSeen()">Mark as seen</button>
          }

          <button
            type="button"
            class="btn quiet icon"
            aria-haspopup="menu"
            aria-label="More"
            (click)="openMenu($event)"
          >
            <app-icon name="more" />
          </button>
        </span>
      }
    </app-surface-frame>
  `,
})
export class AlertDrawer {
  private readonly demoState = inject(DemoState);

  protected readonly keepUnits = keepAlertUnits;

  protected readonly surface = injectSurface<AlertDrawerData>();

  private readonly api = inject(ApiClient);

  private readonly actions = inject(AlertActions);

  private readonly surfaces = inject(Surfaces);

  protected readonly links = alertLinks;

  protected readonly alert = createResource({
    params: () => this.surface.data.id,
    load: (id) => this.api.get('/api/v1/inbox/{alert_id}', { path: { alert_id: id } }),
  });

  /** The bar of the print, for the outages that left part of it unchecked. */
  protected readonly coverage = createResource({
    params: () => {
      const data = this.alert.data();

      return data?.has_coverage && data.category === 'camera_interrupted'
        ? (data.attempt_id ?? undefined)
        : undefined;
    },
    load: (attemptId) =>
      this.api.get('/api/v1/ai/detection/prints/{attempt_id}', {
        path: { attempt_id: attemptId },
      }),
  });

  protected readonly facts = computed(() => {
    const data = this.alert.data();

    return data ? factsOf(data) : { rows: [], notes: [] };
  });

  protected readonly state = computed(() => {
    const data = this.alert.data();

    return data ? rowState(data) : null;
  });

  protected readonly startedAt = computed(() => {
    const alert = this.alert.data();

    return alert ? fullTime(alert.started_at, alert.is_demo && this.demoState.usesFullDates()) : '';
  });

  constructor() {
    // An alert that changes while its drawer is open changes in place.
    effect(() => {
      if (this.actions.revision()) {
        untracked(() => this.alert.reload());
      }
    });
  }

  protected markSeen(): void {
    const data = this.alert.data();

    if (data) {
      this.actions.mark([data], true);
      this.surface.close();
    }
  }

  protected openMenu(event: Event): void {
    const data = this.alert.data();

    if (data) {
      openAlertMenu({
        alert: data,
        origin: event.currentTarget as HTMLElement,
        actions: this.actions,
        surfaces: this.surfaces,
        muted: () => this.surface.close(),
      });
    }
  }
}

export function openAlertDrawer(
  surfaces: SurfaceOpener,
  id: string,
  title: string,
  origin?: HTMLElement,
) {
  return surfaces.open<AlertDrawer, AlertDrawerData>(AlertDrawer, {
    kind: 'drawer',
    title,
    origin,
    data: { id },
    address: { details: id },
  });
}
