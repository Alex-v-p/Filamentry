import {
  DestroyRef,
  ElementRef,
  Signal,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';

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

  /**
   * The canvas to draw on now. `null` from `startAfresh` until the template has put a new one in its
   * place: the old one is still in the page then, but its context is gone for good.
   */
  readonly canvas: Signal<HTMLCanvasElement | null>;

  private readonly webGl = signal(true);

  private readonly contextLost = signal(false);

  private readonly lines = signal<readonly DimensionLine[]>([]);

  private readonly canvases = signal(1);

  private readonly retiredCanvas = signal<HTMLCanvasElement | null>(null);

  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  private readonly openViewer = inject(OPEN_VIEWER);

  private readonly theme = inject(ThemeService).theme;

  private viewer: ViewerEngine | null = null;

  private openedCanvas: HTMLCanvasElement | null = null;

  /** This browser can show 3D, whatever it answers later. */
  private hasShown3d = false;

  private opening: Promise<ViewerEngine | null> = Promise.resolve(null);

  private isDestroyed = false;

  constructor(
    private readonly canvasInPage: Signal<ElementRef<HTMLCanvasElement> | undefined>,
    private readonly onPick: (id: string | null) => void = () => undefined,
  ) {
    this.hasWebGl = this.webGl.asReadonly();
    this.isContextLost = this.contextLost.asReadonly();
    this.dimensionLines = this.lines.asReadonly();
    this.canvasNumber = this.canvases.asReadonly();

    this.canvas = computed(() => {
      const canvas = this.canvasInPage()?.nativeElement ?? null;

      return canvas === this.retiredCanvas() ? null : canvas;
    });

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

  /**
   * Opens the viewer on `canvas()`, or gives the one that is open there. Resolves with `null` when
   * there is no canvas now, when it gets no context, or when the component has gone.
   */
  async open(): Promise<ViewerEngine | null> {
    const canvas = this.canvas();

    if (!canvas) {
      return null;
    }

    if (canvas !== this.openedCanvas) {
      this.close();
      this.openedCanvas = canvas;
      this.opening = this.start(canvas);

      // Without the code of the viewer, which didn't download, the next attempt starts afresh.
      this.opening.catch(() => {
        if (canvas === this.openedCanvas) {
          this.openedCanvas = null;
        }
      });
    }

    return this.opening;
  }

  /** After a lost context: frees the old one and asks for a new canvas. */
  startAfresh(): void {
    this.close();
    this.retiredCanvas.set(this.canvasInPage()?.nativeElement ?? null);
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

    // First of all, because the answer for an earlier canvas says nothing about this one.
    if (this.isDestroyed || canvas !== this.openedCanvas) {
      if (started.kind === 'ready') {
        started.viewer.dispose();
      }

      return null;
    }

    if (started.kind === 'webgl_unavailable') {
      // After a loss a browser may refuse for a while. That can be tried again.
      if (this.hasShown3d) {
        this.contextLost.set(true);
      } else {
        this.webGl.set(false);
      }

      return null;
    }

    this.hasShown3d = true;
    this.viewer = started.viewer;

    return started.viewer;
  }

  private close(): void {
    this.viewer?.dispose();
    this.viewer = null;
    this.openedCanvas = null;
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
