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

import { ShowMore } from '../../../shared/ui/lists/show-more';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { plannerLinks } from '../data/planner-links';
import type { PlanItem } from '../data/planner-store';
import { isDemo, printsText, waitingHeading, waitingNames } from './waiting-words';

/**
 * Projects are open and nothing is planned (board K24.24, with the list below it). Its buttons come
 * with what they lead to: the calculation, "What to print" and the projects page.
 */
@Component({
  selector: 'app-planner-waiting-projects',
  imports: [DemoMark, RouterLink, ShowMore],
  host: { class: 'col g32' },
  templateUrl: './waiting-projects.html',
})
export class WaitingProjects {
  readonly items = input.required<readonly PlanItem[]>();

  readonly total = input.required<number>();

  readonly busy = input(false);

  readonly failed = input(false);

  readonly moreAsked = output<void>();

  protected readonly heading = computed(() => waitingHeading(this.total()));

  protected readonly names = computed(() => waitingNames(this.items(), this.total()));

  protected readonly modelLink = plannerLinks.model;

  protected readonly printsText = printsText;

  protected readonly isDemo = isDemo;

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef);

  private readonly injector = inject(Injector);

  // Set by "Show 24 more": the first row that wasn't there yet.
  private focusFrom: number | null = null;

  constructor() {
    effect(() => {
      const count = this.items().length;
      const from = untracked(() => this.focusFrom);

      if (from === null || count <= from) {
        return;
      }

      this.focusFrom = null;

      afterNextRender(
        () => {
          const links = this.element.nativeElement.querySelectorAll<HTMLElement>('li a');

          links[from]?.focus();
        },
        { injector: this.injector },
      );
    });
  }

  protected showMore(): void {
    this.focusFrom = this.items().length;
    this.moreAsked.emit();
  }
}
