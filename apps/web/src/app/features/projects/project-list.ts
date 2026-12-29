import {
  Component,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  effect,
  inject,
  input,
  output,
  untracked,
} from '@angular/core';
import { RouterLink } from '@angular/router';

import { createResource } from '../../core/data/resource';
import { formatDate } from '../../core/format/instant';
import { Status } from '../../shared/ui/feedback';
import { Icon } from '../../shared/ui/icon/icon';
import { ShowMore } from '../../shared/ui/lists/show-more';
import { DemoMark } from '../../shared/ui/numbers/demo-mark';
import { QueueActions } from '../planner/add-models/queue-actions';
import { QueueApi } from '../planner/add-models/queue-api';
import { plannerLinks } from '../planner/data/planner-links';
import { keepProjectsFresh, type PlanItem } from '../planner/data/read-projects';
import { isDemo, openStatus, printsText } from '../planner/states/waiting-words';
import { ProjectMenu } from './project-menu';

/** Rows of projects with their menu, on the planner without a plan and on the projects page. */
@Component({
  selector: 'app-project-list',
  imports: [DemoMark, Icon, QueueActions, RouterLink, ShowMore, Status],
  host: { class: 'col g32' },
  templateUrl: './project-list.html',
})
export class ProjectList {
  readonly items = input.required<readonly PlanItem[]>();

  readonly total = input.required<number>();

  readonly busy = input(false);

  readonly failed = input(false);

  readonly moreAsked = output<void>();

  protected readonly menu = inject(ProjectMenu);

  protected readonly modelLink = plannerLinks.model;

  protected readonly isDemo = isDemo;

  protected readonly openStatus = openStatus;

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef);

  private readonly injector = inject(Injector);

  // Set by "Show 24 more": the first row that wasn't there yet.
  private focusFrom: number | null = null;

  private readonly queueApi = inject(QueueApi);
  private readonly queue = createResource({
    params: () => (this.items().some((row) => row.state === 'open') ? true : undefined),
    load: () => this.queueApi.get('/api/v1/planner/queue'),
    keepPrevious: true,
  });

  protected readonly byProject = computed(
    () => new Map(this.queue.data()?.map((one) => [one.project_id, one])),
  );

  constructor() {
    keepProjectsFresh(this.queue);
    effect(() => {
      const count = this.items().length;
      const from = untracked(() => this.focusFrom);

      if (from === null || count <= from) {
        return;
      }

      this.focusFrom = null;

      afterNextRender(
        () => {
          const rows = this.element.nativeElement.querySelectorAll('li');

          // A row of a deleted model has no link.
          rows[from]?.querySelector<HTMLElement>('a, button')?.focus();
        },
        { injector: this.injector },
      );
    });
  }

  /** `"2 prints, 15 January 2026"`: the day it was stopped or finished. */
  protected factsOf(item: PlanItem): string {
    const day = formatDate(item.closed_at);

    return day === null ? printsText(item) : `${printsText(item)}, ${day}`;
  }

  protected showMore(): void {
    this.focusFrom = this.items().length;
    this.moreAsked.emit();
  }
}
