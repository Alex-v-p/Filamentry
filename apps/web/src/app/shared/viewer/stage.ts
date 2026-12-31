/** The one or two models in the scene: where their pieces stand and how they look. */

import { Box3, Color, SRGBColorSpace, Scene, Vector3 } from 'three';

import { Arrangement, Box, cornerOffset, union } from './arrange';
import { ComponentState } from './component-state';
import { roomForLines } from './dimension-lines';
import { arrangeModel, movingInto } from './placement';
import { SceneComponent, SceneModel, disposeTree } from './scene-model';
import { setOpacity } from './see-through';
import { colourOfShape } from './shape-colour';
import { LEAST_OPACITY, Vector, overlayOpacities } from './view-math';
import { AS_SAVED, CompareMode, MeshComponent, Presentation, ViewerColors } from './viewer-types';

export type Slot = 'primary' | 'comparison';

export const SLOTS: readonly Slot[] = ['primary', 'comparison'];

/** Where the slider of the overlay starts: the second model stands out. */
export const STANDS_OUT_AT_FIRST = 80;

/**
 * HSL lightness a filament colour is drawn within: pure black would show no shading at all, and
 * pure white would lose its edges on the page.
 */
const DARKEST_DRAWN = 0.25;

const LIGHTEST_DRAWN = 0.82;

const NOTHING_ASKED: Presentation = {
  factor: null,
  layout: AS_SAVED,
  shown: null,
  dimensions: false,
  holes: false,
  roomBelow: 0,
};

export class Stage {
  readonly components = new ComponentState();

  presentation = NOTHING_ASKED;

  comparisonFactor: number | null = null;

  /** `null` for a view of one model. */
  compareMode: CompareMode | null = null;

  standsOut = STANDS_OUT_AT_FIRST;

  /** The marked shapes keep their colour and stay solid, and all others fade. */
  fadesOthers = false;

  /** The piece under the pointer. */
  hovered: string | null = null;

  private readonly models: Record<Slot, SceneModel | null> = { primary: null, comparison: null };

  private readonly arrangements: Record<Slot, Arrangement | null> = {
    primary: null,
    comparison: null,
  };

  constructor(
    private readonly scene: Scene,
    public colors: ViewerColors,
  ) {}

  /** The model whose shapes can be chosen and measured; in a comparison there is none. */
  get single(): SceneModel | null {
    return this.compareMode === null ? this.models.primary : null;
  }

  /** From 100 pieces on, "All parts" shows one of each part. */
  get isOneOfEach(): boolean {
    return this.arrangements.primary?.isOneOfEach ?? false;
  }

  has(slot: Slot): boolean {
    return this.models[slot] !== null;
  }

  add(slot: Slot, model: SceneModel): void {
    this.models[slot] = model;
    this.scene.add(model.group);

    if (slot === 'primary') {
      this.components.replace(model.components);
    }
  }

  remove(slot: Slot): void {
    const model = this.models[slot];

    if (model) {
      this.scene.remove(model.group);
      disposeTree(model.group);
      this.models[slot] = null;
      this.arrangements[slot] = null;
    }

    if (slot === 'primary') {
      this.components.replace([]);
      this.hovered = null;
    }
  }

  placedComponents(): MeshComponent[] {
    const placed = new Set(this.arrangements.primary?.pieces.map(({ id }) => id));

    return this.components.list().filter(({ id }) => placed.has(id));
  }

  /** Works out where every piece goes. The step that is returned moves them there. */
  arrange(): (progress: number) => void {
    const steps: ((progress: number) => void)[] = [];

    for (const slot of SLOTS) {
      const model = this.models[slot];

      if (!model) {
        continue;
      }

      const wish =
        slot === 'primary'
          ? this.presentation
          : { factor: this.comparisonFactor, layout: AS_SAVED, shown: null };

      this.arrangements[slot] = arrangeModel(model, wish);
      steps.push(movingInto(model, this.arrangements[slot], wish.factor, this.cornerShift(slot)));
    }

    return (progress) => steps.forEach((step) => step(progress));
  }

  /** What there is to look at once every piece has arrived, with room for the lines. */
  bounds(): Box3 {
    const bounds = new Box3();

    for (const slot of SLOTS) {
      const boxes = this.boxesOf(slot);

      if (boxes.length) {
        const { min, max } = union(boxes);
        const box = new Box3(new Vector3(...min), new Vector3(...max));

        bounds.union(box.translate(new Vector3(...this.cornerShift(slot))));
      }
    }

    if (this.presentation.dimensions && !bounds.isEmpty()) {
      const { min, max } = bounds;

      bounds.expandByScalar(roomForLines({ min: min.toArray(), max: max.toArray() }));
    }

    return bounds;
  }

