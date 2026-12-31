/** All projects (boards K51, K52.1, K52.2 and K54.4). Ready, sort and "Needs you" come later. */
import { Component, computed, inject } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Viewport } from '../../core/shell/viewport';
import { Button } from '../../shared/ui/button/button';
import { Chip } from '../../shared/ui/button/chip';
import {
  EmptyState,
  LoadContent,
  LoadEmpty,
  LoadSkeleton,
  LoadState,
  SkeletonRows,
} from '../../shared/ui/feedback';
import { Toasts } from '../../shared/ui/toast';
import { plannerLinks } from '../planner/data/planner-links';
import type { ProjectsShown } from '../planner/data/read-projects';
import { ProjectList } from './project-list';
import { ProjectsStore } from './projects-store';

@Component({
  selector: 'app-projects-page',
  imports: [
    Button,
    Chip,
    EmptyState,
    LoadContent,
    LoadEmpty,
    LoadSkeleton,
    LoadState,
    ProjectList,
    RouterLink,
    SkeletonRows,
  ],
  providers: [ProjectsStore],
  templateUrl: './projects-page.html',
  host: { class: 'block' },
})
export class ProjectsPage {
  protected readonly store = inject(ProjectsStore);

  protected readonly viewport = inject(Viewport);

  private readonly toasts = inject(Toasts);

  protected readonly planLink = plannerLinks.plan;
  protected readonly addLink = plannerLinks.addModels;
  protected readonly queueLink = plannerLinks.whatToPrint;

  protected readonly chips: readonly { show: ProjectsShown; text: string }[] = [
    { show: 'open', text: 'Open' },
    { show: 'finished', text: 'Finished' },
  ];

  /** A "Show 24 more" that didn't arrive; the earlier rows stay. */
  protected readonly moreFailed = computed(
    () => this.store.list.outdated() && this.store.list.refreshFailed(),
  );

  protected choose(show: ProjectsShown): void {
    void this.store.filters.set({ show });
  }

  protected finishedText(count: number): string {
    return count === 1
      ? '1 project is finished or stopped.'
      : `${count} projects are finished or stopped.`;
  }

  /** The other chip didn't load: back to the rows that are still shown. */
  protected stepFailed(): void {
    const tryAgain = this.store.filters.undoStep();

    // Without a step it was "Show 24 more", which has its own "Try again".
    if (tryAgain) {
      this.toasts.error('The projects didn’t load.', {
        action: { label: 'Try again', run: tryAgain },
      });
    }
  }
}
