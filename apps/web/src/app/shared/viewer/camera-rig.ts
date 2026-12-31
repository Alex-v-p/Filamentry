/** The camera, its light and the mouse and touch controls, in a Z-up world. */

import { Box3, DirectionalLight, PerspectiveCamera, Sphere, Vector3 } from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

import { Motion } from './motion';
import { Vector, fitDistance, orbit, viewDirection } from './view-math';
import type { NamedView } from './viewer-types';

/** How near and how far the owner can go, as shares of the size of the models. */
const NEAREST = 0.1;
const FURTHEST = 40;

/** The part of the picture that a fitted model may fill. */
export interface FreeView {
  /** Width over height. */
  aspect: number;
  /** Of the height of the picture, 1 for all of it. */
  heightShare: number;
}

export class CameraRig {
  readonly camera = new PerspectiveCamera(35, 1, 0.1, 10_000);

  private readonly controls: OrbitControls;

  private radius = 1;

  /** The middle of the framed models, where every fit and named view looks again. */
  private readonly centre = new Vector3();

  private turnedByOwner = false;

  constructor(
    canvas: HTMLCanvasElement,
    private readonly motion: Motion,
    private readonly freeView: () => FreeView,
    private readonly onChange: () => void,
  ) {
    // Both must be set before the controls read them.
    this.camera.up.set(0, 0, 1);
    this.camera.position.set(...viewDirection('iso'));

    // The light moves with the camera, so no side of a model is ever dark.
    const light = new DirectionalLight(0xffffff, 1.6);

    light.position.set(0.5, 1, 1);
    this.camera.add(light);

    // Left button or one finger turns, right button or two fingers move, wheel or pinch zooms.
    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.addEventListener('change', this.onChange);
    this.controls.addEventListener('start', this.onOwnerMove);
  }

  /** The owner zoomed, turned or moved the camera since the last fit or view. */
  get isMovedByOwner(): boolean {
    return this.turnedByOwner;
  }

  /** Takes `box` as what there is to look at, without moving yet. */
  setBounds(box: Box3): void {
    this.radius = box.isEmpty() ? 1 : box.getBoundingSphere(new Sphere()).radius || 1;

    if (!box.isEmpty()) {
      box.getCenter(this.centre);
    }

    this.camera.near = this.radius / 100;
    this.camera.far = this.radius * 100;
    this.controls.minDistance = this.radius * NEAREST;
    this.controls.maxDistance = this.radius * FURTHEST;
  }

  /** The step that brings everything into view, for a `Motion`. It keeps the present direction. */
  fitting(): (progress: number) => void {
    const { x, y, z } = this.offset().normalize();

    return this.lookingFrom([x, y, z]);
  }

  fit(): void {
    this.motion.run(this.fitting());
  }

  view(name: NamedView): void {
    this.motion.run(this.lookingFrom(viewDirection(name)));
  }

  /** At once, for a model that wasn't there before. */
  jumpTo(name: NamedView): void {
    this.motion.finish();
    this.lookingFrom(viewDirection(name))(1);
  }

  jumpToFit(): void {
    this.motion.finish();
    this.fitting()(1);
  }

  zoomBy(factor: number): void {
    this.onOwnerMove();

    const offset = this.offset();
    const distance = Math.min(
      this.radius * FURTHEST,
      Math.max(this.radius * NEAREST, offset.length() / factor),
    );

    this.camera.position.copy(this.controls.target).add(offset.setLength(distance));
    this.moved();
  }

  rotateBy(azimuthRadians: number, elevationRadians: number): void {
    this.onOwnerMove();

    const { x, y, z } = this.offset();
    const turned = orbit([x, y, z], azimuthRadians, elevationRadians);

    this.camera.position.copy(this.controls.target).add(new Vector3(...turned));
    this.moved();
  }

  panBy(rightFraction: number, upFraction: number): void {
    this.onOwnerMove();

    const distance = this.camera.position.distanceTo(this.controls.target);
    const visibleHeight = 2 * distance * Math.tan((this.camera.fov * Math.PI) / 360);

    this.camera.updateMatrixWorld();

    const right = new Vector3().setFromMatrixColumn(this.camera.matrixWorld, 0);
    const up = new Vector3().setFromMatrixColumn(this.camera.matrixWorld, 1);
    const step = right
      .multiplyScalar(rightFraction * visibleHeight)
      .add(up.multiplyScalar(upFraction * visibleHeight));

    this.camera.position.add(step);
    this.controls.target.add(step);
    this.moved();
  }

  dispose(): void {
    this.motion.cancel();
    this.controls.removeEventListener('change', this.onChange);
    this.controls.removeEventListener('start', this.onOwnerMove);
    this.controls.dispose();
  }

  /** From the target to the camera. */
  private offset(): Vector3 {
    return this.camera.position.clone().sub(this.controls.target);
  }

  /** Goes from where the camera is now to `direction`, around the model and never through it. */
  private lookingFrom(direction: Vector): (progress: number) => void {
    const startTarget = this.controls.target.clone();
    const startDirection = this.offset().normalize();
    const startDistance = this.offset().length();

    const endTarget = this.centre.clone();
    const endDirection = new Vector3(...direction);
    const { aspect, heightShare } = this.freeView();
    const halfAngle = Math.atan(Math.tan((this.camera.fov * Math.PI) / 360) * heightShare);
    const endDistance = fitDistance(this.radius, (halfAngle * 360) / Math.PI, aspect);

    // Straight from one side to the other there is no direction in between.
    const isOpposite = startDirection.dot(endDirection) < -0.99;

    this.turnedByOwner = false;

    return (progress) => {
      const share = isOpposite ? 1 : progress;
      const between = startDirection.clone().lerp(endDirection, share).normalize();
      const distance = startDistance + (endDistance - startDistance) * share;

      // Panning moves the target, so it goes back to the models too.
      this.controls.target.lerpVectors(startTarget, endTarget, share);
      this.camera.position.copy(this.controls.target).add(between.multiplyScalar(distance));
      this.moved();
    };
  }

  private readonly onOwnerMove = (): void => {
    // Not halfway: the same movement may be putting the pieces in their places.
    this.motion.finish();
    this.turnedByOwner = true;
  };

  private moved(): void {
    this.controls.update();
    this.onChange();
  }
}
