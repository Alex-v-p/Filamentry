/** The review of a possible problem: its pictures and the owner's answer (C3, C8, C15, C17). */
import { Component, computed, effect, inject, input, linkedSignal, untracked } from '@angular/core';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';

import { DemoState } from '../../../core/demo/demo-state';
import { ApiClient } from '../../../core/api/api-client';
import { keepFresh } from '../../../core/data/freshness';
import { createResource } from '../../../core/data/resource';
import { formatTime } from '../../../core/format/instant';
import { Connection } from '../../../core/shell/connection';
import { CoverageBar } from '../../../shared/coverage/coverage-bar';
import { viewPictures } from '../../../shared/pictures/picture-viewer';
import { EmptyState, LoadContent, LoadSkeleton, LoadState } from '../../../shared/ui/feedback';
import { Icon } from '../../../shared/ui/icon/icon';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { Surfaces } from '../../../shared/ui/surface';
import { SurfaceHistory, untilRouterAnswered } from '../../../shared/ui/surface/surface-history';
import { AlertActions } from '../data/alert-actions';
import { DEMO_PICTURES_REASON, TrialAdd } from '../detection/trial-add';
import { alertLinks } from '../data/alert-links';
import type { InboxDetail } from '../data/alert-types';
import { openAlertMenu } from '../details/alert-menu';
import { AlertAction } from '../inbox/alert-action';
import { pictureUrl } from '../inbox/alert-row';
import { keepAlertUnits } from '../text/alert-text';
import { fullTime } from '../text/alert-time';
import {
  Answer,
  answerOf,
  endedAction,
  foundBy,
  isPrintRunning,
  keptWords,
  looksFineText,
  printerReport,
  resultLine,
  seenItTooText,
} from './review-words';

function shownPictures(alert: InboxDetail) {
  return alert.pictures.map((picture) => ({
    id: picture.id,
    url: picture.gone_at ? null : pictureUrl(picture.id),
    takenAt: picture.taken_at,
    note: picture.is_after_alert
      ? 'Picture after the alert'
      : picture.score === null
        ? null
        : `Detector score ${picture.score.toFixed(2)}`,
  }));
}

