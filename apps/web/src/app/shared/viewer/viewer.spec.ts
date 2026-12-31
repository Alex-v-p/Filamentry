import {
  BufferGeometry,
  Material,
  Mesh,
  MeshStandardMaterial,
  Object3D,
  PerspectiveCamera,
  SRGBColorSpace,
  Scene,
  Vector3,
} from 'three';

import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

import type { DimensionLine } from './dimension-lines';
import { openViewer } from './open-viewer';
import { COLORS, fakeEngine, fakeRenderer } from './testing/fake-viewer';
import { SyntheticPart, box, syntheticMesh } from './testing/synthetic-mesh';
import { handleViewKey } from './view-keys';
import { fitDistance, orbit, overlayOpacities, viewDirection, viewports } from './view-math';
import type { ViewerEngine } from './viewer-engine';
import { AS_SAVED, Presentation, ViewerOptions } from './viewer-types';

const SHOWN: Presentation = {
  factor: 1,
  layout: AS_SAVED,
  shown: null,
  dimensions: false,
  holes: false,
  roomBelow: 0,
};

/** 10 × 20 × 30, standing away from the origin as a file may put it. */
const PART: SyntheticPart = { name: 'Body', shape: box(10, 20, 30), at: [100, 50, 5] };

function engine(options: Partial<ViewerOptions> = {}) {
  return { ...fakeEngine(options), draw: () => vi.advanceTimersByTime(50) };
}

type Renderer = ReturnType<typeof fakeRenderer>;

function lastScene(renderer: Renderer): Scene {
  return renderer.render.mock.calls.at(-1)![0] as Scene;
}

function lastCamera(renderer: Renderer): PerspectiveCamera {
  return renderer.render.mock.calls.at(-1)![1] as PerspectiveCamera;
}

/** The meshes with a colour, without the ones that only write depth. */
function meshes(renderer: Renderer): Mesh[] {
  const found: Mesh[] = [];

  lastScene(renderer).traverse((object) => {
    if (object instanceof Mesh && (object.material as Material).colorWrite) {
      found.push(object);
    }
  });

  return found;
}

function lowestCorner(object: Object3D): number[] {
  object.updateWorldMatrix(true, false);

  const geometry = (object as Mesh).geometry as BufferGeometry;

  geometry.computeBoundingBox();

  return geometry
    .boundingBox!.min.clone()
    .applyMatrix4(object.matrixWorld)
    .toArray()
    .map((value) => Math.round(value * 1000) / 1000);
}

