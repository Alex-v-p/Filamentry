/** Camera detection (boards C4, C22, C23): settings, this print, the model and earlier prints. */
import { Component, computed, inject } from '@angular/core';
import { RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { RequestKey } from '../../../core/api/idempotency';
import { ApiProblem } from '../../../core/api/problem';
import { keepFresh } from '../../../core/data/freshness';
import { createResource } from '../../../core/data/resource';
import { Clock } from '../../../core/format/clock';
import { calendarDate, formatTime } from '../../../core/format/instant';
import { ServerClock } from '../../../core/format/server-clock';
import { PRINTER_STATUS_SOURCE } from '../../../core/shell/shell-sources';
import { CoverageBar } from '../../../shared/coverage/coverage-bar';
import { shortCoverageWords } from '../../../shared/coverage/coverage-text';
import { LoadContent, LoadSkeleton, LoadState } from '../../../shared/ui/feedback';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { Toasts } from '../../../shared/ui/toast';
import { DetectionSettings } from './detection-settings';
import { detectionLinks } from './detection-links';
import { trialTitle } from './detection-words';
import { SavedPrints } from './saved-prints';

type CheckedPrint = components['schemas']['CheckedPrint'];

@Component({
  selector: 'app-detection-page',
  imports: [
    CoverageBar,
    DemoMark,
    DetectionSettings,
    LoadContent,
    LoadSkeleton,
    LoadState,
    RouterLink,
    SavedPrints,
  ],
  host: { class: 'col g16' },
  template: `
    <a class="link self-start max-md:hidden" [routerLink]="links.inbox">Alerts</a>

    <h1 class="t1" tabindex="-1">Camera detection</h1>

    <p class="m max-w-prose">
      Looks for loose strands, a part that came off the bed and lifted corners. It only tells you,
      it never touches the printer.
    </p>

    <app-load-state
      [resource]="page"
      failedTitle="The settings didn’t load"
      safeText="Detection keeps running as you set it."
      what="Loading Camera detection"
    >
      <ng-template appLoadSkeleton>
        <div class="col g12" aria-hidden="true">
          <div class="skel h-14"></div>
          <div class="skel h-14"></div>
          <div class="skel h-14"></div>
        </div>
      </ng-template>

      <ng-template appLoadContent>
        @if (page.data(); as data) {
          <div class="grid gap-10 min-[1100px]:grid-cols-[minmax(0,1fr)_440px]">
            <div class="col g16 min-w-0">
              @if (data.model.changed_since_trial) {
                <div class="panel col g8 p-4" role="status">
                  <p class="b text-warn">The model changed after your trial</p>

                  <p class="s">Run it again to know how good this one is.</p>

                  <a class="link self-start" [routerLink]="links.trial">Open trial</a>
                </div>
              }

              <app-detection-settings
                [page]="data"
                (answered)="page.change($event)"
                (saved)="page.reload()"
              />

              @if (links.aiSettings; as settings) {
                <a class="link self-start" [routerLink]="settings">AI settings</a>
              }

              <app-saved-prints [runningPrint]="data.this_print?.name ?? null" />

              @if (data.trial; as trial) {
                <div class="panel row sp g12 p-4">
                  <p class="b">{{ trialTitle(trial) }}</p>

                  <a class="btn sm" [routerLink]="links.trial">Open trial</a>
                </div>
              } @else {
                <a class="link self-start" [routerLink]="links.trial">Open trial</a>
              }
            </div>

            <div class="col g24 min-w-0">
              <section class="col g12">
                <h2 class="t2">This print</h2>

                @if (data.this_print; as print) {
                  <p class="b [overflow-wrap:anywhere]">{{ print.name }}</p>

                  @if (print.coverage; as coverage) {
                    <app-coverage-bar [coverage]="coverage" />

                    @if (lastPicture(print); as time) {
                      <p class="s m">Last usable picture: {{ time }}</p>
                    }
                  } @else {
                    <p class="m">Not checked</p>
                  }

                  @for (alert of print.alerts; track alert.alert_id) {
                    <a class="link self-start" [routerLink]="links.review(alert.alert_id)">
                      {{ problemTitle(alert.problem) }}
                    </a>
                  }
                } @else {
                  <p class="m">
                    Nothing is printing. Checking starts by itself with the next print.
                  </p>
                }

                @if (data.source === 'demo') {
                  <p class="s m">
                    The recording has few pictures and no real detector, so these numbers are an
                    example.
                  </p>
                }
              </section>

              <section class="col g8">
                <h2 class="t2">Model</h2>

                @if (data.model.not_checking_since; as since) {
                  <p class="b text-warn" role="status">Not checking since {{ time(since) }}</p>

                  <p class="s">
                    The AI computer doesn’t answer. Missed pictures count as not checked.
                  </p>

                  <button type="button" class="btn sm self-start" (click)="tryAgain()">
                    Try again
                  </button>
                }

                @if (data.model.name; as name) {
                  <p class="s">{{ name }} on {{ data.model.node_name }}</p>
                } @else {
                  <p class="s m">Not set up</p>
                }

                @if (data.source === 'demo') {
                  <p class="s m">It checks your own prints, not this recording.</p>
                }
              </section>

              <section class="col g8">
                <h2 class="t2">Earlier prints</h2>

                @if (earlier().length) {
                  <ul>
                    @for (print of earlier(); track print.id) {
                      <li class="border-b border-line py-2 last:border-b-0">
                        <a class="col g4 s link min-h-11" [routerLink]="links.print(print.id)">
                          <span class="flex min-w-0 items-center gap-2">
                            <span class="b min-w-0 flex-1 truncate" [title]="print.name">
                              {{ print.name }}
                            </span>

                            <app-demo-mark class="shrink-0" [demo]="print.isDemo" />

                            <span class="m shrink-0 whitespace-nowrap">{{ print.day }}</span>
                          </span>

                          <span>
                            @if (print.hasProblem) {
                              <span class="block text-warn">Possible problem</span>
                            }

                            <span class="block">{{ print.coverageText }}</span>
                          </span>
                        </a>
                      </li>
                    }
                  </ul>

                  <p class="s m">Not checked doesn’t mean nothing went wrong.</p>
                } @else {
                  <p class="m">No earlier prints</p>
                }
              </section>
            </div>
          </div>
        }
      </ng-template>
    </app-load-state>
  `,
})
export class DetectionPage {
  private readonly api = inject(ApiClient);

  private readonly toasts = inject(Toasts);

  private readonly clock = inject(Clock);

  private readonly serverClock = inject(ServerClock);

  private readonly printer = inject(PRINTER_STATUS_SOURCE);

  private readonly tryKey = new RequestKey();

  private isTrying = false;

  protected readonly links = detectionLinks;

  protected readonly trialTitle = trialTitle;

  protected readonly page = createResource({
    params: () => true,
    load: () => this.api.get('/api/v1/ai/detection/page'),
  });

  protected readonly earlier = computed(() => {
    const data = this.page.data();
    const now = this.clock.now();
    const recordingOffset =
      data?.source === 'demo' ? this.printer.snapshot()?.clockOffsetMs : undefined;
    const realNow = now + this.serverClock.offsetMs();

    return (data?.earlier_prints ?? []).map((print) => {
      const offset = print.is_demo ? recordingOffset : undefined;
      const date = calendarDate(print.started_at, offset === undefined ? realNow : now + offset, {
        full: print.is_demo && offset === undefined,
      });

      return {
        id: print.attempt_id,
        name: print.name,
        day: date ?? 'Date unknown',
        isDemo: print.is_demo,
        hasProblem: print.alerts.length > 0,
        // Demo numbers keep their mark in a short row too.
        coverageText:
          shortCoverageWords(print.coverage) + (print.coverage?.is_demo ? ', demo numbers' : ''),
      };
    });
  });

  constructor() {
    keepFresh(this.page);
  }

  protected time(value: string): string {
    return formatTime(value) ?? 'Unknown';
  }

  protected lastPicture(print: CheckedPrint): string | null {
    return formatTime(print.coverage?.last_checked_at);
  }

  protected problemTitle(problem: string | null): string {
    switch (problem) {
      case 'loose_strands':
        return 'Possible loose strands';
      case 'lifted_corner':
        return 'Possible lifted corner';
      case 'part_moved':
        return 'Possible part off the bed';
      default:
        return 'Possible problem';
    }
  }

  protected async tryAgain(): Promise<void> {
    if (this.isTrying) {
      return;
    }

    this.isTrying = true;

    try {
      const result = await firstValueFrom(
        this.api.post('/api/v1/ai/detection/try-again', {
          idempotencyKey: this.tryKey.keyFor({}),
        }),
      );

      this.tryKey.reset();

      if (!result.was_checked) {
        this.toasts.error('Still no answer');
      }

      this.page.reload();
    } catch (error) {
      this.toasts.error(`Not tried. ${ApiProblem.from(error).detail}`);
    } finally {
      this.isTrying = false;
    }
  }
}