@Component({
  selector: 'app-review-page',
  imports: [
    AlertAction,
    CoverageBar,
    DemoMark,
    EmptyState,
    Icon,
    LoadContent,
    LoadSkeleton,
    LoadState,
    RouterLink,
  ],
  host: { class: 'col g16' },
  template: `
    <a class="link self-start max-md:hidden" [routerLink]="links.inbox">Alerts</a>

    @if (isGone()) {
      <app-empty-state
        heading="This alert isn’t here any more"
        text="It may have gone with its print or printer."
      >
        <a class="btn sm" [routerLink]="links.inbox">Go to alerts</a>
      </app-empty-state>
    }

    <app-load-state
      [class.hidden]="isGone()"
      [resource]="alert"
      failedTitle="The alert didn’t load"
      safeText="It stays in your alerts."
      what="Loading an alert"
    >
      <ng-template appLoadSkeleton>
        <div class="col g12" aria-hidden="true">
          <div class="skel h-8 w-1/2"></div>
          <div class="skel h-90"></div>
        </div>
      </ng-template>

      <ng-template appLoadContent>
        @if (alert.data(); as data) {
          <div class="col g24">
            <div class="row g12 wrap">
              <div class="grow">
                <h1 class="t1 [overflow-wrap:anywhere]" tabindex="-1">
                  {{ keepUnits(data.title) }}
                </h1>

                <p class="m">{{ keepUnits(data.text) }}</p>

                <p class="s m row g8 wrap">
                  <span>{{ startedAt() }}</span>

                  <app-demo-mark [demo]="data.is_demo" />
                </p>
              </div>

              @if (isRunning()) {
                <a class="btn" [class.pri]="shown().length === 1" [routerLink]="links.printer">
                  See the live camera
                </a>
              } @else if (ended(); as row) {
                <app-alert-action primary [row]="row" />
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
            </div>

            @if (shown().length) {
              <div class="flex flex-wrap gap-4">
                @if (waitsForNext()) {
                  <p
                    class="tile order-last grid h-90 min-w-64 flex-1 place-items-center p-4 max-sm:h-48"
                  >
                    Next picture in up to 30 s
                  </p>
                }

                @for (picture of shown(); track picture.id) {
                  <figure class="col g4 min-w-64 flex-1">
                    @if (picture.url; as url) {
                      <button
                        type="button"
                        class="tile block h-90 overflow-hidden max-sm:h-48"
                        [attr.aria-label]="'Picture at ' + picture.time + ', show large'"
                        (click)="view(picture.id, $event)"
                      >
                        <img class="h-full w-full object-contain" alt="" [src]="url" />
                      </button>
                    } @else {
                      <p class="tile grid h-48 place-items-center p-4">The picture was deleted.</p>
                    }

                    <figcaption class="s m">
                      {{ picture.time }}

                      @if (picture.note) {
                        · {{ picture.note }}
                      }
                    </figcaption>
                  </figure>
                }
              </div>

              @if (seenSpan(); as span) {
                <p class="s m">{{ span }}</p>
              }

              @if (hasScore()) {
                <p class="s m">
                  The score says how strongly the detector reacted. It isn’t the chance that the
                  print failed.
                </p>
              }
            } @else {
              <p class="m">There are no pictures of this alert.</p>
            }

            @if (hasKeptPictures()) {
              <div class="col g4 items-start">
                <button
                  type="button"
                  class="btn sm"
                  [attr.aria-disabled]="offline() || data.is_demo || null"
                  [attr.aria-describedby]="data.is_demo ? 'demo-pictures' : null"
                  (click)="addToTrial(data.is_demo)"
                >
                  <app-icon name="plus" />
                  Add the pictures to my trial
                </button>

                @if (data.is_demo) {
                  <p class="s m" id="demo-pictures">{{ demoReason }}</p>
                }
              </div>
            }

            <section class="col g8">
              <h2 class="t3">What do you see?</h2>

              @if (isUnansweredWithoutPictures()) {
                <p class="b">Not answered</p>

                <p class="s m">The times are kept.</p>
              }

              @if (answer() && !changing()) {
                <p class="b" role="status">
                  {{ answer() === 'confirmed' ? 'You saw it too' : 'You said it looks fine' }}
                </p>

                <button
                  type="button"
                  class="btn sm self-start"
                  [attr.aria-disabled]="blocked() || null"
                  (click)="changing.set(true)"
                >
                  Change my answer
                </button>
              } @else {
                <div class="grid grid-cols-2 gap-4">
                  <div class="col g8">
                    <button
                      type="button"
                      class="btn w-full"
                      [attr.aria-disabled]="blocked() || null"
                      (click)="say('confirmed')"
                    >
                      I saw it too
                    </button>

                    <p class="s m">{{ seenText() }}</p>
                  </div>

                  <div class="col g8">
                    <button
                      type="button"
                      class="btn w-full"
                      [class.pri]="shown().length === 1"
                      [attr.aria-disabled]="blocked() || null"
                      (click)="say('dismissed')"
                    >
                      Looks fine
                    </button>

                    <p class="s m">{{ fineText() }}</p>
                  </div>
                </div>
              }
            </section>

            <section class="panel col g8 p-4">
              <h2 class="t3">What your answer doesn’t change</h2>

              <p class="b">
                Your answer doesn’t stop or continue the print. Use the printer itself for that.
              </p>

              <p class="s m">{{ resultText() }}</p>

              <p class="s m">
                Your answer takes no filament off a spool, and your plan stays as it is.
              </p>
            </section>

            <section class="col g8">
              <h2 class="t3">What is known</h2>

              <dl class="col g8">
                @for (fact of facts(); track fact.name) {
                  <div class="row sp g12 border-b border-line pb-2">
                    <dt class="m">{{ fact.name }}</dt>
                    <dd class="b r [overflow-wrap:anywhere]">{{ keepUnits(fact.value) }}</dd>
                  </div>
                }
              </dl>

              @if (coverage.data(); as covered) {
                <app-coverage-bar [coverage]="covered" />
              }
            </section>
          </div>
        }
      </ng-template>
    </app-load-state>
  `,
})
export class ReviewPage {
  private readonly demoState = inject(DemoState);

