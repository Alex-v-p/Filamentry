import { NgTemplateOutlet } from '@angular/common';
import {
  Component,
  computed,
  contentChild,
  effect,
  input,
  linkedSignal,
  signal,
} from '@angular/core';

import { Resource } from '../../../core/data/resource';
import { Icon } from '../icon/icon';
import { createLoadPhase } from './load-phase';
import { LoadContent, LoadEmpty, LoadNoResults, LoadSkeleton } from './load-slots';
import { ProblemBlock } from './problem-block';
import { Status } from './status';
import { TechnicalDetails, technicalFacts } from './technical-details';

/**
 * Everything a page or a part of a page shows while its data comes from a `core/data` resource:
 * nothing, skeleton, slow, failed, empty, no results or the content. Data that was loaded before
 * stays on screen while it is refreshed, also when the refresh fails.
 */
@Component({
  selector: 'app-load-state',
  imports: [Icon, NgTemplateOutlet, ProblemBlock, Status, TechnicalDetails],
  templateUrl: './load-state.html',
  host: { class: 'block' },
})
export class LoadState<Data = unknown> {
  readonly resource = input.required<Resource<Data>>();

  /** `part` is one section of a page that fails alone. */
  readonly variant = input<'page' | 'part'>('page');

  /** `"The library didn’t load"` */
  readonly failedTitle = input.required<string>();

  /** What is safe: `"Your files are safe."` */
  readonly safeText = input.required<string>();

  /** For the technical details: `"Loading the library"`. */
  readonly what = input('Loading this page');

  /** A search or filter is on, so nothing found is "no results" rather than "nothing yet". */
  readonly filtered = input(false);

  /** Read out after a wait: `"Loaded, 13 models"`. */
  readonly loadedText = input('Loaded');

  protected readonly content = contentChild(LoadContent);

  protected readonly skeleton = contentChild(LoadSkeleton);

  protected readonly empty = contentChild(LoadEmpty);

  protected readonly noResults = contentChild(LoadNoResults);

  protected readonly phase = createLoadPhase(() => this.resource());

  protected readonly showDetails = signal(false);

  protected readonly isUnreachable = computed(
    () => this.resource().problem()?.isConnectionProblem === true,
  );

  private readonly failedAt = signal(0);

  protected readonly facts = computed(() =>
    technicalFacts(this.resource().problem(), this.what(), this.failedAt()),
  );

  protected readonly emptyTemplate = computed(() => {
    const slot = this.filtered() ? this.noResults() : this.empty();

    return slot?.template;
  });

  // "Loaded" is only worth saying to someone who was told "Loading".
  private readonly waited = linkedSignal<string, boolean>({
    source: () => this.phase.view(),
    computation: (view, previous) => view === 'skeleton' || (previous?.value ?? false),
  });

  protected readonly announcement = computed(() => {
    // Read in every view, so that the skeleton is noticed.
    const waited = this.waited();

    if (this.phase.view() === 'skeleton') {
      return 'Loading';
    }

    return this.phase.view() === 'content' && waited ? this.loadedText() : '';
  });

  constructor() {
    // The time of the failure, not of opening the technical details.
    effect(() => {
      if (this.phase.view() === 'failed') {
        this.failedAt.set(Date.now());
      }
    });
  }

  protected retry(): void {
    this.showDetails.set(false);
    this.phase.restart();
    this.resource().reload();
  }

  protected toggleDetails(): void {
    this.showDetails.update((isShown) => !isShown);
  }
}
