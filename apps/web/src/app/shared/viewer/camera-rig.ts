/** The camera, its light and the mouse and touch controls, in a Z-up world. */

import { Box3, DirectionalLight, PerspectiveCamera, Sphere, Vector3 } from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

import { Vector, fitDistance, orbit, viewDirection } from './view-math';
import type { NamedView } from './viewer-types';

export class CameraRig {
  readonly camera = new PerspectiveCamera(35, 1, 0.1, 10_000);

  private readonly controls: OrbitControls;

  private radius = 1;

  /** The middle of the framed models, where every fit and named view looks again. */
  private readonly centre = new Vector3();

  private turnedByOwner = false;

  constructor(
    canvas: HTMLCanvasElement,
    private readonly viewAspect: () => number,
    private readonly onChange: () => void,
  ) {
    // Both must be set before the controls read them.
    this.camera.up.set(0, 0, 1);
    this.camera.position.set(...viewDirection('iso'));

    // The light moves with the camera, so no side of a model is ever dark.
    const light = new DirectionalLight(0xffffff, 1.6);

    light.position.set(0.5, 1, 1);
    this.camera.add(light);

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
  }

  fit(): void {
    const { x, y, z } = this.offset().normalize();

    this.lookFrom([x, y, z]);
  }

  view(name: NamedView): void {
    this.lookFrom(viewDirection(name));
  }

  zoomBy(factor: number): void {
    const offset = this.offset();
    const distance = Math.min(
      this.radius * 40,
      Math.max(this.radius * 0.1, offset.length() / factor),
    );

    this.camera.position.copy(this.controls.target).add(offset.setLength(distance));
    this.onOwnerMove();
    this.moved();
  }

  rotateBy(azimuthRadians: number, elevationRadians: number): void {
    const { x, y, z } = this.offset();
    const turned = orbit([x, y, z], azimuthRadians, elevationRadians);

    this.camera.position.copy(this.controls.target).add(new Vector3(...turned));
    this.onOwnerMove();
    this.moved();
  }

  panBy(rightFraction: number, upFraction: number): void {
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
    this.onOwnerMove();
    this.moved();
  }

  dispose(): void {
    this.controls.removeEventListener('change', this.onChange);
    this.controls.removeEventListener('start', this.onOwnerMove);
    this.controls.dispose();
  }

  /** From the target to the camera. */
  private offset(): Vector3 {
    return this.camera.position.clone().sub(this.controls.target);
  }

  private lookFrom(direction: Vector): void {
    const distance = fitDistance(this.radius, this.camera.fov, this.viewAspect());

    // Panning moves the target, so it goes back to the models first.
    this.controls.target.copy(this.centre);
    this.turnedByOwner = false;
    this.camera.position
      .set(...direction)
      .multiplyScalar(distance)
      .add(this.controls.target);
    this.moved();
  }

  private readonly onOwnerMove = (): void => {
    this.turnedByOwner = true;
  };

  private moved(): void {
    this.controls.update();
    this.onChange();
  }
}