describe('ViewerEngine', () => {
  beforeEach(() => vi.useFakeTimers());

  afterEach(() => vi.useRealTimers());

  it('reports size, unit and named components', async () => {
    const { viewer } = engine();
    const info = await viewer.load(
      syntheticMesh([
        { ...PART, name: 'Body (left)' },
        { ...PART, name: 'Lid' },
      ]),
    );

    expect(info).toMatchObject({ size: { x: 10, y: 20, z: 30 }, unit: 'mm', componentCount: 2 });
    expect(viewer.components().map((component) => component.name)).toEqual(['Body (left)', 'Lid']);
  });

  it('leaves the unit unknown unless the file says it', async () => {
    const info = await engine().viewer.load(syntheticMesh([PART], { unit: null }));

    expect(info?.unit).toBeNull();
  });

  it('refuses a file that is not a mesh', async () => {
    await expect(engine().viewer.load(new ArrayBuffer(10))).rejects.toMatchObject({
      name: 'InvalidMeshError',
    });
  });

  it('does not blame the file when the memory runs out', async () => {
    const full = new RangeError('Array buffer allocation failed');
    const parse = vi.spyOn(GLTFLoader.prototype, 'parseAsync').mockRejectedValue(full);

    await expect(engine().viewer.load(syntheticMesh([PART]))).rejects.toBe(full);
    parse.mockRestore();
  });

  it('knows which copies and plates there are, and that a normal file has no assembly', async () => {
    const { viewer } = engine();
    const info = await viewer.load(
      syntheticMesh([
        { ...PART, objectKey: 'rail', plate: 2, copy: 0 },
        { ...PART, objectKey: 'rail', plate: 2, copy: 1 },
      ]),
    );

    expect(info?.canAssemble).toBe(false);
    expect(viewer.components()).toMatchObject([
      { objectKey: 'rail', plate: '2' },
      { objectKey: 'rail', plate: '2' },
    ]);
  });

  it('draws only after something changed', async () => {
    const { viewer, renderer, draw } = engine();

    await viewer.load(syntheticMesh([PART]));
    draw();

    const drawn = renderer.render.mock.calls.length;

    draw();
    expect(renderer.render.mock.calls.length).toBe(drawn);

    viewer.rotateBy(0.3, 0);
    viewer.zoomBy(1.2);
    draw();
    expect(renderer.render.mock.calls.length).toBe(drawn + 1);
  });

  /** Degrees between where the last drawn camera looks and the middle of the model. */
  function offCentre(renderer: Renderer): number {
    const camera = lastCamera(renderer);
    const toModel = new Vector3(0, 0, 15).sub(camera.position);

    return (camera.getWorldDirection(new Vector3()).angleTo(toModel) * 180) / Math.PI;
  }

  it.each([
    ['fit', (viewer: ViewerEngine) => viewer.fit()],
    ['reset', (viewer: ViewerEngine) => viewer.resetView()],
    ['a named view', (viewer: ViewerEngine) => viewer.view('front')],
  ])('brings a model that was moved away back with %s', async (_, recover) => {
    const { viewer, renderer, draw } = engine();

    await viewer.load(syntheticMesh([PART]));
    viewer.panBy(3, 0);
    draw();
    expect(offCentre(renderer)).toBeGreaterThan(20);

    recover(viewer);
    draw();
    expect(offCentre(renderer)).toBeLessThan(0.1);
  });

  it('fits again on a new shape, unless the owner moved the camera', async () => {
    const { viewer, renderer, draw } = engine();
    const distance = () => lastCamera(renderer).position.distanceTo(new Vector3(0, 0, 15));

    await viewer.load(syntheticMesh([PART]));
    draw();

    const wide = distance();

    viewer.resize(300, 800, 1);
    draw();

    const tall = distance();

    expect(tall).toBeGreaterThan(wide);

    viewer.zoomBy(2);
    viewer.resize(800, 400, 1);
    draw();
    expect(distance()).toBeCloseTo(tall / 2);
  });

  it('jumps when nothing may move, and otherwise arrives within 250 ms', async () => {
    const still = engine({ mayAnimate: () => false });
    const moving = engine({ mayAnimate: () => true });

    for (const { viewer } of [still, moving]) {
      await viewer.load(syntheticMesh([PART]));
      viewer.panBy(3, 0);
      viewer.fit();
      vi.advanceTimersByTime(40);
    }

    expect(offCentre(still.renderer)).toBeLessThan(0.1);
    expect(offCentre(moving.renderer)).toBeGreaterThan(0.1);

    vi.advanceTimersByTime(210);
    expect(offCentre(moving.renderer)).toBeLessThan(0.1);
  });

  it('puts the lowest left front corners on each other in the overlay, at true size', async () => {
    const { viewer, renderer, draw } = engine();
    const inches = syntheticMesh([{ shape: box(1, 1, 1), at: [-7, 3, 2] }], { unit: null });

    viewer.setCompareMode('overlay');
    viewer.present(SHOWN, 25.4);
    await viewer.load(syntheticMesh([PART]));
    await viewer.loadComparison(inches);
    draw();

    const [first, second] = meshes(renderer);

    expect(lowestCorner(first)).toEqual([0, 0, 0]);
    expect(lowestCorner(second)).toEqual([0, 0, 0]);
    expect(second.matrixWorld.getMaxScaleOnAxis()).toBeCloseTo(25.4);
  });

  it('fades one model of the overlay while the other stays solid', async () => {
    const { viewer, renderer, draw } = engine();
    const opacities = () => meshes(renderer).map((mesh) => (mesh.material as Material).opacity);

    viewer.setCompareMode('overlay');
    await viewer.load(syntheticMesh([PART]));
    await viewer.loadComparison(syntheticMesh([PART]));

    viewer.setStandsOut(100);
    draw();
    expect(opacities()).toEqual([expect.closeTo(0.15), 1]);

    viewer.setStandsOut(50);
    draw();
    expect(opacities()).toEqual([1, 1]);
  });

  it('keeps the chosen part solid while the others fade, until nothing is chosen', async () => {
    const { viewer, renderer, draw } = engine();
    const opacities = () => {
      draw();

      return meshes(renderer).map((mesh) => (mesh.material as Material).opacity);
    };

    await viewer.load(syntheticMesh([PART, PART, PART]));

    const [first, second] = viewer.components();

    viewer.highlight([first.id, second.id], { fadesOthers: true });
    expect(opacities()).toEqual([1, 1, expect.closeTo(0.15)]);

    viewer.highlight([], { fadesOthers: true });
    expect(opacities()).toEqual([1, 1, 1]);

    viewer.highlight([first.id]);
    expect(opacities()).toEqual([1, 1, 1]);
  });

  it('keeps the side the owner looks from when the other revision arrives', async () => {
    const { viewer, renderer, draw } = engine();
    const direction = () => {
      draw();

      return lastCamera(renderer).getWorldDirection(new Vector3());
    };

    viewer.setCompareMode('side_by_side', 24);
    await viewer.load(syntheticMesh([PART]));
    viewer.rotateBy(1, 0.2);

    const turned = direction();

    // Also a second time, when one side is changed to another revision.
    for (const height of [30, 60]) {
      await viewer.loadComparison(syntheticMesh([{ shape: box(10, 20, height) }]));
      expect(direction().angleTo(turned)).toBeLessThan(0.001);
    }
  });

  it('draws two revisions side by side or on top of each other', async () => {
    const { viewer, renderer, draw } = engine();

    viewer.setCompareMode('side_by_side', 24);
    await viewer.load(syntheticMesh([PART]));
    await viewer.loadComparison(syntheticMesh([PART]));
    draw();
    renderer.render.mockClear();
    viewer.resetView();
    draw();
    expect(renderer.render).toHaveBeenCalledTimes(2);

    renderer.render.mockClear();
    viewer.setCompareMode('overlay');
    draw();
    expect(renderer.render).toHaveBeenCalledOnce();
  });

  it('keeps the camera still when a phone switches from one revision to the other', async () => {
    const { viewer, renderer, draw } = engine();

    viewer.setCompareMode('primary');
    await viewer.load(syntheticMesh([PART]));
    await viewer.loadComparison(syntheticMesh([{ shape: box(10, 20, 12) }]));
    viewer.rotateBy(0.4, 0.1);
    draw();

    const before = lastCamera(renderer).position.toArray();

    viewer.setCompareMode('comparison');
    draw();

    expect(lastCamera(renderer).position.toArray()).toEqual(before);
  });

  it('measures every plate in millimetres, and nothing without a unit', async () => {
    let lines: readonly DimensionLine[] = [];
    const { viewer, draw } = engine({ onDimensions: (now) => (lines = now) });
    const plates: Presentation = {
      ...SHOWN,
      dimensions: true,
      layout: { kind: 'plates', order: ['1', '2'] },
    };

    await viewer.load(
      syntheticMesh(
        [
          { shape: box(2, 2, 2), plate: 1 },
          { shape: box(3, 3, 3), plate: 2, at: [50, 0, 0] },
        ],
        { unit: null },
      ),
    );
    viewer.present({ ...plates, factor: 10 });
    draw();
    expect(lines.map((line) => line.label).sort()).toEqual([
      '20 mm',
      '20 mm',
      '20 mm',
      '30 mm',
      '30 mm',
      '30 mm',
    ]);

    viewer.present({ ...plates, factor: null });
    draw();
    expect(lines).toEqual([]);
  });

  it('shows only the parts it is asked for', async () => {
    const { viewer } = engine();

    await viewer.load(
      syntheticMesh([
        { ...PART, objectKey: 'a' },
        { ...PART, objectKey: 'b' },
      ]),
    );
    viewer.present({ ...SHOWN, shown: ['b'] });

    expect(viewer.components().map(({ objectKey }) => objectKey)).toEqual(['b']);
  });

  it('shows the open edges only when asked, and never without their shape', async () => {
    const { viewer, renderer, draw } = engine();
    const edges = () => {
      const found: Object3D[] = [];

      lastScene(renderer).traverse((object) => {
        if (object.type === 'LineSegments') {
          found.push(object);
        }
      });

      return found.map((object) => object.visible);
    };
    const info = await viewer.load(syntheticMesh([{ ...PART, openEdges: [4, 5] }]));

    draw();
    expect(info?.hasHoleEdges).toBe(true);
    expect(edges()).toEqual([false]);

    viewer.present({ ...SHOWN, holes: true });
    draw();
    expect(edges()).toEqual([true]);

    viewer.setVisible(viewer.components()[0].id, false);
    draw();
    expect(edges()).toEqual([false]);
  });

  it('lets the newest load win', async () => {
    const { viewer } = engine();
    const older = viewer.load(syntheticMesh([{ ...PART, name: 'old' }]));
    const newer = viewer.load(syntheticMesh([{ ...PART, name: 'new' }]));

    expect(await older).toBeNull();
    expect(await newer).not.toBeNull();
    expect(viewer.components()[0].name).toBe('new');
  });

  it('frees every geometry and material of a model that makes way', async () => {
    const { viewer, renderer, draw } = engine();
    const disposed: string[] = [];

    viewer.setCompareMode('overlay');
    await viewer.load(syntheticMesh([{ ...PART, openEdges: [4, 5] }]));
    await viewer.loadComparison(syntheticMesh([PART]));
    draw();

    let expected = 0;

    lastScene(renderer).traverse((object) => {
      const { geometry, material } = object as Mesh;

      if (geometry) {
        expected += 2;
        geometry.addEventListener('dispose', () => disposed.push(`geometry ${object.uuid}`));
        (material as Material).addEventListener('dispose', () =>
          disposed.push(`material ${object.uuid}`),
        );
      }
    });

    viewer.clear();

    expect(expected).toBeGreaterThan(4);
    expect(new Set(disposed).size).toBe(expected);
  });

  it('frees everything once and ignores a load that finishes afterwards', async () => {
    const { viewer, renderer, draw } = engine();
    const loading = viewer.load(syntheticMesh([PART]));

    viewer.dispose();
    viewer.dispose();

    expect(await loading).toBeNull();
    draw();
    expect(renderer.dispose).toHaveBeenCalledOnce();
    expect(renderer.forceContextLoss).toHaveBeenCalledOnce();
    expect(renderer.render).not.toHaveBeenCalled();
  });

  it('draws nothing without its context and again once it is back', async () => {
    const { viewer, renderer, canvas, draw } = engine();

    await viewer.load(syntheticMesh([PART]));
    draw();
    renderer.render.mockClear();

    canvas.dispatchEvent(new Event('webglcontextlost', { cancelable: true }));
    viewer.rotateBy(0.1, 0);
    draw();
    expect(renderer.render).not.toHaveBeenCalled();

    canvas.dispatchEvent(new Event('webglcontextrestored'));
    draw();
    expect(renderer.render).toHaveBeenCalledOnce();
  });

  it.each(['#fffff0', '#050000'])('keeps %s nearly neutral when it draws it', async (hex) => {
    const { viewer, renderer, draw } = engine();

    await viewer.load(syntheticMesh([{ ...PART, objectKey: 'spool' }]));
    viewer.present({
      ...SHOWN,
      colours: [{ objectKey: 'spool', plate: null, sources: { app: [hex] } }],
    });
    draw();

    const material = meshes(renderer)[0].material as MeshStandardMaterial;
    const { r, g, b } = material.color.getRGB({ r: 0, g: 0, b: 0 }, SRGBColorSpace);

    expect(Math.max(r, g, b) - Math.min(r, g, b)).toBeLessThan(0.08);
  });

  it('gives no colour to any of several shapes without a key', async () => {
    const { viewer, renderer, draw } = engine();

    await viewer.load(syntheticMesh([PART, PART]));
    viewer.present({
      ...SHOWN,
      colours: [{ objectKey: null, plate: null, sources: { app: ['#000000'] } }],
    });
    draw();

    const drawn = meshes(renderer).map(
      (mesh) => `#${(mesh.material as MeshStandardMaterial).color.getHexString()}`,
    );

    expect(drawn).toEqual([COLORS.model, COLORS.model]);
  });

  it('marks a chosen shape among filament colours also by fading the others', async () => {
    const { viewer, renderer, draw } = engine();

    await viewer.load(syntheticMesh([PART, PART]));
    viewer.present({ ...SHOWN, colours: [] });
    viewer.highlight([viewer.components()[0].id]);
    draw();

    const opacities = meshes(renderer).map((mesh) => (mesh.material as Material).opacity);

    expect(opacities).toEqual([1, expect.closeTo(0.15)]);
  });

  it('draws each shape in its filament, and grey where none is known', async () => {
    const { viewer, renderer, draw } = engine();
    const colourOf = (mesh: Mesh) => (mesh.material as MeshStandardMaterial).color;

    await viewer.load(
      syntheticMesh([
        { ...PART, objectKey: 'black' },
        { ...PART, objectKey: 'white' },
        { ...PART, objectKey: 'unknown' },
      ]),
    );
    viewer.present({
      ...SHOWN,
      colours: [
        { objectKey: 'black', plate: null, sources: { app: ['#000000'] } },
        { objectKey: 'white', plate: null, sources: { file_shape: ['#ffffff'] } },
      ],
    });
    draw();

    const [black, white, unknown] = meshes(renderer).map(colourOf);
    const lightness = (colour: typeof black) =>
      colour.getHSL({ h: 0, s: 0, l: 0 }, SRGBColorSpace).l;

    // Never pure black or white: neither would show its form.
    expect(lightness(black)).toBeGreaterThan(0.2);
    expect(lightness(white)).toBeLessThan(0.9);
    expect(lightness(white)).toBeGreaterThan(lightness(black));
    expect(`#${unknown.getHexString()}`).toBe(COLORS.model);
  });
});

