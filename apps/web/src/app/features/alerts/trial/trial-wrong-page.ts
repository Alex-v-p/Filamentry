import { Component, computed, inject, input, signal } from '@angular/core';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { formatDateTime } from '../../../core/format/instant';
import { viewPictures } from '../../../shared/pictures/picture-viewer';
import { Button } from '../../../shared/ui/button/button';
import { LoadContent, LoadState } from '../../../shared/ui/feedback';
import { SegmentedField } from '../../../shared/ui/forms';
import { Icon } from '../../../shared/ui/icon/icon';
import { Pager } from '../../../shared/ui/lists';
import { SampleMark } from '../../../shared/ui/numbers/sample-mark';
import { MenuEntry, Surfaces, openMenu } from '../../../shared/ui/surface';
import { TrialChangeLabel } from './trial-change-label';
import { TrialCounts } from './trial-counts';
import { TrialData } from './trial-data';
import {
  BLOCKS,
  LABELS,
  LEVELS,
  TRIAL,
  Label,
  Mistake,
  Sensitivity,
  Trial,
  detectionSaid,
  pictureUrl,
  pictures,
  sampleExplanation,
  selectedLevel,
  these,
  trialWords,
} from './trial-words';

type Filter = 'all' | 'missed' | 'false';

const PAGE_SIZE = 24;

@Component({
  selector: 'app-trial-wrong-page',
  imports: [
    Button,
    Icon,
    LoadContent,
    LoadState,
    Pager,
    RouterLink,
    SampleMark,
    SegmentedField,
    TrialCounts,
  ],
  host: { class: 'col g16 min-w-0' },
  templateUrl: './trial-wrong-page.html',
})
export class TrialWrongPage {
  readonly sensitivity = input<string>();

  readonly show = input<string>();

  readonly page = input<string>();

  private readonly api = inject(ApiClient);

  private readonly router = inject(Router);

  private readonly route = inject(ActivatedRoute);

  private readonly surfaces = inject(Surfaces);

  protected readonly data = inject(TrialData);

  protected readonly trial = this.data.result;

  protected readonly trialLink = TRIAL;

  protected readonly words = trialWords;

  protected readonly pictures = pictures;

  protected readonly said = detectionSaid;

  protected readonly sampleExplanation = sampleExplanation;

  protected readonly url = pictureUrl;

  protected readonly when = formatDateTime;

  protected readonly gone = signal<ReadonlySet<string>>(new Set());

  protected missing(pictureId: string): void {
    this.gone.update((ids) => new Set([...ids, pictureId]));
  }

  protected readonly levels = (Object.keys(LEVELS) as Sensitivity[]).map((value) => ({
    value,
    text: LEVELS[value],
  }));

  protected readonly filters: { value: Filter; text: string }[] = [
    { value: 'all', text: 'All' },
    { value: 'missed', text: 'Missed' },
    { value: 'false', text: 'False alarms' },
  ];

  protected readonly filter = computed<Filter>(() => {
    const show = this.show();

    return show === 'missed' || show === 'false' ? show : 'all';
  });

  protected readonly pageNumber = computed(() => {
    const page = Number(this.page());

    return Number.isSafeInteger(page) && page >= 1 && page <= 5000 ? page : 1;
  });

  protected readonly level = computed<Sensitivity>(() => {
    const trial = this.trial();

    return trial ? selectedLevel(trial, this.sensitivity()) : 'normal';
  });

  protected readonly mistakes = createResource({
    params: () => {
      const trial = this.trial();

      return trial
        ? {
            id: trial.id,
            sensitivity: this.level(),
            filter: this.filter(),
            offset: (this.pageNumber() - 1) * PAGE_SIZE,
            revision: this.data.revision(),
          }
        : undefined;
    },
    load: ({ id, sensitivity, filter, offset }) =>
      this.api.get('/api/v1/ai/trial/{trial_id}/mistakes', {
        path: { trial_id: id },
        query: {
          sensitivity,
          show: filter === 'all' ? undefined : filter === 'false' ? 'false_alarm' : 'missed',
          offset,
          limit: PAGE_SIZE,
        },
      }),
  });

  constructor() {
    this.data.enter();
  }

  protected title(row: Mistake): string {
    if (row.sort === 'missed') {
      return LABELS[row.kind];
    }

    return row.labels.length === 1 ? LABELS[row.labels[0]] : 'False alarm';
  }

  protected labels(row: Mistake): string {
    return row.labels.map((label) => LABELS[label]).join(', ');
  }

  protected chooseLevel(level: Sensitivity | null): void {
    if (level && level !== this.level()) {
      this.query({ sensitivity: level, page: null });
    }
  }

  protected chooseFilter(filter: Filter | null): void {
    if (filter && filter !== this.filter()) {
      this.query({ show: filter === 'all' ? null : filter, page: null });
    }
  }

  protected view(trial: Trial, row: Mistake, event: Event): void {
    const first = row.pictures[0];

    if (!first) {
      return;
    }

    void viewPictures(
      this.surfaces,
      {
        startAt: first.id,
        pictures: row.pictures.map((picture) => ({
          id: picture.id,
          url: this.gone().has(picture.id) ? null : pictureUrl(trial, picture),
          takenAt: picture.taken_at,
          note: picture.label ? LABELS[picture.label] : null,
        })),
      },
      event.currentTarget as HTMLElement,
    );
  }

  protected menu(trial: Trial, row: Mistake, event: Event): void {
    const origin = event.currentTarget as HTMLElement;
    const ids = row.pictures.map((picture) => picture.id);

    if (trial.kind !== 'own' || !ids.length || this.data.saving()) {
      return;
    }

    const named = these(ids.length);
    const unavailable = trial.change_blocked_by ? BLOCKS[trial.change_blocked_by] : undefined;
    const entries: MenuEntry[] = [
      {
        text: 'Change label',
        icon: 'edit',
        run: () => void this.changeLabel(trial, row, origin),
      },
      {
        text: `Leave ${named} out`,
        unavailable,
        run: () => this.data.leaveOut(trial, ids),
      },
      {
        text: `Delete ${named}`,
        danger: true,
        unavailable,
        run: () => this.data.deletePictures(trial, ids, row.sort === 'missed', () => {}),
      },
    ];

    openMenu(this.surfaces, {
      origin,
      title: `More for ${this.title(row)}`,
      entries,
    });
  }

  private async changeLabel(trial: Trial, row: Mistake, origin: HTMLElement): Promise<void> {
    const label = await this.surfaces.open<TrialChangeLabel, Label | null, Label>(
      TrialChangeLabel,
      {
        kind: 'dialog',
        title: `Change label for ${these(row.pictures.length)}`,
        data: row.labels.length === 1 ? row.labels[0] : null,
        origin,
      },
    ).closed;

    if (label) {
      this.data.label(trial, row.pictures, label, undefined, true);
    }
  }

  private query(queryParams: Record<string, string | null>): void {
    void this.router.navigate([], {
      relativeTo: this.route,
      queryParams,
      queryParamsHandling: 'merge',
    });
  }
}
