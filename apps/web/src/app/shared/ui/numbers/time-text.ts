import { Overlay, OverlayRef } from '@angular/cdk/overlay';
import { TemplatePortal } from '@angular/cdk/portal';
import {
  Component,
  DestroyRef,
  ElementRef,
  TemplateRef,
  ViewContainerRef,
  booleanAttribute,
  computed,
  inject,
  input,
  viewChild,
} from '@angular/core';

import { Clock } from '../../../core/format/clock';
import { ServerClock } from '../../../core/format/server-clock';
import { TimeStyle, formatWhen } from './times';

const GAP_PX = 6;

const WINDOW_EDGE_PX = 16;

/** Time to move the pointer over the gap onto the text, which keeps it open. */
const LEAVE_DELAY_MS = 100;

let nextTipId = 0;

/**
 * A moment that keeps ticking. A relative one can get focus and then, like on hover, shows the
 * full date and time; not on touch. Escape hides that again.
 *
 * Stopgap: to be replaced by the shared tooltip of the surfaces. It is an overlay, because tables
 * and panels would cut it off.
 */
@Component({
  selector: 'app-time',
  template: `
    @if (when(); as when) {
      @if (when.isRelative) {
        <span
          #target
          class="inline-block"
          tabindex="0"
          [attr.aria-describedby]="tipId"
          (pointerdown)="pointerDown($event)"
          (pointerenter)="pointerEntered($event)"
          (pointerleave)="pointerLeft()"
          (focus)="focused()"
          (blur)="blurred()"
          (keydown.escape)="hideOnEscape($event)"
        >
          <time [attr.datetime]="value()">{{ when.text }}</time>

          <span hidden [id]="tipId">{{ when.full }}</span>
        </span>

        <ng-template #tip>
          <span
            class="tip"
            role="tooltip"
            (pointerenter)="keepOpen()"
            (pointerleave)="pointerLeft()"
            >{{ when.full }}</span
          >
        </ng-template>
      } @else {
        <time [attr.datetime]="value()">{{ when.text }}</time>
      }
    } @else {
      <span class="m">Unknown</span>
    }
  `,
})
export class TimeText {
  readonly value = input.required<string | null | undefined>();

  readonly timeStyle = input<TimeStyle>('recent');

  readonly expected = input(false, { transform: booleanAttribute });

  readonly withTime = input(false, { transform: booleanAttribute });

  protected readonly tipId = `time-tip-${nextTipId++}`;

  private readonly target = viewChild<ElementRef<HTMLElement>>('target');

  private readonly tip = viewChild<TemplateRef<unknown>>('tip');

  private readonly clock = inject(Clock);

  private readonly serverClock = inject(ServerClock);

  private readonly overlay = inject(Overlay);

  private readonly viewContainer = inject(ViewContainerRef);

  private overlayRef: OverlayRef | null = null;

  private leaveTimer: ReturnType<typeof setTimeout> | undefined;

  private isTouched = false;

  private hasFocus = false;

  protected readonly when = computed(() =>
    formatWhen(this.value(), this.clock.now() + this.serverClock.offsetMs(), {
      style: this.timeStyle(),
      expected: this.expected(),
      withTime: this.withTime(),
    }),
  );

  constructor() {
    inject(DestroyRef).onDestroy(() => this.hide());
  }

  protected pointerDown(event: PointerEvent): void {
    this.isTouched = event.pointerType === 'touch';
  }

  protected pointerEntered(event: PointerEvent): void {
    if (event.pointerType !== 'touch') {
      this.show();
    }
  }

  protected pointerLeft(): void {
    this.keepOpen();

    // Whoever has the focus keeps reading it.
    if (!this.hasFocus) {
      this.leaveTimer = setTimeout(() => this.hide(), LEAVE_DELAY_MS);
    }
  }

  protected keepOpen(): void {
    clearTimeout(this.leaveTimer);
  }

  /** A tap focuses too, and tooltips are not shown on touch. */
  protected focused(): void {
    if (!this.isTouched) {
      this.hasFocus = true;
      this.show();
    }
  }

  protected blurred(): void {
    this.hasFocus = false;
    this.isTouched = false;
    this.hide();
  }

  protected hideOnEscape(event: Event): void {
    // Only the tooltip closes; a drawer around it stays.
    if (this.overlayRef) {
      event.preventDefault();
      event.stopPropagation();
      this.hide();
    }
  }

  private show(): void {
    this.keepOpen();

    const target = this.target();
    const tip = this.tip();

    if (this.overlayRef || !target || !tip) {
      return;
    }

    const start = { originX: 'start', overlayX: 'start' } as const;
    const position = this.overlay
      .position()
      .flexibleConnectedTo(target)
      .withPositions([
        { ...start, originY: 'top', overlayY: 'bottom', offsetY: -GAP_PX },
        { ...start, originY: 'bottom', overlayY: 'top', offsetY: GAP_PX },
      ])
      .withFlexibleDimensions(false)
      .withViewportMargin(WINDOW_EDGE_PX)
      .withPush(true);

    this.overlayRef = this.overlay.create({
      positionStrategy: position,
      scrollStrategy: this.overlay.scrollStrategies.reposition(),
      // Surfaces and toasts are ordered by z-index, not by the browser's top layer.
      usePopover: false,
    });
    this.overlayRef.attach(new TemplatePortal(tip, this.viewContainer)).detectChanges();
    this.overlayRef.updatePosition();

    // For a tooltip that was opened by hovering, where the focus is somewhere else.
    this.overlayRef.keydownEvents().subscribe((event) => {
      if (event.key === 'Escape') {
        this.hideOnEscape(event);
      }
    });
  }

  private hide(): void {
    this.keepOpen();
    this.overlayRef?.dispose();
    this.overlayRef = null;
  }
}
