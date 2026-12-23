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
import { _IdGenerator } from '@angular/cdk/a11y';
import { NgTemplateOutlet } from '@angular/common';
import { Router } from '@angular/router';

import { Icon } from '../icon/icon';
import { nextIndex } from './list-keys';
import { MenuTicks } from './menu-ticks';
import { MenuEntry, MenuItem, MenuStep, MenuTick } from './menu-types';
import { OpenSurface } from './open-surface';

interface OpenStep {
  step: MenuStep;
  ticks: MenuTicks;
  /** Position of the item that opened it: the focus returns there. */
  from: number;
}

/** The items of a menu, inside a surface. `openMenu` is the usual way to show one. */
@Component({
  selector: 'app-menu',
  imports: [Icon, NgTemplateOutlet],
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

  protected readonly rows = computed(() => {
    let position = 0;
    let groupId: string | null = null;
    const chosen = this.items().findIndex((item) => item.chosen);
    const first = Math.max(0, chosen);

    return this.entries().map((entry, index) => {
      if (entry === 'separator') {
        return { kind: 'separator' as const };
      }

      if ('group' in entry) {
        groupId = `${this.id}-group-${index}`;

        return { kind: 'group' as const, id: groupId, text: entry.group };
      }

      const row = {
        kind: 'item' as const,
        item: entry,
        position,
        isFirstFocus: position === first,
        hint: typeof entry.unavailable === 'string' ? entry.unavailable : entry.hint,
        hintId: `${this.id}-hint-${index}`,
        reasonId: reasonId(entry, `${this.id}-hint-${index}`, groupId),
      };

      position += 1;

      return row;
    });
  });

  private readonly items = computed(() =>
    this.entries().filter(
      (entry): entry is MenuItem => entry !== 'separator' && !('group' in entry),
    ),
  );

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  private readonly injector = inject(Injector);

  private readonly router = inject(Router);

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
      this.openStep()?.ticks.flush();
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

    this.openStep()?.ticks.flush();
    this.openStep.set(null);
    this.focusAfterRender(from);
  }

  protected saveTick(ticks: MenuTicks, tick: MenuTick, event: Event): void {
    ticks.change(tick, (event.target as HTMLInputElement).checked);
  }

  protected handleKey(event: KeyboardEvent): void {
    const stops = this.focusStops();
    const focused = stops.indexOf(event.target as HTMLElement);

    // A tick box knows only Space by itself.
    if (event.key === 'Enter' && event.target instanceof HTMLInputElement) {
      event.preventDefault();
      event.target.click();
      return;
    }

    if (event.key === ' ') {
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
    this.openStep.set({ step, ticks: new MenuTicks(step), from });
    this.focusAfterRender(0);
  }

  private focusAfterRender(position: number): void {
    afterNextRender(() => this.focusStops()[position]?.focus(), { injector: this.injector });
  }

  private focusStops(): HTMLElement[] {
    return [...this.element.querySelectorAll<HTMLElement>('[data-menu-stop]')];
  }
}

/** The element that says why an item can't be used: its own second line, or the group title. */
function reasonId(item: MenuItem, hintId: string, groupId: string | null): string | null {
  if (!item.unavailable) {
    return null;
  }

  return item.unavailable === true ? groupId : hintId;
}

function labelOf(element: HTMLElement): string {
  return element.dataset['menuStop'] ?? '';
}
