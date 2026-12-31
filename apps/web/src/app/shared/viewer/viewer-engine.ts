/**
 * The 3D viewer, without Angular. Draws only when something changed, and never in a hidden tab,
 * because it only draws in animation frames. Load it through `openViewer`, so that three.js is
 * fetched when a model is first shown.
 */

import { DirectionalLight, HemisphereLight, Scene, Vector3, WebGLRenderer } from 'three';

import { CameraRig, FreeView } from './camera-rig';
import { dimensionLines } from './dimension-lines';
import { Motion } from './motion';
import { PointerPicks } from './pointer-picks';
import { disposeTree, parseModel } from './scene-model';
import { SLOTS, Slot, Stage } from './stage';
import { viewports } from './view-math';
import type {
  CompareMode,
  MeshComponent,
  MeshInfo,
  NamedView,
  Presentation,
  ViewerColors,
  ViewerOptions,
} from './viewer-types';

/** The part of `WebGLRenderer` the engine uses; tests pass a stand-in. */
export type ViewerRenderer = Pick<
  WebGLRenderer,
  | 'setSize'
  | 'setPixelRatio'
  | 'setViewport'
  | 'setScissor'
  | 'setScissorTest'
  | 'setClearColor'
  | 'render'
  | 'dispose'
  | 'forceContextLoss'
>;

export type ViewerStart = { kind: 'ready'; viewer: ViewerEngine } | { kind: 'webgl_unavailable' };

export function createViewer(canvas: HTMLCanvasElement, options: ViewerOptions): ViewerStart {
  let renderer: WebGLRenderer;

  try {
    renderer = new WebGLRenderer({ canvas, antialias: true, alpha: true });
  } catch {
    return { kind: 'webgl_unavailable' };
  }

  return { kind: 'ready', viewer: new ViewerEngine(canvas, renderer, options) };
}

export class ViewerEngine {
  private readonly scene = new Scene();

  private readonly stage: Stage;

  private readonly motion: Motion;

  private readonly rig: CameraRig;

  private readonly picks: PointerPicks;

  /** Raised per load, so that a slow, older file cannot replace a newer one. */
  private readonly generations: Record<Slot, number> = { primary: 0, comparison: 0 };

  private readonly resizeObserver: ResizeObserver | null = null;

  /** Between two models side by side, in pixels. */
  private gap = 0;

  private width = 1;

  private height = 1;

  private frame: number | null = null;

  /** Dimension lines are on the screen, so they have to be taken away once. */
  private showsLines = false;

  private isContextLost = false;

  private disposed = false;

  constructor(
    private readonly canvas: HTMLCanvasElement,
    private readonly renderer: ViewerRenderer,
    private readonly options: ViewerOptions,
  ) {
    this.stage = new Stage(this.scene, options.colors);
    this.motion = new Motion(options.mayAnimate ?? (() => false));
    this.rig = new CameraRig(canvas, this.motion, () => this.freeView(), this.requestRender);
    this.scene.add(this.rig.camera, new HemisphereLight(0xffffff, 0x666666, 1.4));
    this.lightFromTheViewer();

    this.picks = new PointerPicks(canvas, {
      model: () => this.stage.single,
      camera: this.rig.camera,
      onPick: (id) => this.options.onPick?.(id),
      onHover: (id) => this.hover(id),
      wantsHover: () => this.stage.measuresOnePiece(),
    });

    canvas.addEventListener('webglcontextlost', this.onContextLost);
    canvas.addEventListener('webglcontextrestored', this.onContextRestored);

    if (typeof ResizeObserver !== 'undefined') {
      this.resizeObserver = new ResizeObserver(() => this.measure());
      this.resizeObserver.observe(canvas);
    }

    // The page shows through.
    this.renderer.setClearColor(0x000000, 0);
    this.measure();
  }

  /**
   * A soft light that moves with the camera, from above the owner's shoulder. It sets the faces of a
   * shape apart and gives black filament, which reflects almost nothing else, its highlights.
   */
  private lightFromTheViewer(): void {
    const light = new DirectionalLight(0xffffff, 1.2);

    light.position.set(1, 2, 2);
    this.rig.camera.add(light, light.target);
  }

  /** Resolves with `null` when a newer load, `clear` or `dispose` made this one pointless. */
  load(data: ArrayBuffer): Promise<MeshInfo | null> {
    return this.loadInto('primary', data);
  }

