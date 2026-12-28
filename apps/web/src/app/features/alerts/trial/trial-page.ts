import { NgTemplateOutlet } from '@angular/common';
import { Component, computed, inject, input, signal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Button } from '../../../shared/ui/button/button';
import { LoadContent, LoadState } from '../../../shared/ui/feedback';
import { RadioField, SegmentedField } from '../../../shared/ui/forms';
import { UnsavedChanges } from '../../../shared/ui/surface';
import { alertLinks } from '../data/alert-links';
import { TrialData } from './trial-data';
import { TrialResult } from './trial-result';
import { TrialRun } from './trial-run';
import { TrialUpload, skippedWords } from './trial-upload';
import { BLOCKS, TRIAL, Trial, pictures, trialWords } from './trial-words';

type Source = 'own' | 'sample' | 'saved';

@Component({
  selector: 'app-trial-page',
  imports: [
    Button,
    LoadContent,
    LoadState,
    NgTemplateOutlet,
    RadioField,
    RouterLink,
    SegmentedField,
    TrialResult,
    TrialRun,
  ],
  providers: [TrialUpload],
  host: { class: 'col g16 min-w-0' },
  templateUrl: './trial-page.html',
})
export class TrialPage {
  readonly sensitivity = input<string>();

  readonly new = input<string>();

  readonly add = input<string>();

  readonly saved = input<string>();

  protected readonly data = inject(TrialData);

  protected readonly upload = inject(TrialUpload);

  protected readonly links = alertLinks;

  protected readonly trialLink = TRIAL;

  protected readonly labelLink = TRIAL + '/label';

  protected readonly blocks = BLOCKS;

  protected readonly pictures = pictures;

  protected readonly words = trialWords;

  protected readonly skippedWords = skippedWords;

  protected readonly skippedCount = computed(() =>
    this.upload.skipped().reduce((count, group) => count + group.names.length, 0),
  );

  private readonly api = inject(ApiClient);

  private readonly router = inject(Router);

  private readonly unsaved = inject(UnsavedChanges);

  protected readonly result = this.data.result;

  protected readonly adding = computed(() => this.add() === '1' && this.result()?.kind === 'own');

  protected readonly preparing = computed(() => {
    const page = this.data.page.data();

    return this.adding() ? page?.with_result : page?.new;
  });

  protected readonly showResult = computed(
    () => !!this.result() && !this.adding() && this.new() !== '1' && !this.saved(),
  );

  private readonly sourceChoice = signal<Source | null>(null);

  protected readonly source = computed<Source>(() =>
    this.adding()
      ? 'own'
      : (this.sourceChoice() ?? (this.saved() ? 'saved' : (this.preparing()?.kind ?? 'own'))),
  );

  protected readonly sourceChoices = computed(() => {
    const choices: { value: Source; text: string }[] = [
      { value: 'sample', text: 'Sample pictures' },
      { value: 'own', text: 'My pictures' },
    ];

    if (this.data.page.data()?.has_saved_pictures) {
      choices.push({ value: 'saved', text: 'Saved from your printer' });
    }

    return choices;
  });

  protected readonly savedPrints = createResource({
    params: () => (!this.showResult() && this.source() === 'saved' ? true : undefined),
    load: () => this.api.get('/api/v1/ai/saved-prints'),
  });

  protected readonly readyPrints = computed(
    () =>
      this.savedPrints
        .data()
        ?.items.filter(
          (one) => one.pictures > 0 && one.state !== 'waiting' && one.state !== 'saving',
        ) ?? [],
  );

  protected readonly locked = computed(
    () =>
      this.data.saving() ||
      !!this.upload.progress() ||
      this.upload.sending() ||
      !!this.upload.waiting(),
  );

  protected readonly changeBlock = computed(
    () => this.preparing()?.change_blocked_by ?? this.result()?.change_blocked_by,
  );

  constructor() {
    this.data.enter();
  }

  protected select(source: Source | null): void {
    if (!source || source === this.source() || this.locked() || this.changeBlock()) {
      return;
    }

    this.sourceChoice.set(source);

    if (source !== 'saved') {
      const reset = () => this.sourceChoice.set(null);

      this.data.prepare(source, reset, reset);
    }
  }

  protected chooseFiles(input: HTMLInputElement): void {
    const files = Array.from(input.files ?? []);

    input.value = '';
    this.addFiles(files);
  }

  protected drop(event: DragEvent): void {
    event.preventDefault();
    this.addFiles(Array.from(event.dataTransfer?.files ?? []));
  }

  private addFiles(files: File[]): void {
    if (!files.length || this.locked() || this.source() !== 'own' || this.changeBlock()) {
      return;
    }

    this.withOwnTrial((trial) => void this.upload.add(trial.id, files));
  }

  private withOwnTrial(use: (trial: Trial) => void): void {
    const trial = this.preparing();

    if (trial?.kind === 'own') {
      use(trial);
    } else {
      this.data.prepare('own', use);
    }
  }

  protected addSaved(id: string): void {
    if (this.locked() || this.changeBlock()) {
      return;
    }

    this.withOwnTrial((trial) => {
      this.data.save({
        doing: 'adding saved pictures',
        notDone: 'Couldn’t add the pictures.',
        send: (idempotencyKey) =>
          this.api.post('/api/v1/ai/trial/{trial_id}/pictures/from-saved-print', {
            path: { trial_id: trial.id },
            body: { saved_print_id: id },
            idempotencyKey,
          }),
        done: (result) => {
          this.data.changed();
          this.sourceChoice.set('own');

          if (this.saved()) {
            void this.router.navigate([TRIAL], { queryParams: { new: 1 }, replaceUrl: true });
          }

          if (result?.added) {
            return { text: `${pictures(result.added)} added to your trial` };
          }

          if (result?.already_there) {
            return { text: `${pictures(result.already_there)} already in your trial` };
          }

          if (result?.skipped.length) {
            return { text: 'The saved pictures couldn’t be added to this trial.' };
          }

          return undefined;
        },
      });
    });
  }

  protected pendingLine(trial: Trial): string {
    if (trial.current_run) {
      const { done, total, state } = trial.current_run;

      return state === 'stopped'
        ? `New trial stopped at ${done} of ${total}`
        : `New trial: ${done} of ${total} looked at`;
    }

    return `New trial: ${trial.counts.labelled} of ${trial.counts.pictures} labelled`;
  }

  protected async leave(): Promise<void> {
    if (!(await this.unsaved.confirmLeaving())) {
      return;
    }

    if (this.result() && !this.showResult()) {
      void this.router.navigate([TRIAL], { queryParams: { sensitivity: this.sensitivity() } });
    } else {
      void this.router.navigateByUrl(this.links.detection ?? this.links.inbox);
    }
  }

  protected escape(event: Event): void {
    if (this.upload.progress()) {
      event.preventDefault();
      void this.leave();
    }
  }
}