  protected readonly keepUnits = keepAlertUnits;

  private readonly api = inject(ApiClient);

  private readonly actions = inject(AlertActions);

  private readonly surfaces = inject(Surfaces);

  private readonly router = inject(Router);

  private readonly connection = inject(Connection);

  private readonly trial = inject(TrialAdd);

  private readonly route = inject(ActivatedRoute);

  /** The alert, from the address. */
  readonly id = input.required<string>();

  /** The picture that is open large, from `?picture=`. */
  readonly picture = input<string>();

  protected readonly links = alertLinks;

  protected readonly demoReason = DEMO_PICTURES_REASON;

  private readonly surfaceHistory = inject(SurfaceHistory);

  private isViewing = false;

  /** The newest picture asked for, so that quick paging can't end on an earlier one. */
  private pictureInView: string | null = null;

  protected readonly offline = computed(() => this.connection.isOffline());

  protected readonly alert = createResource({
    params: () => this.id(),
    load: (id) => this.api.get('/api/v1/inbox/{alert_id}', { path: { alert_id: id } }),
  });

  /** C17.12: an old link or bookmark. */
  protected readonly isGone = computed(() => this.alert.problem()?.status === 404);

  protected readonly coverage = createResource({
    params: () => {
      const data = this.alert.data();

      return data?.has_coverage ? (data.attempt_id ?? undefined) : undefined;
    },
    load: (attemptId) =>
      this.api.get('/api/v1/ai/detection/prints/{attempt_id}', {
        path: { attempt_id: attemptId },
      }),
  });

  protected readonly shown = computed(() => {
    const data = this.alert.data();

    if (!data) {
      return [];
    }

    const all = shownPictures(data).map((one) => ({ ...one, time: formatTime(one.takenAt) }));

    // The first that raised it and the newest one.
    return all.length > 2 ? [all[0], all[all.length - 1]] : all;
  });

  protected readonly hasKeptPictures = computed(
    () => this.alert.data()?.pictures.some((picture) => picture.gone_at === null) === true,
  );

  /** C15: a single picture of a print that still runs has the next one beside it. */
  protected readonly waitsForNext = computed(
    () => this.alert.data()?.pictures.length === 1 && this.isRunning() && this.hasKeptPictures(),
  );

  protected readonly seenSpan = computed(() => {
    const data = this.alert.data();

    if (!data || data.pictures.length <= 2) {
      return null;
    }

    const from = formatTime(data.pictures[0].taken_at);
    const until = formatTime(data.pictures.at(-1)!.taken_at);

    return `Seen in ${data.seen_in} pictures, from ${from} to ${until}`;
  });

  /** C17.19: the pictures are gone and nobody ever answered. */
  protected readonly isUnansweredWithoutPictures = computed(() => {
    const pictures = this.alert.data()?.pictures ?? [];

    return this.answer() === null && pictures.length > 0 && !this.hasKeptPictures();
  });

  protected readonly hasScore = computed(
    () => this.alert.data()?.pictures.some((picture) => picture.score !== null) === true,
  );

  protected readonly answer = computed(() => {
    const data = this.alert.data();

    return data ? answerOf(data) : null;
  });

  /** "Change my answer" shows the buttons again; the old answer stays until another is chosen. */
  protected readonly changing = linkedSignal({ source: () => this.id(), computation: () => false });

  protected readonly blocked = computed(
    () => this.offline() || this.actions.isAnswering(this.id()),
  );

  protected readonly resultText = computed(() => resultLine(this.alert.data()!));

  protected readonly isRunning = computed(() => {
    const data = this.alert.data();

    return data ? isPrintRunning(data) : false;
  });

  /** The alert with the button of its ended print; null when there is none. */
  protected readonly ended = computed(() => {
    const data = this.alert.data();
    const action = data ? endedAction(data) : null;

    return data && action ? { ...data, action } : null;
  });

  protected readonly seenText = computed(() => seenItTooText(this.alert.data()!));

