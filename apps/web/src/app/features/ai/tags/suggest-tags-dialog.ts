import { Component, computed, inject, signal } from '@angular/core';

import { AiState } from '../../../core/ai/ai-state';
import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { formatDuration } from '../../../core/format/duration';
import { withAnswerLimit } from '../../../core/saves/answer-limit';
import { Connection } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOpener,
  SurfaceOther,
  injectSurface,
} from '../../../shared/ui/surface';
import { TagRuns } from './tag-runs';

export interface SuggestTagsOptions {
  /** The selection, collection, filtered results or open model, in the caller's order. */
  modelIds?: readonly string[];

  /** Name of the selection or collection, when supplied by the caller. */
  label?: string;

  /** The suggested tags page owns the address of the full-page phone form. */
  addressed?: boolean;

  /** Full count for the default scope, since the preview is capped at one run. */
  neverLookedAt?: number;
}

const MODELS_PER_RUN = 100;

@Component({
  selector: 'app-suggest-tags-dialog',
  imports: [Button, SurfaceFrame, SurfaceMain, SurfaceOther],
  templateUrl: './suggest-tags-dialog.html',
})
export class SuggestTagsDialog {
  protected readonly surface = injectSurface<SuggestTagsOptions, void>();
  protected readonly options = this.surface.data;
  protected readonly runs = inject(TagRuns);
  protected readonly ai = inject(AiState);
  protected readonly connection = inject(Connection);
  private readonly api = inject(ApiClient);

  private readonly initialAi = this.runs.offersAi();
  private readonly modelIds = this.options.modelIds?.slice(0, MODELS_PER_RUN);

  protected readonly withRules = signal(true);
  protected readonly withAi = signal(this.initialAi);
  protected readonly useAi = computed(() => this.runs.offersAi() && this.withAi());

  protected readonly preview = createResource({
    params: () => true,
    load: () =>
      withAnswerLimit(
        this.api.get('/api/v1/ai/tag-runs/preview', {
          query: this.modelIds ? { model_ids: this.modelIds } : {},
        }),
      ),
  });

  protected readonly partlyListed =
    (this.options.modelIds?.length ?? this.options.neverLookedAt ?? 0) > MODELS_PER_RUN;
  protected readonly duration = computed(() =>
    this.useAi() ? formatDuration(this.preview.data()?.expected_s) : null,
  );
  protected readonly unsaved = computed(() =>
    !this.withRules() || (this.runs.offersAi() && this.withAi() !== this.initialAi)
      ? 'Your choices for suggesting tags aren’t saved.'
      : null,
  );

  protected readonly blocked = computed(() => {
    if (!this.withRules() && !this.useAi()) {
      return 'Choose rules, AI or both.';
    }

    if (this.connection.isOffline()) {
      return 'No connection.';
    }

    const preview = this.preview.data();

    if (this.modelIds?.length === 0 || preview?.models === 0) {
      return 'No models here';
    }

    return preview ? null : 'Waiting for the model list.';
  });

  protected start(): void {
    if (this.blocked() || this.runs.working()) {
      return;
    }

    this.runs.start(
      {
        model_ids: this.modelIds ?? null,
        with_rules: this.withRules(),
        with_ai: this.useAi(),
      },
      this.surface.origin ?? undefined,
      () => this.surface.close(),
    );
  }
}

export function openSuggestTagsDialog(
  surfaces: SurfaceOpener,
  options: SuggestTagsOptions = {},
  origin?: HTMLElement,
) {
  return surfaces.open<SuggestTagsDialog, SuggestTagsOptions>(SuggestTagsDialog, {
    kind: 'drawer',
    width: 640,
    title: options.modelIds ? 'Suggest tags' : 'Suggest tags for more models',
    address: options.addressed ? { suggest: '1' } : undefined,
    data: options,
    origin,
  });
}
