/** What is watched now: beside the lists, under them on a narrower window (C1, C39.3). */
import { Component, computed, effect, inject, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import { keepFresh } from '../../../core/data/freshness';
import { createResource } from '../../../core/data/resource';
import { formatTime } from '../../../core/format/instant';
import { CoverageBar } from '../../../shared/coverage/coverage-bar';
import { LoadContent, LoadSkeleton, LoadState } from '../../../shared/ui/feedback';
import { AlertActions } from '../data/alert-actions';
import { alertLinks } from '../data/alert-links';
import type { Watched } from '../data/alert-types';
import { settingsBlock } from '../detection/detection-words';
import { KIND_WORDS, mutedUntilWords } from '../text/alert-text';

interface Told {
  title: string;
  text: string;
}

/** Why there is nothing to show about a print; null when its coverage says it. */
export function detectionWords(watched: Watched): Told | null {
  const { printer, camera, detection } = watched;

  if (!printer) {
    return { title: 'No printer connected', text: 'Prints can’t be checked.' };
  }

  if (camera && !camera.has_camera) {
    return { title: 'No camera', text: 'This printer has none, so prints can’t be checked.' };
  }

  if (detection.blocked_by === 'ai_off') {
    return { title: 'Not checked, AI is off', text: 'Camera detection needs AI.' };
  }

  if (detection.blocked_by === 'no_picture_model') {
    return {
      title: 'No model that reads pictures',
      text: 'The Homelab AI node can’t check prints.',
    };
  }

  const block = settingsBlock(detection.blocked_by);

  if (block) {
    return {
      title: detection.blocked_by === 'not_set_up' ? 'Needs AI' : block.heading,
      text: block.text,
    };
  }

  if (!detection.is_on) {
    return detection.attempt_id
      ? null
      : {
          title: 'Not checked, detection is off',
          text: 'Alerts from the printer still arrive.',
        };
  }

  if (detection.attempt_id) {
    return null;
  }

  // "Nothing is printing" only when the printer says so.
  if (printer.state === 'watching_paused') {
    return { title: 'Not checked, you paused watching', text: 'Prints aren’t checked now.' };
  }

  if (printer.state === 'status_unknown') {
    return {
      title: 'Detection is on',
      text: 'There is no current printer status, so whether a print is running is unknown.',
    };
  }

  return printer.state === 'idle'
    ? { title: 'Nothing is printing', text: 'Checking starts by itself with the next print.' }
    : { title: 'Not checked yet', text: 'Checking starts by itself.' };
}

export function kindsWords(watched: Watched, today?: string): { title: string; lines: string[] } {
  const { kinds, muted, detection } = watched;
  const lines: string[] = [];
  const isCameraOff =
    !detection.is_on && !muted.some((one) => one.kind === 'possible_problem') ? 1 : 0;
  const on = kinds - muted.length - isCameraOff;

  if (muted.length === 1) {
    const [one] = muted;

    lines.push(`“${KIND_WORDS[one.kind].name}” is muted ${mutedUntilWords(one, today)}.`);
  } else if (muted.length > 1) {
    lines.push(`${muted.length} are muted.`);
  }

  if (isCameraOff) {
    lines.push('Possible problem on camera needs detection, which is off.');
  }

  if (on === kinds) {
    return {
      title: `All ${kinds} kinds are on.`,
      lines: ['They appear only here, in Filamentry.'],
    };
  }

  return { title: `${on} of ${kinds} kinds are on`, lines };
}

@Component({
  selector: 'app-watched-column',
  imports: [CoverageBar, LoadContent, LoadSkeleton, LoadState, RouterLink],
  host: { class: 'col g16' },
  template: `
    <app-load-state
      variant="part"
      [resource]="watched"
      failedTitle="What is watched didn’t load"
      safeText="Your alerts are saved."
      what="Loading what is watched"
    >
      <ng-template appLoadSkeleton>
        <div class="skel h-32" aria-hidden="true"></div>
      </ng-template>

      <ng-template appLoadContent>
        @if (watched.data(); as data) {
          <div class="col g16">
            <section class="panel col g8 p-4">
              <h2 class="t3">Camera detection</h2>

              @if (told(); as told) {
                <p class="b">{{ told.title }}</p>

                <p class="s m">{{ told.text }}</p>
              } @else if (coverage.data(); as covered) {
                <app-coverage-bar [coverage]="covered" />

                @if (lastPicture(); as time) {
                  <p class="s m">Last usable picture at {{ time }}.</p>
                }
              }

              @if (links.detection) {
                <a class="link" [routerLink]="links.detection">Detection settings</a>
              }

              @if (data.printer?.state === 'paused') {
                <a class="link" [routerLink]="links.printer">Open printer</a>
              } @else if (data.printer?.state === 'status_unknown') {
                <a class="link" [routerLink]="links.connection">Connection details</a>
              }
            </section>

            <section class="panel col g8 p-4">
              <h2 class="t3">Which alerts you get</h2>

              <p class="b">{{ kinds()!.title }}</p>

              @for (line of kinds()!.lines; track line) {
                <p class="s m">{{ line }}</p>
              }

              <a class="link" [routerLink]="links.settings">Change or mute</a>
            </section>
          </div>
        }
      </ng-template>
    </app-load-state>
  `,
})
export class WatchedColumn {
  private readonly api = inject(ApiClient);

  private readonly actions = inject(AlertActions);

  protected readonly links = alertLinks;

  protected readonly watched = createResource({
    params: () => true,
    load: () => this.api.get('/api/v1/inbox/watched'),
  });

  protected readonly coverage = createResource({
    params: () => this.watched.data()?.detection.attempt_id ?? undefined,
    load: (attemptId) =>
      this.api.get('/api/v1/ai/detection/prints/{attempt_id}', {
        path: { attempt_id: attemptId },
      }),
  });

  protected readonly told = computed(() => {
    const data = this.watched.data();

    return data ? detectionWords(data) : null;
  });

  protected readonly kinds = computed(() => {
    const data = this.watched.data();

    return data ? kindsWords(data) : null;
  });

  protected readonly lastPicture = computed(() =>
    formatTime(this.watched.data()?.camera?.last_picture_at),
  );

  constructor() {
    keepFresh(this.watched);
    keepFresh(this.coverage);

    effect(() => {
      if (this.actions.revision()) {
        untracked(() => this.watched.reload());
      }
    });
  }
}
