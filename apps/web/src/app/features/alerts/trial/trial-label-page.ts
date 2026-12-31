import { DOCUMENT } from '@angular/common';
import { Component, computed, inject, input, signal } from '@angular/core';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { forkJoin, map, of, switchMap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { isTypingTarget } from '../../../core/shell/keyboard-shortcuts';
import { ShortcutsSetting } from '../../../core/shell/shortcuts-setting';
import { viewPictures } from '../../../shared/pictures/picture-viewer';
import { Button } from '../../../shared/ui/button/button';
import { LoadContent, LoadState } from '../../../shared/ui/feedback';
import { Surfaces } from '../../../shared/ui/surface';
import { TrialData } from './trial-data';
import {
  BLOCKS,
  LABELS,
  TRIAL,
  Label,
  Picture,
  choices,
  pictureUrl,
  trialWords,
} from './trial-words';

const PAGE_SIZE = 200;

export function needsLabel(picture: Picture): boolean {
  return !picture.label && !picture.skipped && !picture.left_out;
}

export function labelShortcut(key: string): Label | 'skip' | 'previous' | undefined {
  switch (key.toLowerCase()) {
    case '1':
      return 'nothing_wrong';
    case '2':
      return 'loose_strands';
    case '3':
      return 'lifted_corner';
    case '4':
      return 'part_moved';
    case 's':
      return 'skip';
    case 'backspace':
      return 'previous';
    default:
      return undefined;
  }
}

@Component({
  selector: 'app-trial-label-page',
  imports: [Button, LoadContent, LoadState, RouterLink],
  host: { class: 'col g16 min-w-0', '(document:keydown)': 'shortcut($event)' },
  templateUrl: './trial-label-page.html',
})
export class TrialLabelPage {
  readonly picture = input<string>();

  readonly show = input<string>();

  readonly sensitivity = input<string>();

  readonly result = input<string>();

  private readonly api = inject(ApiClient);

  private readonly router = inject(Router);

  private readonly route = inject(ActivatedRoute);

  private readonly document = inject(DOCUMENT);

  private readonly surfaces = inject(Surfaces);

  protected readonly shortcuts = inject(ShortcutsSetting);

  protected readonly data = inject(TrialData);

  protected readonly trial = computed(() => {
    const page = this.data.page.data();

    return this.result() === '1' ? page?.with_result : page?.new;
  });

  protected readonly trialLink = TRIAL;

  protected readonly backQuery = computed(() => ({
    new: this.result() === '1' || !this.data.result() ? null : 1,
    sensitivity: this.sensitivity(),
  }));

  protected readonly labelChoices = choices;

  protected readonly labels = LABELS;

  protected readonly blocks = BLOCKS;

  protected readonly words = trialWords;

  protected readonly url = pictureUrl;

  protected readonly gone = signal<string | null>(null);

  protected readonly view = computed<'all' | 'skipped' | 'left_out'>(() =>
    this.show() === 'skipped' ? 'skipped' : this.show() === 'left-out' ? 'left_out' : 'all',
  );

  protected readonly rows = createResource({
    params: () => {
      const trial = this.trial();

      return trial ? { id: trial.id, show: this.view() } : undefined;
    },
    load: ({ id, show }) => {
      const read = (offset: number) =>
        this.api.get('/api/v1/ai/trial/{trial_id}/pictures', {
          path: { trial_id: id },
          query: { show, offset, limit: PAGE_SIZE },
        });

      return read(0).pipe(
        switchMap((first) => {
          const rest = Array.from({ length: Math.ceil(first.total / PAGE_SIZE) - 1 }, (_, index) =>
            read((index + 1) * PAGE_SIZE),
          );

          return rest.length
            ? forkJoin(rest).pipe(map((more) => [first, ...more].flatMap((page) => page.items)))
            : of(first.items);
        }),
      );
    },
  });

  protected readonly current = computed(() => {
    const rows = this.rows.data() ?? [];
    const selected = this.picture();

    if (selected !== undefined) {
      return rows.find((row) => row.id === selected);
    }

    return this.view() === 'all' && this.trial()?.kind === 'own' ? rows.find(needsLabel) : rows[0];
  });

  protected readonly selectionUnavailable = computed(
    () => this.picture() !== undefined && !this.current(),
  );

  protected readonly replacement = computed(() => {
    const rows = this.rows.data() ?? [];

    return rows.find(needsLabel) ?? rows[0];
  });

  protected readonly previous = computed(() => {
    const rows = this.rows.data() ?? [];
    const current = this.current();

    if (current) {
      return rows[rows.indexOf(current) - 1];
    }

    return this.picture() === undefined ? rows.at(-1) : undefined;
  });

  protected readonly next = computed(() => {
    const rows = this.rows.data() ?? [];
    const current = this.current();

    return current ? rows[rows.indexOf(current) + 1] : undefined;
  });

  constructor() {
    this.data.enter();
  }

  protected go(picture: Picture | undefined): void {
    if (!picture || this.data.saving()) {
      return;
    }

    this.address(picture.id);
  }

  protected label(value: Label | null): void {
    const picture = this.current();
    const trial = this.trial();

    if (!picture || !trial || trial.kind !== 'own' || this.data.saving()) {
      return;
    }

    this.data.label(trial, [picture], value, () => {
      const next = this.after(picture);

      this.rows.change((rows) => {
        if (this.view() === 'skipped' && value === null) {
          return rows;
        }

        return this.view() === 'all'
          ? rows.map((row) =>
              row.id === picture.id
                ? { ...row, label: value, skipped: value === null, left_out: false }
                : row,
            )
          : rows.filter((row) => row.id !== picture.id);
      });
      this.address(next?.id ?? null);
    });
  }

  protected delete(picture: Picture): void {
    const trial = this.trial();

    if (trial && this.current()?.id === picture.id) {
      this.data.deletePictures(trial, [picture.id], false, () => {
        const next = this.after(picture);

        this.rows.change((rows) => rows.filter((row) => row.id !== picture.id));
        this.rows.reload();
        this.address(next?.id ?? null);
      });
    }
  }

  protected openPicture(picture: Picture, event: Event): void {
    const trial = this.trial();

    if (!trial || this.gone() === picture.id) {
      return;
    }

    void viewPictures(
      this.surfaces,
      {
        startAt: picture.id,
        pictures: [{ id: picture.id, url: pictureUrl(trial, picture), takenAt: picture.taken_at }],
      },
      event.currentTarget as HTMLElement,
    );
  }

  protected shortcut(event: KeyboardEvent): void {
    if (
      !this.shortcuts.enabled() ||
      this.trial()?.kind !== 'own' ||
      this.data.saving() ||
      event.defaultPrevented ||
      event.repeat ||
      event.ctrlKey ||
      event.altKey ||
      event.metaKey ||
      isTypingTarget(event.target) ||
      this.document.querySelector('[role="dialog"], [role="alertdialog"], [aria-modal="true"]')
    ) {
      return;
    }

    const action = labelShortcut(event.key);

    if (!action || (action === 'previous' ? !this.previous() : !this.current())) {
      return;
    }

    event.preventDefault();

    if (action === 'previous') {
      this.go(this.previous());
    } else {
      this.label(action === 'skip' ? null : action);
    }
  }

  private after(picture: Picture): Picture | undefined {
    const rows = this.rows.data() ?? [];
    const position = rows.findIndex((one) => one.id === picture.id);
    const candidates = [...rows.slice(position + 1), ...rows.slice(0, position)];

    return this.view() === 'all' ? candidates.find(needsLabel) : candidates[0];
  }

  private address(picture: string | null): void {
    void this.router.navigate([], {
      relativeTo: this.route,
      queryParams: { picture },
      queryParamsHandling: 'merge',
      replaceUrl: true,
    });
  }
}
