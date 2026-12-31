import { DOCUMENT, NgTemplateOutlet } from '@angular/common';
import {
  Component,
  ElementRef,
  EnvironmentInjector,
  afterEveryRender,
  afterNextRender,
  computed,
  effect,
  forwardRef,
  inject,
  input,
  output,
  untracked,
  viewChild,
} from '@angular/core';

import { ActionsHold } from '../button/actions-hold';
import { Icon } from '../icon/icon';
import { PhoneForm, SurfaceHistory, focusPage } from '../surface';
import { Selection } from './selection';

// A surface that is open takes Escape itself; only then it clears the selection.
const OPEN_SURFACE = '.cdk-overlay-pane, [aria-modal="true"]';

// Toasts lie above the surfaces and stay around; they only take Escape while they have focus.
const TOAST_LAYER = '[data-above-surfaces]';

// Marks the actions that this bar made unavailable, so that only those are given back.
const WAITS_FOR_SELECTION = 'data-nothing-selected';

let nextReasonId = 0;

/**
 * Takes the place of the filters while selecting, and keeps their height. On a phone it sits
 * above the tabs and offers "Actions"; on desktop the action buttons are projected. With nothing
 * selected the actions stay, unavailable but reachable with Tab, and the bar says why.
 *
 * The `floating` form is for a long grid: it lies at the bottom of the window instead of among the
 * filters. On a phone it is a bar with the count on top and the actions at the bottom. Content
 * marked `selectionStart`, such as "Select all", stands next to the count.
 */
@Component({
  selector: 'app-selection-bar',
  imports: [Icon, NgTemplateOutlet],
  providers: [{ provide: ActionsHold, useExisting: forwardRef(() => SelectionBar) }],
  templateUrl: './selection-bar.html',
  host: {
    class: 'block',
    '(focusin)': 'rememberOrigin($event)',
    '(document:keydown.escape)': 'escape($event)',
  },
})
export class SelectionBar implements ActionsHold {
  readonly selection = input.required<Selection>();

  /** `"Selected models"` */
  readonly label = input.required<string>();

  /** `auto` follows the window width. */
  readonly form = input<'auto' | 'desktop' | 'phone' | 'floating'>('auto');

  /** Floating form: why an action is grey, shown in the bar. The action points to `reasonId`. */
  readonly reason = input<string | null>(null);

  /** On a phone: fixed above the tabs. */
  readonly docked = input(true);

  /** The phone's "Actions" button: the caller opens a sheet. */
  readonly actions = output<HTMLElement>();

  protected readonly isEmpty = computed(() => this.selection().count() === 0);

  readonly reasonId = `selection-reason-${nextReasonId++}`;

  /** Read by the `appButton` actions; the other buttons and links are marked below. */
  readonly waitReasonId = computed(() => (this.isEmpty() ? this.reasonId : null));

  /** "Select something first" goes before the reason of one action. */
  protected readonly shownReason = computed(() =>
    this.isEmpty() ? 'Select something first' : this.reason(),
  );

  private readonly document = inject(DOCUMENT);

  private readonly actionsRow = viewChild<ElementRef<HTMLElement>>('actionsRow');

  private readonly region = viewChild.required<ElementRef<HTMLElement>>('region');

  private readonly history = inject(SurfaceHistory);

  private readonly isNarrow = inject(PhoneForm).isPhone;

  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  /** Outlives the bar, which is gone when the focus moves on. */
  private readonly environment = inject(EnvironmentInjector);

  /** The control that had the focus before it entered the bar. */
  private cameFrom: HTMLElement | null = null;

  protected readonly isFloating = computed(() => this.form() === 'floating');

  protected readonly isPhone = computed(() =>
    this.form() === 'auto' || this.isFloating() ? this.isNarrow() : this.form() === 'phone',
  );

  constructor() {
    // Capturing on the bar, so that a click never reaches the handler of an unavailable action.
    this.host.addEventListener(
      'click',
      (event) => {
        if ((event.target as Element).closest(`[${WAITS_FOR_SELECTION}]`)) {
          event.preventDefault();
          event.stopImmediatePropagation();
        }
      },
      { capture: true },
    );

    // The actions belong to the caller's template, so the state of plain ones is set on them.
    afterEveryRender(() => this.markActions());

    // On a phone, Back ends selecting before it leaves the page. An undocked bar is a picture of
    // the bar inside a page, and stays out of the history.
    effect((onCleanup) => {
      if (!this.isPhone() || !this.docked() || !this.selection().selecting()) {
        return;
      }

      const release = untracked(() => this.history.hold(() => this.stop()));

      onCleanup(release);
    });
  }

  /**
   * "Stop selecting" and Escape. The bar goes, so a focus that was in it returns to where it came
   * from, else to the page's heading.
   */
  protected stop(): void {
    const hadFocus = this.host.contains(this.document.activeElement);
    const before = this.cameFrom;
    const document = this.document;

    this.selection().end();

    if (hadFocus) {
      afterNextRender(() => returnFocus(document, before), { injector: this.environment });
    }
  }

  protected rememberOrigin(event: FocusEvent): void {
    const from = event.relatedTarget;

    if (from instanceof HTMLElement && !this.host.contains(from)) {
      this.cameFrom = from;
    }
  }

  /** For whoever opened selecting with a control that is now gone. */
  focus(): void {
    this.region().nativeElement.focus();
  }

  protected openActions(trigger: HTMLElement): void {
    if (!this.isEmpty()) {
      this.actions.emit(trigger);
    }
  }

  private markActions(): void {
    const actions =
      this.actionsRow()?.nativeElement.querySelectorAll(
        'button:not([data-waits-itself]), a:not([data-waits-itself])',
      ) ?? [];

    for (const action of actions) {
      // An action that the caller made unavailable keeps its own reason.
      if (this.isEmpty() && !action.hasAttribute('aria-disabled')) {
        action.setAttribute(WAITS_FOR_SELECTION, '');
        action.setAttribute('aria-disabled', 'true');
        action.setAttribute('aria-describedby', this.reasonId);
      } else if (!this.isEmpty() && action.hasAttribute(WAITS_FOR_SELECTION)) {
        action.removeAttribute(WAITS_FOR_SELECTION);
        action.removeAttribute('aria-disabled');
        action.removeAttribute('aria-describedby');
      }
    }
  }

  protected escape(event: Event): void {
    if (this.selection().selecting() && !event.defaultPrevented && !this.isEscapeTaken()) {
      this.stop();
    }
  }

  private isEscapeTaken(): boolean {
    if (this.document.activeElement?.closest(TOAST_LAYER)) {
      return true;
    }

    const surfaces = [...this.document.querySelectorAll(OPEN_SURFACE)];

    return surfaces.some((surface) => !surface.closest(TOAST_LAYER));
  }
}

/** Only a focus that got lost is moved. */
function returnFocus(document: Document, before: HTMLElement | null): void {
  if (document.activeElement && document.activeElement !== document.body) {
    return;
  }

  if (before?.isConnected) {
    before.focus();
  } else {
    focusPage(document);
  }
}