  loadComparison(data: ArrayBuffer): Promise<MeshInfo | null> {
    return this.loadInto('comparison', data);
  }

  /** Frees one model, or both. The view itself can take new ones. */
  clear(slots: readonly Slot[] = SLOTS): void {
    this.motion.finish();

    for (const slot of slots) {
      this.generations[slot]++;
      this.stage.remove(slot);
    }

    this.requestRender();
  }

  /** Both models keep their own factor, so that inches beside millimetres have their true size. */
  present(presentation: Presentation, comparisonFactor: number | null = null): void {
    const before = this.stage.presentation;
    const isSamePlace =
      before.factor === presentation.factor &&
      this.stage.comparisonFactor === comparisonFactor &&
      JSON.stringify([before.layout, before.shown]) ===
        JSON.stringify([presentation.layout, presentation.shown]);

    this.stage.presentation = presentation;
    this.stage.comparisonFactor = comparisonFactor;

    if (!isSamePlace) {
      this.place({ isAnimated: true });
    } else if (
      before.dimensions !== presentation.dimensions ||
      before.roomBelow !== presentation.roomBelow
    ) {
      this.rig.setBounds(this.stage.bounds());

      // The lines need room, but never pull the owner away from what he looks at.
      if (!this.rig.isMovedByOwner) {
        this.rig.fit();
      }
    }

    this.paint();
  }

  /**
   * Side by side, each model stands in its own area with `gap` pixels between them. In every other
   * mode their lowest left front corners lie on each other.
   */
  setCompareMode(mode: CompareMode, gap = 0): void {
    const wasSideBySide = this.stage.compareMode === 'side_by_side';

    this.stage.compareMode = mode;
    this.gap = gap;

    // From one to the other in the overlay nothing moves, so that the difference is easy to see.
    if (wasSideBySide !== (mode === 'side_by_side')) {
      this.place({ isAnimated: false });
    }

    this.paint();
  }

  /** 0 is the first model, 100 the second one. */
  setStandsOut(value: number): void {
    this.stage.standsOut = value;
    this.paint();
  }

  setColors(colors: ViewerColors): void {
    this.stage.colors = colors;
    this.paint();
  }

  /** The shapes that take part in the present layout. */
  components(): MeshComponent[] {
    return this.stage.placedComponents();
  }

  setVisible(id: string, visible: boolean): void {
    this.stage.components.setVisible(id, visible);
    this.paint();
  }

  showAll(): void {
    this.stage.components.showAll();
    this.paint();
  }

  /** Marks these shapes: with a colour, or by letting all others fade. */
  highlight(ids: readonly string[], { fadesOthers = false } = {}): void {
    this.stage.components.highlight(ids);
    this.stage.fadesOthers = fadesOthers;
    this.paint();
  }

  showsOneOfEach(): boolean {
    return this.stage.isOneOfEach;
  }

  /** Brings everything into view without turning the camera. */
  fit(): void {
    this.rig.fit();
  }

  view(name: NamedView): void {
    this.rig.view(name);
  }

  resetView(): void {
    this.rig.view('iso');
  }

  /** Above 1 comes closer, for the plus and minus keys. */
  zoomBy(factor: number): void {
    this.rig.zoomBy(factor);
  }

  /** For the arrow keys. */
  rotateBy(azimuthRadians: number, elevationRadians: number): void {
    this.rig.rotateBy(azimuthRadians, elevationRadians);
  }

  /** Moves the view by fractions of the visible height. */
  panBy(rightFraction: number, upFraction: number): void {
    this.rig.panBy(rightFraction, upFraction);
  }

  resize(width: number, height: number, pixelRatio: number): void {
    // A hidden canvas has no size; keep the last one.
    if (width <= 0 || height <= 0) {
      return;
    }

    this.width = width;
    this.height = height;
    this.renderer.setPixelRatio(Math.min(pixelRatio, 2));
    this.renderer.setSize(width, height, false);

    // A new shape, such as a turned phone or a canvas first shown, must not crop the model.
    if (!this.rig.isMovedByOwner) {
      this.rig.jumpToFit();
    }

    this.requestRender();
  }

  dispose(): void {
    if (this.disposed) {
      return;
    }

    this.clear();
    this.disposed = true;

    if (this.frame !== null) {
      cancelAnimationFrame(this.frame);
    }

    this.resizeObserver?.disconnect();
    this.canvas.removeEventListener('webglcontextlost', this.onContextLost);
    this.canvas.removeEventListener('webglcontextrestored', this.onContextRestored);
    this.picks.dispose();
    this.rig.dispose();
    this.renderer.dispose();
    this.renderer.forceContextLoss();
  }

