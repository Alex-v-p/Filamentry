import { Component, computed, inject, input } from '@angular/core';
import { Router, RouterLink } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { durationWords } from '../../../shared/coverage/coverage-text';
import { Button } from '../../../shared/ui/button/button';
import { SegmentedField } from '../../../shared/ui/forms';
import { SampleMark } from '../../../shared/ui/numbers/sample-mark';
import { alertLinks } from '../data/alert-links';
import { detectionLinks } from '../detection/detection-links';
import { TrialCounts } from './trial-counts';
import { TrialData } from './trial-data';
import { TrialRun } from './trial-run';
import {
  BLOCKS,
  LABELS,
  LEVELS,
  TRIAL,
  Sensitivity,
  Trial,
  alarms,
  countedWith,
  found,
  pictures,
  selectedLevel,
  trialWords,
} from './trial-words';

@Component({
  selector: 'app-trial-result',
  imports: [Button, RouterLink, SampleMark, SegmentedField, TrialCounts, TrialRun],
  host: { class: 'col g24 min-w-0' },
  templateUrl: './trial-result.html',
})
export class TrialResult {
  readonly trial = input.required<Trial>();

  readonly sensitivity = input<string>();

  protected readonly data = inject(TrialData);

  protected readonly links = alertLinks;

  protected readonly saveRow = detectionLinks.saveRow;

  protected readonly wrongLink = TRIAL + '/wrong';

  protected readonly labels = LABELS;

  protected readonly levels = LEVELS;

  protected readonly choices = (Object.keys(LEVELS) as Sensitivity[]).map((value) => ({
    value,
    text: LEVELS[value],
  }));

  protected readonly words = computed(() => trialWords(this.trial()));

  protected readonly level = computed(() => selectedLevel(this.trial(), this.sensitivity()));

  protected readonly figures = computed(() =>
    this.trial().result?.figures.find((figure) => figure.sensitivity === this.level()),
  );

  protected readonly alarms = alarms;

  protected readonly found = found;

  protected readonly countedWith = countedWith;

  protected readonly pictures = pictures;

  protected readonly duration = durationWords;

  private readonly api = inject(ApiClient);

  private readonly router = inject(Router);

  protected readonly detection = createResource({
    params: () => this.data.revision(),
    load: () => this.api.get('/api/v1/ai/detection/page'),
  });

  private readonly ai = createResource({
    params: () => (this.words().example ? this.data.revision() : undefined),
    load: () => this.api.get('/api/v1/ai/status'),
  });

  protected readonly detectionSwitch = computed(() => {
    const detection = this.detection.data();

    return detection?.switches.find((one) => one.source === detection.source);
  });

  protected readonly applyBlock = computed(() => {
    const block = this.figures()?.turn_on_blocked_by;

    if (!this.detectionSwitch() && !block) {
      return 'Camera detection settings are unavailable.';
    }

    return block ? BLOCKS[block] : null;
  });

  protected readonly runBlock = computed(() => {
    const block = this.trial().run_blocked_by;

    if (block) {
      return BLOCKS[block];
    }

    if (this.words().example && this.ai.data()?.sample) {
      return 'Needs your own model. The sample AI shows the example trial.';
    }

    return this.words().example && !this.ai.data() ? 'The model status is unavailable.' : null;
  });

  protected readonly changeBlock = computed(() => {
    const block = this.trial().change_blocked_by;

    return block ? BLOCKS[block] : null;
  });

  protected chooseLevel(level: Sensitivity | null): void {
    if (level && level !== this.level()) {
      void this.router.navigate([TRIAL], {
        queryParams: { sensitivity: level },
        queryParamsHandling: 'merge',
      });
    }
  }

  protected async newTrial(): Promise<void> {
    if (this.changeBlock() || this.data.saving()) {
      return;
    }

    const own = this.words().own;
    const what = own
      ? `This result and its ${pictures(this.trial().counts.pictures)}`
      : 'This result';
    const deleted = own ? 'Then they’re deleted.' : 'Then it’s deleted. The sample pictures stay.';
    const yes = await this.data.ask('Start a new trial?', {
      text: `${what} ${own ? 'stay' : 'stays'} until the new trial has a result. ${deleted}`,
      yes: 'Start a new trial',
      no: 'Cancel',
    });

    if (yes) {
      void this.router.navigate([TRIAL], { queryParams: { new: 1, sensitivity: this.level() } });
    }
  }

  protected addPictures(): void {
    if (!this.changeBlock() && !this.data.saving()) {
      void this.router.navigate([TRIAL], { queryParams: { add: 1, sensitivity: this.level() } });
    }
  }

  protected leave(): void {
    void this.router.navigateByUrl(this.links.detection ?? this.links.inbox);
  }

  protected runAgain(): void {
    if (!this.runBlock()) {
      void this.data.run(this.trial());
    }
  }

  protected apply(isOn: boolean): void {
    const current = this.detectionSwitch();
    const settings = this.detection.data()?.settings;

    if (!current || !settings || (isOn && this.applyBlock()) || this.data.saving()) {
      return;
    }

    const { source, version } = current;
    const level = this.level();
    const sensitivity = isOn ? level : null;

    this.data.save({
      doing: 'saving camera detection',
      notDone: 'Camera detection isn’t changed.',
      send: (idempotencyKey) =>
        this.api.put('/api/v1/ai/detection/switch', {
          body: { source, version, is_on: isOn, sensitivity },
          idempotencyKey,
        }),
      done: (saved) => {
        this.data.changed();

        if (this.links.detection) {
          void this.router.navigateByUrl(this.links.detection);
        }

        return {
          text: isOn ? `Camera detection uses ${LEVELS[level]}` : 'Camera detection is off',
          undo: saved
            ? {
                doing: 'undoing the camera detection change',
                notDone: 'Couldn’t undo this.',
                send: (idempotencyKey: string) =>
                  this.api.put('/api/v1/ai/detection/switch', {
                    body: {
                      source,
                      version: saved.version,
                      is_on: current.is_on,
                      sensitivity: settings.sensitivity,
                    },
                    idempotencyKey,
                  }),
                done: () => this.data.changed(),
              }
            : undefined,
        };
      },
      refused: () => this.data.changed(),
    });
  }
}
