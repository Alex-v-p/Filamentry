/** Tells a click on a shape from the start of turning the view. */

import { Camera, Raycaster, Vector2 } from 'three';

import type { SceneModel } from './scene-model';

/** A finger or a hand is never quite still. */
const CLICK_SLACK_PX = 5;

export interface PointerPicksOptions {
  model: () => SceneModel | null;
  camera: Camera;
  onPick: (id: string | null) => void;
  /** Only asked for while something is measured under the pointer. */
  onHover: (id: string | null) => void;
  wantsHover: () => boolean;
}

export class PointerPicks {
  private readonly raycaster = new Raycaster();

  private pressedAt: { x: number; y: number } | null = null;

  constructor(
    private readonly canvas: HTMLCanvasElement,
    private readonly options: PointerPicksOptions,
  ) {
    canvas.addEventListener('pointerdown', this.onDown);
    canvas.addEventListener('pointermove', this.onMove);
    canvas.addEventListener('pointerup', this.onUp);
    canvas.addEventListener('pointerleave', this.onLeave);
  }

  dispose(): void {
    this.canvas.removeEventListener('pointerdown', this.onDown);
    this.canvas.removeEventListener('pointermove', this.onMove);
    this.canvas.removeEventListener('pointerup', this.onUp);
    this.canvas.removeEventListener('pointerleave', this.onLeave);
  }

  private readonly onDown = (event: PointerEvent): void => {
    // A second finger or the right button moves the view.
    const canClick = event.isPrimary && event.button === 0;

    this.pressedAt = canClick ? { x: event.clientX, y: event.clientY } : null;
  };

  private readonly onMove = (event: PointerEvent): void => {
    if (event.buttons === 0 && event.pointerType === 'mouse' && this.options.wantsHover()) {
      this.options.onHover(this.shapeAt(event));
    }
  };

  private readonly onUp = (event: PointerEvent): void => {
    const start = this.pressedAt;

    this.pressedAt = null;

    if (
      start &&
      Math.hypot(event.clientX - start.x, event.clientY - start.y) <= CLICK_SLACK_PX &&
      this.options.model()
    ) {
      this.options.onPick(this.shapeAt(event));
    }
  };

  private readonly onLeave = (): void => {
    if (this.options.wantsHover()) {
      this.options.onHover(null);
    }
  };

  private shapeAt(event: PointerEvent): string | null {
    const model = this.options.model();
    const area = this.canvas.getBoundingClientRect();

    if (!model || !area.width || !area.height) {
      return null;
    }

    const place = new Vector2(
      ((event.clientX - area.left) / area.width) * 2 - 1,
      1 - ((event.clientY - area.top) / area.height) * 2,
    );

    this.raycaster.setFromCamera(place, this.options.camera);

    const seen = model.components.filter(({ object }) => object.visible);
    const hits = this.raycaster.intersectObjects(
      seen.map(({ object }) => object),
      true,
    );
    const hit = hits[0]?.object;
    const component = seen.find(({ object }) => {
      let isInside = false;

      object.traverse((child) => {
        isInside ||= child === hit;
      });

      return isInside;
    });

    return component?.id ?? null;
  }
}
