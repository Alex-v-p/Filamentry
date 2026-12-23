import { DestroyRef, ElementRef, Signal, effect, inject, signal, untracked } from '@angular/core';

import { ThemeService } from '../../core/preferences/theme';
import type { DimensionLine } from './dimension-lines';
import { OPEN_VIEWER } from './open-viewer';
import type { ViewerEngine } from './viewer-engine';
import type { ViewerColors } from './viewer-types';

/**
 * The one viewer of a component and its graphics context. It opens on first use, follows the theme,
 * and is freed with the component. Call in an injection context.
 */
export class ViewerSession {
  readonly hasWebGl: Signal<boolean>;

  readonly isContextLost: Signal<boolean>;

  readonly dimensionLines: Signal<readonly DimensionLine[]>;

  /** Draw the canvas anew when this changes: a canvas never gets a second context. */
  readonly canvasNumber: Signal<number>;

  private readonly webGl = signal(true);

  private readonly contextLost = signal(false);

  private readonly lines = signal<readonly DimensionLine[]>([]);

  private readonly canvases = signal(1);

  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  private readonly openViewer = inject(OPEN_VIEWER);

  private readonly theme = inject(ThemeService).theme;

  private viewer: ViewerEngine | null = null;

  private canvas: HTMLCanvasElement | null = null;

  private opening: Promise<ViewerEngine | null> = Promise.resolve(null);

  private isDestroyed = false;

  constructor(private readonly onPick: (id: string | null) => void = () => undefined) {
    this.hasWebGl = this.webGl.asReadonly();
    this.isContextLost = this.contextLost.asReadonly();
    this.dimensionLines = this.lines.asReadonly();
    this.canvasNumber = this.canvases.asReadonly();

    effect(() => {
      this.theme();
      untracked(() => this.viewer?.setColors(this.readColors()));
    });

    inject(DestroyRef).onDestroy(() => {
      this.isDestroyed = true;
      this.close();
    });
  }

  /** The viewer, once it is open. */
  get current(): ViewerEngine | null {
    return this.viewer;
  }

  /** Resolves with `null` when this browser can't show 3D, or the component has gone. */
  open(canvas: HTMLCanvasElement): Promise<ViewerEngine | null> {
    if (canvas !== this.canvas) {
      this.close();
      this.canvas = canvas;
      this.opening = this.start(canvas);

      // Without the code of the viewer, which didn't download, the next attempt starts afresh.
      this.opening.catch(() => {
        this.canvas = null;
      });
    }

    return this.opening;
  }

  /** After a lost context: frees the old one and asks for a new canvas. */
  startAfresh(): void {
    this.close();
    this.canvases.update((number) => number + 1);
  }

  private async start(canvas: HTMLCanvasElement): Promise<ViewerEngine | null> {
    const started = await this.openViewer(canvas, {
      colors: this.readColors(),
      mayAnimate: () => window.matchMedia?.('(prefers-reduced-motion: no-preference)').matches,
      onContextLost: () => this.contextLost.set(true),
      onContextRestored: () => this.contextLost.set(false),
      onPick: this.onPick,
      onDimensions: (lines) => this.lines.set(lines),
    });

    if (started.kind === 'webgl_unavailable') {
      this.webGl.set(false);
      return null;
    }

    if (this.isDestroyed || canvas !== this.canvas) {
      started.viewer.dispose();
      return null;
    }

    this.viewer = started.viewer;

    return started.viewer;
  }

  private close(): void {
    this.viewer?.dispose();
    this.viewer = null;
    this.canvas = null;
    this.contextLost.set(false);
    this.lines.set([]);
  }

  private readColors(): ViewerColors {
    const style = getComputedStyle(this.host);
    const token = (name: string) => style.getPropertyValue(name).trim();

    // A preview stands on a light grey in one theme and on a mid grey in the other: the model is
    // darker than both.
    const model = token(this.theme() === 'dark' ? '--line' : '--ink-2');

    return { model, highlight: token('--focus'), holes: token('--bad') };
  }
}
