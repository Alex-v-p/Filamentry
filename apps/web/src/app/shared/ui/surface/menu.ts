import {
  Component,
  DestroyRef,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  inject,
  input,
  signal,
} from '@angular/core';
import { CdkTrapFocus, _IdGenerator } from '@angular/cdk/a11y';
import { NgComponentOutlet, NgTemplateOutlet } from '@angular/common';
import { Router } from '@angular/router';

import { PendingSaves } from '../../../core/saves/pending-saves';
import { Icon } from '../icon/icon';
import { Toasts } from '../toast/toasts';
import { nextIndex } from './list-keys';
import { menuSections } from './menu-sections';
import { LateFailure, MenuTicks, enterTicks } from './menu-ticks';
import { MenuContentStep, MenuEntry, MenuItem, MenuStep, MenuTick } from './menu-types';
import { OpenSurface } from './open-surface';

interface OpenStep {
  title: string;
  /** Either tick boxes, or a component of its own. */
  ticks: MenuTicks | null;
  content: MenuContentStep | null;
  /** Position of the item that opened it: the focus returns there. */
  from: number;
}

/** The items of a menu, inside a surface. `openMenu` is the usual way to show one. */
@Component({
  selector: 'app-menu',
  imports: [CdkTrapFocus, Icon, NgComponentOutlet, NgTemplateOutlet],
  templateUrl: './menu.html',
  host: {
    class: 'block',
    '[class.-mx-3]': "surface.form() === 'sheet'",
    '(keydown)': 'handleKey($event)',
    '(focusin)': 'followFocus($event)',
  },
})
export class Menu {
  readonly title = input.required<string>();

  readonly entries = input.required<readonly MenuEntry[]>();

  protected readonly surface = inject(OpenSurface);

  protected readonly openStep = signal<OpenStep | null>(null);

  /** The row that Tab reaches; the arrow keys move it. */
  protected readonly current = signal<number | null>(null);

  protected readonly id = inject(_IdGenerator).getId('menu-');

  protected readonly sections = computed(() => menuSections(this.entries(), this.id));

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  private readonly injector = inject(Injector);

  private readonly router = inject(Router);

  private readonly toasts = inject(Toasts);

  private readonly pending = inject(PendingSaves);

  constructor() {
    const stopGuarding = this.surface.guardClose((reason) => {
      const isOneStepBack = !!this.openStep() && (reason === 'escape' || reason === 'back');

      if (isOneStepBack) {
        this.leaveStep();
      }

      return !isOneStepBack;
    });

    inject(DestroyRef).onDestroy(() => {
      stopGuarding();
      this.openStep()?.ticks?.leave();
    });
  }

  protected async choose(item: MenuItem, position: number, event?: Event): Promise<void> {
    if (item.unavailable) {
      event?.preventDefault();
      return;
    }

    if (item.step) {
      this.enterStep(item.step, position);
      return;
    }

    const isNewTab = event instanceof MouseEvent && (event.ctrlKey || event.metaKey);

    if (item.link && isNewTab) {
      return;
    }

    event?.preventDefault();
    this.surface.close();

    // Going somewhere before the menu is gone would leave its step in the browser history.
    await this.surface.closed;

    if (item.link) {
      await this.router.navigateByUrl(item.link);
    }

    item.run?.();
  }

  protected leaveStep(): void {
    const from = this.openStep()?.from ?? 0;

    this.openStep()?.ticks?.leave();
    this.openStep.set(null);
    this.focusAfterRender(from);
  }

  protected saveTick(ticks: MenuTicks, tick: MenuTick, event: Event): void {
    ticks.change(tick, (event.target as HTMLInputElement).checked);
  }

  protected handleKey(event: KeyboardEvent): void {
    if (event.key === 'Tab' && this.openStep()?.content) {
      // Tab goes round between the fields of the step. Anywhere else in a menu it closes the menu.
      event.stopPropagation();
      return;
    }

    const stops = this.focusStops();
    const focused = stops.indexOf(event.target as HTMLElement);

    if (focused < 0) {
      // A field or button of a step has its own keys.
      return;
    }

    // A tick box knows only Space by itself.
    if (event.key === 'Enter' && event.target instanceof HTMLInputElement) {
      event.preventDefault();
      event.target.click();
      return;
    }

    if (event.key === ' ') {
      // Buttons and tick boxes know Space by themselves, links don't.
      if (event.target instanceof HTMLAnchorElement) {
        event.preventDefault();
        event.target.click();
      }

      return;
    }

    const next = nextIndex(event, focused, stops.map(labelOf));

    if (next !== null) {
      event.preventDefault();
      stops[next].focus();
    }
  }

  protected followFocus(event: FocusEvent): void {
    const position = this.focusStops().indexOf(event.target as HTMLElement);

    if (position >= 0) {
      this.current.set(position);
    }
  }

  protected isTabStop(position: number, isFirstFocus: boolean): boolean {
    const current = this.current();

    return current === null ? isFirstFocus : current === position;
  }

  private enterStep(step: MenuStep, from: number): void {
    const isContent = 'content' in step;

    // An action of a tick step can open another step: its failures are reported in a toast then.
    this.openStep()?.ticks?.leave();

    this.openStep.set({
      title: step.title,
      ticks: isContent
        ? null
        : enterTicks(step, this.pending, (failure) => this.reportLateFailure(failure)),
      content: isContent ? step : null,
      from,
    });
    this.focusAfterRender(0);
  }

  /** The step or the whole menu is gone by now. */
  private reportLateFailure({ text, tryAgain }: LateFailure): void {
    this.toasts.error(text, {
      action: { label: 'Try again', run: tryAgain },
      about: this.surface.origin ?? undefined,
    });
  }

  private focusAfterRender(position: number): void {
    afterNextRender(() => this.focusStops()[position]?.focus(), { injector: this.injector });
  }

  private focusStops(): HTMLElement[] {
    return [...this.element.querySelectorAll<HTMLElement>('[data-menu-stop]')];
  }
}

function labelOf(element: HTMLElement): string {
  return element.dataset['menuStop'] ?? '';
}
