import { Overlay, OverlayRef } from '@angular/cdk/overlay';
import { ComponentPortal } from '@angular/cdk/portal';
import { Component, ComponentRef, Injectable, inject, output, signal } from '@angular/core';

const GAP_PX = 6;

const WINDOW_EDGE_PX = 16;

@Component({
  selector: 'app-tooltip-text',
  template: `<span class="tip" role="tooltip">{{ text() }}</span>`,
  host: {
    '(pointerenter)': 'isPointedAt.set(true)',
    '(pointerleave)': 'isPointedAt.set(false); left.emit()',
  },
})
class TooltipText {
  readonly text = signal('');

  readonly isPointedAt = signal(false);

  readonly left = output<void>();
}

/** Shows one tooltip at a time. Use the `appTooltip` directive; surfaces hide it on opening. */
@Injectable({ providedIn: 'root' })
export class Tooltips {
  private readonly overlay = inject(Overlay);

  private overlayRef: OverlayRef | null = null;

  private owner: HTMLElement | null = null;

  private content: ComponentRef<TooltipText> | null = null;

  show(owner: HTMLElement, text: string): void {
    this.hide();

    const below = { originX: 'center', originY: 'bottom', overlayX: 'center' } as const;
    const above = { originX: 'center', originY: 'top', overlayX: 'center' } as const;

    this.overlayRef = this.overlay.create({
      positionStrategy: this.overlay
        .position()
        .flexibleConnectedTo(owner)
        .withPositions([
          { ...below, overlayY: 'top', offsetY: GAP_PX },
          { ...above, overlayY: 'bottom', offsetY: -GAP_PX },
        ])
        .withFlexibleDimensions(false)
        .withViewportMargin(WINDOW_EDGE_PX)
        .withPush(true),
      scrollStrategy: this.overlay.scrollStrategies.close(),
      usePopover: false,
    });
    this.owner = owner;

    const content = this.overlayRef.attach(new ComponentPortal(TooltipText));

    this.content = content;
    content.instance.text.set(text);
    content.instance.left.subscribe(() => this.hide());
    content.changeDetectorRef.detectChanges();

    this.overlayRef.updatePosition();
    this.overlayRef.outsidePointerEvents().subscribe(() => this.hide());
    this.overlayRef.keydownEvents().subscribe((event) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        this.hide();
      }
    });
  }

  /** Without an owner: whichever is shown. */
  hide(owner?: HTMLElement): void {
    if (owner && owner !== this.owner) {
      return;
    }

    this.overlayRef?.dispose();
    this.overlayRef = null;
    this.owner = null;
    this.content = null;
  }

  /** The pointer may move onto the text without closing it. */
  isPointedAt(): boolean {
    return this.content?.instance.isPointedAt() ?? false;
  }
}
