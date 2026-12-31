import { Signal, signal } from '@angular/core';

import type { ViewerEngine } from '../../../shared/viewer/viewer-engine';
import type { ViewShape } from './view-source';
import { shapesOf } from './view-text';

export interface ShapesInViewOptions {
  viewer: () => ViewerEngine | null;

  /** Object keys when the page holds the choice, `undefined` when the view does. */
  chosenByPage: () => readonly string[] | null | undefined;

  /** Told of every change of the choice, also when the chosen shape is gone. */
  onChosen: (shape: ViewShape | null) => void;
}

/** The shapes that are in the view now, and which one is chosen. */
export class ShapesInView {
  readonly all: Signal<readonly ViewShape[]>;

  readonly isOneOfEach: Signal<boolean>;

  private readonly shapes = signal<readonly ViewShape[]>([]);

  private readonly oneOfEach = signal(false);

  constructor(private readonly options: ShapesInViewOptions) {
    this.all = this.shapes.asReadonly();
    this.isOneOfEach = this.oneOfEach.asReadonly();
  }

  get chosen(): ViewShape | null {
    return this.shapes().find((shape) => shape.isHighlighted) ?? null;
  }

  /** The same shape again takes the choice back. */
  choose(id: string | null): void {
    const wanted = this.shapes().find((shape) => shape.id === id) ?? null;

    // With one shape there is nothing to choose.
    if (wanted && this.shapes().length < 2) {
      return;
    }

    const next = wanted?.isHighlighted ? null : wanted;

    if (this.options.chosenByPage() === undefined) {
      this.options.viewer()?.highlight(next ? [next.id] : []);
      this.refresh();
    } else if (next || this.chosen) {
      this.options.onChosen(next);
    }
  }

  /** Reads them again, after a new mesh or another way of showing it. */
  refresh(): void {
    const viewer = this.options.viewer();

    if (!viewer) {
      this.forget();
      return;
    }

    const keys = this.options.chosenByPage();

    if (keys !== undefined) {
      const ids = viewer
        .components()
        .filter(({ objectKey }) => objectKey !== null && keys?.includes(objectKey))
        .map(({ id }) => id);

      viewer.highlight(ids, { fadesOthers: true });
    }

    this.replace(shapesOf(viewer.components()));
    this.oneOfEach.set(viewer.showsOneOfEach());

    if (keys?.length && !this.chosen) {
      this.options.onChosen(null);
    }
  }

  /** The mesh is gone. A choice of the page stays, for the next mesh of the file. */
  forget(): void {
    this.replace([]);
    this.oneOfEach.set(false);
  }

  private replace(shapes: readonly ViewShape[]): void {
    const before = this.chosen;

    this.shapes.set(shapes);

    const after = this.chosen;

    if (this.options.chosenByPage() !== undefined || after?.id === before?.id) {
      return;
    }

    if (!after) {
      // A shape that comes back later doesn't come back chosen.
      this.options.viewer()?.highlight([]);
    }

    this.options.onChosen(after);
  }
}
