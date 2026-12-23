/**
 * The 3D viewer, without Angular. Draws only when something changed. Load it through
 * `openViewer`, so that three.js is fetched when a model is first shown.
 */

import { Box3, Color, HemisphereLight, Scene, WebGLRenderer } from 'three';

import { CameraRig } from './camera-rig';
import { ComponentState } from './component-state';
import { SceneModel, disposeTree, parseModel } from './scene-model';
import { viewports } from './view-math';
import type {
  CompareMode,
  MeshComponent,
  MeshFormat,
  MeshInfo,
  NamedView,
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

type Slot = 'primary' | 'comparison';

const OVERLAY_OPACITY = 0.45;

export class ViewerEngine {
  private readonly scene = new Scene();

  private readonly rig: CameraRig;

  private readonly componentState = new ComponentState();

  private readonly models: Record<Slot, SceneModel | null> = { primary: null, comparison: null };

  /** Raised per load, so that a slow, older file cannot replace a newer one. */
  private readonly generations: Record<Slot, number> = { primary: 0, comparison: 0 };

  private readonly resizeObserver: ResizeObserver | null = null;

  private colors: ViewerColors;

  private compareMode: CompareMode = 'side_by_side';

  private width = 1;

  private height = 1;

  private frame: number | null = null;

  private disposed = false;

  constructor(
    private readonly canvas: HTMLCanvasElement,
    private readonly renderer: ViewerRenderer,
    private readonly options: ViewerOptions,
  ) {
    this.colors = options.colors;

    this.rig = new CameraRig(canvas, () => this.viewAspect(), this.requestRender);
    this.scene.add(this.rig.camera, new HemisphereLight(0xffffff, 0x666666, 1.4));

    canvas.addEventListener('webglcontextlost', this.onContextLost);
    canvas.addEventListener('webglcontextrestored', this.requestRender);

    if (typeof ResizeObserver !== 'undefined') {
      this.resizeObserver = new ResizeObserver(() => this.measure());
      this.resizeObserver.observe(canvas);
    }

    this.applyBackground();
    this.measure();
  }

  /** Resolves with `null` when a newer load or `dispose` made this one pointless. */
  load(data: ArrayBuffer, format: MeshFormat): Promise<MeshInfo | null> {
    return this.loadInto('primary', data, format);
  }

  loadComparison(data: ArrayBuffer, format: MeshFormat): Promise<MeshInfo | null> {
    return this.loadInto('comparison', data, format);
  }

  clearComparison(): void {
    this.generations.comparison++;
    this.remove('comparison');
    this.frameModels();
  }

  /**
   * Side by side centres each revision on its own. Overlay places the comparison with the
   * primary's offset, so both keep the files' coordinates and only real changes differ.
   */
  setCompareMode(mode: CompareMode): void {
    this.compareMode = mode;
    this.place();
    this.paint();
    this.fit();
  }

  setColors(colors: ViewerColors): void {
    this.colors = colors;
    this.applyBackground();
    this.paint();
  }

  components(): MeshComponent[] {
    return this.componentState.list();
  }

  setVisible(id: string, visible: boolean): void {
    this.componentState.setVisible(id, visible);
    this.paint();
  }

  isolate(id: string): void {
    this.componentState.isolate(id);
    this.paint();
  }

  showAll(): void {
    this.componentState.showAll();
    this.paint();
  }

  highlight(id: string | null): void {
    this.componentState.highlight(id);
    this.paint();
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

  /** Above 1 comes closer, for buttons and the plus and minus keys. */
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
      this.rig.fit();
    }

    this.requestRender();
  }

  dispose(): void {
    if (this.disposed) {
      return;
    }

    this.disposed = true;

    if (this.frame !== null) {
      cancelAnimationFrame(this.frame);
    }

    this.resizeObserver?.disconnect();
    this.canvas.removeEventListener('webglcontextlost', this.onContextLost);
    this.canvas.removeEventListener('webglcontextrestored', this.requestRender);
    this.rig.dispose();
    this.remove('primary');
    this.remove('comparison');
    this.renderer.dispose();
    this.renderer.forceContextLoss();
  }

  private async loadInto(
    slot: Slot,
    data: ArrayBuffer,
    format: MeshFormat,
  ): Promise<MeshInfo | null> {
    const generation = ++this.generations[slot];
    const model = await parseModel(data, format);

    if (this.disposed || generation !== this.generations[slot]) {
      disposeTree(model.group);
      return null;
    }

    this.remove(slot);
    this.models[slot] = model;
    this.scene.add(model.group);

    if (slot === 'primary') {
      this.componentState.replace(model.components);
    }

    this.frameModels();

    return model.info;
  }

  private remove(slot: Slot): void {
    const model = this.models[slot];

    if (model) {
      this.scene.remove(model.group);
      disposeTree(model.group);
      this.models[slot] = null;
    }

    if (slot === 'primary') {
      this.componentState.replace([]);
    }
  }

  /** After the set of models changed: new size, new colours, a fresh view. */
  private frameModels(): void {
    this.place();
    this.paint();
    this.rig.view('iso');
  }

  /** Puts the models where the current mode wants them and tells the camera where they are. */
  private place(): void {
    const { primary, comparison } = this.models;
    const box = new Box3();

    if (comparison) {
      const isShared = primary !== null && this.compareMode === 'overlay';

      comparison.group.position.copy(isShared ? primary.centredAt : comparison.centredAt);
      comparison.group.updateMatrixWorld(true);
    }

    for (const model of Object.values(this.models)) {
      if (model) {
        box.expandByObject(model.group);
      }
    }

    this.rig.setBounds(box);
  }

  /** Width over height of the area one model is drawn in. */
  private viewAspect(): number {
    const [area] = viewports(this.width, this.height, this.comparisonMode());

    return area.width / area.height;
  }

  private comparisonMode(): CompareMode | null {
    return this.models.comparison ? this.compareMode : null;
  }

  private measure(): void {
    this.resize(this.canvas.clientWidth, this.canvas.clientHeight, window.devicePixelRatio);
  }

  private applyBackground(): void {
    const { background } = this.colors;

    this.renderer.setClearColor(new Color(background ?? '#000000'), background ? 1 : 0);
    this.requestRender();
  }

  /** Applies colours, visibility and overlay transparency to the loaded models. */
  private paint(): void {
    const states = new Map(this.componentState.list().map((state) => [state.id, state]));
    const isOverlay = this.comparisonMode() === 'overlay';

    for (const component of this.models.primary?.components ?? []) {
      const state = states.get(component.id);

      component.object.visible = state?.visible ?? true;
      component.material.color.set(state?.highlighted ? this.colors.highlight : this.colors.model);
    }

    for (const component of this.models.comparison?.components ?? []) {
      component.material.color.set(this.colors.comparison);
      component.material.transparent = isOverlay;
      component.material.opacity = isOverlay ? OVERLAY_OPACITY : 1;
      component.material.depthWrite = !isOverlay;
      component.material.needsUpdate = true;
    }

    this.requestRender();
  }

  private readonly requestRender = (): void => {
    if (this.frame === null && !this.disposed) {
      this.frame = requestAnimationFrame(() => this.render());
    }
  };

  private render(): void {
    this.frame = null;

    const mode = this.comparisonMode();
    const areas = viewports(this.width, this.height, mode);
    const { primary, comparison } = this.models;

    this.renderer.setScissorTest(areas.length > 1);

    areas.forEach((area, index) => {
      // Side by side draws one model per area, with the same camera, so they turn together.
      if (mode === 'side_by_side') {
        if (primary) {
          primary.group.visible = index === 0;
        }

        comparison!.group.visible = index === 1;
      } else {
        for (const model of [primary, comparison]) {
          if (model) {
            model.group.visible = true;
          }
        }
      }

      this.rig.camera.aspect = area.width / area.height;
      this.rig.camera.updateProjectionMatrix();
      this.renderer.setViewport(area.x, area.y, area.width, area.height);
      this.renderer.setScissor(area.x, area.y, area.width, area.height);
      this.renderer.render(this.scene, this.rig.camera);
    });
  }

  private readonly onContextLost = (event: Event): void => {
    // Without this the browser never gives the context back.
    event.preventDefault();
    this.options.onContextLost?.();
  };
}