describe('openViewer', () => {
  it('says so when WebGL is not available', async () => {
    const silence = vi.spyOn(console, 'error').mockImplementation(() => {});
    const result = await openViewer(document.createElement('canvas'), { colors: COLORS });

    expect(result.kind).toBe('webgl_unavailable');
    silence.mockRestore();
  });
});

describe('view keys', () => {
  const press = (key: string, init: KeyboardEventInit = {}) => {
    const viewer = { rotateBy: vi.fn(), panBy: vi.fn(), zoomBy: vi.fn(), fit: vi.fn() };
    const event = new KeyboardEvent('keydown', { key, cancelable: true, ...init });

    handleViewKey(event, viewer as unknown as ViewerEngine);

    return { viewer, event };
  };

  it('turns with the arrows, moves with Shift, zooms and fits', () => {
    expect(press('ArrowLeft').viewer.rotateBy).toHaveBeenCalledOnce();
    expect(press('ArrowLeft', { shiftKey: true }).viewer.panBy).toHaveBeenCalledOnce();
    expect(press('+').viewer.zoomBy.mock.calls[0][0]).toBeGreaterThan(1);
    expect(press('-').viewer.zoomBy.mock.calls[0][0]).toBeLessThan(1);
    expect(press('0').viewer.fit).toHaveBeenCalledOnce();
  });

  it('leaves the keys of the page and the browser alone', () => {
    expect(press('Tab').event.defaultPrevented).toBe(false);
    expect(press('+', { ctrlKey: true }).viewer.zoomBy).not.toHaveBeenCalled();
    expect(press('ArrowLeft', { altKey: true }).viewer.rotateBy).not.toHaveBeenCalled();
  });
});

describe('view arithmetic', () => {
  it('fits further away in a narrow view', () => {
    expect(fitDistance(10, 35, 0.5)).toBeGreaterThan(fitDistance(10, 35, 2));
  });

  it('keeps the distance when turning and stops short of the pole', () => {
    const turned = orbit([10, 0, 0], Math.PI / 2, 10);

    expect(Math.hypot(...turned)).toBeCloseTo(10);
    expect(turned[2]).toBeLessThan(10);
    expect(viewDirection('front')).toEqual([0, -1, 0]);
  });

  it('leaves the gap between two views free', () => {
    expect(viewports(824, 400, 'side_by_side', 24)).toMatchObject([
      { x: 0, width: 400 },
      { x: 424, width: 400 },
    ]);
    expect(viewports(300, 600, 'overlay')).toHaveLength(1);
  });

  it('keeps each side solid up to the middle and never lets it disappear', () => {
    expect(overlayOpacities(50)).toEqual({ primary: 1, comparison: 1 });
    expect(overlayOpacities(80)).toEqual({ primary: expect.closeTo(0.49), comparison: 1 });
    expect(overlayOpacities(0)).toEqual({ primary: 1, comparison: expect.closeTo(0.15) });
  });
});