  /** Applies colours, visibility and see-through. */
  paint(): void {
    const { primary, comparison } = this.models;
    const states = new Map(this.placedComponents().map((state) => [state.id, state]));
    const isVisible = (id: string) => states.get(id)?.visible === true;
    const isMarked = (id: string) => states.get(id)?.highlighted === true;
    const unkeyed = primary?.components.filter(({ objectKey }) => objectKey === null) ?? [];

    for (const { id, objectKey, plate, object, material } of primary?.components ?? []) {
      object.visible = isVisible(id);

      if (isMarked(id) && !this.fadesOthers) {
        material.color.set(this.colors.highlight);
      } else if (objectKey === null && unkeyed.length > 1) {
        // Nothing says which of the shapes without a key a colour belongs to.
        material.color.set(this.colors.model);
      } else {
        this.paintFilament(material.color, { objectKey, plate });
      }
    }

    for (const { object, material, componentId } of primary?.holeEdges ?? []) {
      object.visible = this.presentation.holes && isVisible(componentId);
      material.color.set(this.colors.holes);
    }

    for (const { material } of comparison?.components ?? []) {
      material.color.set(this.colors.model);
    }

    for (const { object } of comparison?.holeEdges ?? []) {
      object.visible = false;
    }

    if (this.compareMode === null) {
      this.fadeUnmarked(primary?.components ?? [], (id) => isVisible(id) && isMarked(id));
      return;
    }

    const opacities = overlayOpacities(this.standsOut);

    for (const slot of SLOTS) {
      const components = this.models[slot]?.components ?? [];

      setOpacity(components, this.compareMode === 'overlay' ? opacities[slot] : 1);
    }
  }

  private paintFilament(
    target: Color,
    shape: { objectKey: string | null; plate: string | null },
  ): void {
    const filament = colourOfShape(this.presentation.colours ?? [], shape);

    if (!filament) {
      target.set(this.colors.model);
      return;
    }

    const { r, g, b } = target.set(filament.hex).getRGB({ r: 0, g: 0, b: 0 }, SRGBColorSpace);
    const lightness = (Math.max(r, g, b) + Math.min(r, g, b)) / 2;
    const drawn = Math.min(LIGHTEST_DRAWN, Math.max(DARKEST_DRAWN, lightness));

    // All three channels move alike. Keeping the HSL saturation instead would turn a slight tint
    // of an off-white or off-black filament into a strong colour.
    const shift = drawn - lightness;

    target.setRGB(r + shift, g + shift, b + shift, SRGBColorSpace);
  }

  /** Side by side draws one model per area; the other modes draw everything in one. */
  showForArea(index: number): void {
    const { primary, comparison } = this.models;
    const mode = this.compareMode;

    if (primary) {
      primary.group.visible = mode === 'side_by_side' ? index === 0 : mode !== 'comparison';
    }

    if (comparison) {
      comparison.group.visible = mode === 'side_by_side' ? index === 1 : mode !== 'primary';
    }
  }

  /** In "All parts" and "Taken apart" a box around everything would say nothing. */
  measuresOnePiece(): boolean {
    return this.canMeasure() && this.arrangements.primary?.measured.length === 0;
  }

  measuredBoxes(): readonly Box[] {
    const arrangement = this.arrangements.primary;

    if (!arrangement || !this.canMeasure()) {
      return [];
    }

    if (!this.measuresOnePiece()) {
      return arrangement.measured;
    }

    const id = this.hovered ?? this.components.highlighted[0];

    return arrangement.pieces.filter((piece) => piece.id === id).map(({ box }) => box);
  }

  /** Without a unit there is nothing to measure in, and a comparison has no lines. */
  private canMeasure(): boolean {
    return (
      this.presentation.dimensions && this.presentation.factor !== null && this.compareMode === null
    );
  }

  /**
   * With nothing solid to look at, nothing fades either. Among filament colours the highlight colour
   * alone could pass for one of them, so there the others fade as well.
   */
  private fadeUnmarked(
    components: readonly SceneComponent[],
    isSolid: (id: string) => boolean,
  ): void {
    const solid = components.filter(({ id }) => isSolid(id));
    const others = components.filter(({ id }) => !isSolid(id));

    setOpacity(solid, 1);
    const fades = this.fadesOthers || this.presentation.colours !== undefined;

    setOpacity(others, fades && solid.length ? LEAST_OPACITY : 1);
  }

  /** On top of each other, both models stand with their lowest left front corner in one place. */
  private cornerShift(slot: Slot): Vector {
    const isOnCorner = this.compareMode !== null && this.compareMode !== 'side_by_side';
    const boxes = this.boxesOf(slot);

    return isOnCorner && boxes.length ? cornerOffset(boxes) : [0, 0, 0];
  }

  private boxesOf(slot: Slot): Box[] {
    return this.arrangements[slot]?.pieces.map(({ box }) => box) ?? [];
  }
}