  protected readonly fineText = computed(() => looksFineText(this.alert.data()!));

  protected readonly startedAt = computed(() => {
    const alert = this.alert.data();

    return alert ? fullTime(alert.started_at, alert.is_demo && this.demoState.usesFullDates()) : '';
  });

  protected readonly facts = computed(() => {
    const data = this.alert.data()!;
    const print = data.subjects.find((subject) => subject.kind === 'attempt')?.name;
    const found = foundBy(data.found_by);
    const rows = [{ name: 'Printer reports', value: printerReport(data) }];

    if (print) {
      rows.push({ name: 'Print', value: print });
    }

    if (data.result_noted) {
      rows.push({ name: 'Result', value: `You noted this print as ${data.result_noted}` });
    }

    rows.push({
      name: 'Seen',
      value: data.seen_in === 1 ? 'In one picture' : `In ${data.seen_in} pictures`,
    });

    if (found) {
      rows.push({ name: 'Found by', value: found });
    }

    if (data.pictures.some((picture) => picture.gone_at === null)) {
      rows.push({ name: 'Pictures kept', value: keptWords(data) });
    }

    return rows;
  });

  constructor() {
    keepFresh(this.alert);

    effect(() => {
      if (this.actions.revision()) {
        untracked(() => this.alert.reload());
      }
    });

    // The large picture stands in the address, so that a link opens it (D7 "Screens").
    effect(() => {
      const data = this.alert.data();
      const wanted = this.picture();

      if (data && wanted && data.pictures.some((picture) => picture.id === wanted)) {
        untracked(() => void this.showLarge(data, wanted));
      }
    });

    // An alert without pictures has its drawer on the inbox instead.
    effect(() => {
      const data = this.alert.data();

      if (data && data.category !== 'visual_failure' && data.pictures.length === 0) {
        void this.router.navigate([this.links.inbox], {
          queryParams: { details: data.id },
          replaceUrl: true,
        });
      }
    });
  }

  protected say(value: Answer | null): void {
    if (this.blocked()) {
      return;
    }

    this.actions.answer(this.id(), value, this.answer(), () => {
      this.changing.set(false);
      this.alert.reload();
    });
  }

  protected view(pictureId: string, event: Event): void {
    const data = this.alert.data();

    if (data) {
      void this.showLarge(data, pictureId, event.currentTarget as HTMLElement);
    }
  }

  protected addToTrial(isDemo: boolean): void {
    if (!isDemo && !this.offline()) {
      this.trial.add({ alertId: this.id() }, () => this.alert.reload());
    }
  }

  private async showLarge(data: InboxDetail, startAt: string, origin?: HTMLElement): Promise<void> {
    if (this.isViewing) {
      return;
    }

    this.isViewing = true;

    const closed = viewPictures(
      this.surfaces,
      {
        pictures: shownPictures(data),
        startAt,
        shown: (id) => void this.setPictureInAddress(id),
      },
      origin,
    );

    // After opening, so that the surface belongs to this page and not to the navigation.
    void this.setPictureInAddress(startAt);
    await closed;

    // The step back from the closed viewer goes first: answered later, it would undo the change.
    await this.surfaceHistory.settled();
    await untilRouterAnswered();

    // Until the address is clear, its picture would open the viewer again.
    await this.setPictureInAddress(null);
    this.isViewing = false;
  }

  private async setPictureInAddress(picture: string | null): Promise<void> {
    this.pictureInView = picture;

    // On the page's own entry: replacing the sheet's entry would leave one behind per picture.
    await this.surfaceHistory.onPageEntry(() =>
      this.router.navigate([], {
        relativeTo: this.route,
        queryParams: { picture: this.pictureInView },
        queryParamsHandling: 'merge',
        replaceUrl: true,
      }),
    );
  }

  protected openMenu(event: Event): void {
    const data = this.alert.data();

    if (data) {
      openAlertMenu({
        alert: data,
        origin: event.currentTarget as HTMLElement,
        actions: this.actions,
        surfaces: this.surfaces,
        muted: () => void this.router.navigateByUrl(this.links.inbox),
      });
    }
  }
}