  private async loadInto(slot: Slot, data: ArrayBuffer): Promise<MeshInfo | null> {
    const generation = ++this.generations[slot];
    const model = await parseModel(data);

    if (this.disposed || generation !== this.generations[slot]) {
      disposeTree(model.group);
      return null;
    }

    const isBesideAnother = SLOTS.some((other) => other !== slot && this.stage.has(other));

    // It must not go on moving pieces that are gone.
    this.motion.cancel();
    this.stage.remove(slot);
    this.stage.add(slot, model);

    this.place({ isAnimated: false });
    this.paint();

    // The owner may be looking at the other model already, from a side he chose himself.
    if (!isBesideAnother) {
      this.rig.jumpTo('iso');
    }

    return model.info;
  }

  /** Puts every piece where the layout wants it and brings all of it into view. */
  private place({ isAnimated }: { isAnimated: boolean }): void {
    // The pieces start from where they are, so whatever still moves ends first.
    this.motion.finish();

    const movePieces = this.stage.arrange();

    this.rig.setBounds(this.stage.bounds());

    if (isAnimated) {
      const turnCamera = this.rig.fitting();

      this.motion.run((progress) => {
        movePieces(progress);
        turnCamera(progress);
      });
    } else {
      movePieces(1);
      this.rig.jumpToFit();
    }
  }

  private paint(): void {
    this.stage.paint();
    this.requestRender();
  }

  /** Of the area one model is drawn in, what the buttons leave free. */
  private freeView(): FreeView {
    const [area] = viewports(this.width, this.height, this.stage.compareMode, this.gap);
    const freeHeight = area.height - this.roomBelow();

    return { aspect: area.width / freeHeight, heightShare: freeHeight / area.height };
  }

  /** Never more than a third, or a low view would have no place left for the model. */
  private roomBelow(): number {
    return Math.min(this.stage.presentation.roomBelow, this.height / 3);
  }

  private measure(): void {
    this.resize(this.canvas.clientWidth, this.canvas.clientHeight, window.devicePixelRatio);
  }

  private readonly requestRender = (): void => {
    if (this.frame === null && !this.disposed) {
      this.frame = requestAnimationFrame(() => this.render());
    }
  };

  private render(): void {
    this.frame = null;

    if (this.isContextLost) {
      return;
    }

    const areas = viewports(this.width, this.height, this.stage.compareMode, this.gap);

    this.renderer.setScissorTest(areas.length > 1);

    areas.forEach((area, index) => {
      this.stage.showForArea(index);
      this.rig.camera.aspect = area.width / area.height;

      // Moves the middle of the picture up, to the middle of what is free.
      this.rig.camera.setViewOffset(
        area.width,
        area.height,
        0,
        this.roomBelow() / 2,
        area.width,
        area.height,
      );
      this.renderer.setViewport(area.x, area.y, area.width, area.height);
      this.renderer.setScissor(area.x, area.y, area.width, area.height);
      this.renderer.render(this.scene, this.rig.camera);
    });

    this.reportLines();
  }

  private hover(id: string | null): void {
    if (this.stage.hovered !== id) {
      this.stage.hovered = id;
      this.requestRender();
    }
  }

  /** The lines follow the camera, so they are worked out again with every picture. */
  private reportLines(): void {
    const boxes = this.stage.measuredBoxes();

    if (!boxes.length && !this.showsLines) {
      return;
    }

    const camera = this.rig.camera;
    const { x, y, z } = camera.position;

    this.showsLines = boxes.length > 0;
    this.options.onDimensions?.(
      dimensionLines(boxes, [x, y, z], (point) => {
        const seen = new Vector3(...point).project(camera);

        return seen.z > 1
          ? null
          : { x: ((seen.x + 1) / 2) * this.width, y: ((1 - seen.y) / 2) * this.height };
      }),
    );
  }

  private readonly onContextLost = (event: Event): void => {
    // Without this the browser never gives the context back.
    event.preventDefault();
    this.isContextLost = true;
    this.options.onContextLost?.();
  };

  private readonly onContextRestored = (): void => {
    this.isContextLost = false;
    this.options.onContextRestored?.();
    this.requestRender();
  };
}
