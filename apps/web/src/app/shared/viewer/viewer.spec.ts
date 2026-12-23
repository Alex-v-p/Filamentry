import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { firstValueFrom } from 'rxjs';
import { Group, PerspectiveCamera, Scene, Vector3 } from 'three';

import { ComponentState } from './component-state';
import { openViewer } from './open-viewer';
import { PreviewMeshSource } from './preview-mesh-source';
import { ViewerEngine, ViewerRenderer } from './viewer-engine';
import { fitDistance, orbit, viewDirection, viewports } from './view-math';

const COLORS = { background: null, model: '#888888', highlight: '#ff0000', comparison: '#0000ff' };

/** One triangle per name, each its own node, as the API's preview is built. */
function glb(names: string[], extras: object = { unit: 'mm', up: 'z' }, width = 10): ArrayBuffer {
  const positions = new Float32Array([0, 0, 0, width, 0, 0, 0, 20, 30]);
  const json = JSON.stringify({
    asset: { version: '2.0', extras },
    scene: 0,
    scenes: [{ nodes: names.map((_, index) => index) }],
    nodes: names.map((name) => ({ name, mesh: 0 })),
    meshes: [{ primitives: [{ attributes: { POSITION: 0 } }] }],
    accessors: [
      {
        bufferView: 0,
        componentType: 5126,
        count: 3,
        type: 'VEC3',
        min: [0, 0, 0],
        max: [width, 20, 30],
      },
    ],
    bufferViews: [{ buffer: 0, byteLength: positions.byteLength }],
    buffers: [{ byteLength: positions.byteLength }],
  });
  const text = new TextEncoder().encode(json.padEnd(Math.ceil(json.length / 4) * 4, ' '));
  const bytes = new Uint8Array(12 + 8 + text.length + 8 + positions.byteLength);
  const view = new DataView(bytes.buffer);

  [0x46546c67, 2, bytes.length, text.length, 0x4e4f534a].forEach((word, index) =>
    view.setUint32(index * 4, word, true),
  );
  bytes.set(text, 20);
  view.setUint32(20 + text.length, positions.byteLength, true);
  view.setUint32(24 + text.length, 0x004e4942, true);
  bytes.set(new Uint8Array(positions.buffer), 28 + text.length);

  return bytes.buffer;
}

function fakeRenderer() {
  return {
    setSize: vi.fn(),
    setPixelRatio: vi.fn(),
    setViewport: vi.fn(),
    setScissor: vi.fn(),
    setScissorTest: vi.fn(),
    setClearColor: vi.fn(),
    render: vi.fn(),
    dispose: vi.fn(),
    forceContextLoss: vi.fn(),
  };
}

function engine() {
  const renderer = fakeRenderer();
  const viewer = new ViewerEngine(
    document.createElement('canvas'),
    renderer as unknown as ViewerRenderer,
    { colors: COLORS },
  );

  viewer.resize(800, 400, 1);

  return { viewer, renderer, draw: () => vi.advanceTimersByTime(50) };
}

describe('ViewerEngine', () => {
  beforeEach(() => vi.useFakeTimers());

  afterEach(() => vi.useRealTimers());

  it('reports size, unit and named components', async () => {
    const { viewer } = engine();

    const info = await viewer.load(glb(['Body (left)', 'Lid']), 'glb');

    expect(info).toMatchObject({ size: { x: 10, y: 20, z: 30 }, unit: 'mm', componentCount: 2 });
    expect(viewer.components().map((component) => component.name)).toEqual(['Body (left)', 'Lid']);
  });

  it('leaves the unit unknown unless the file says it', async () => {
    const { viewer } = engine();

    expect((await viewer.load(glb(['a'], {}), 'glb'))?.unit).toBeNull();
  });

  it('falls back to binary STL', async () => {
    const stl = new ArrayBuffer(84 + 50);
    const view = new DataView(stl);

    view.setUint32(80, 1, true);
    [0, 0, 0, 5, 0, 0, 0, 6, 7].forEach((value, index) =>
      view.setFloat32(96 + index * 4, value, true),
    );

    const info = await engine().viewer.load(stl, 'stl');

    expect(info).toMatchObject({ size: { x: 5, y: 6, z: 7 }, unit: null, componentCount: 1 });
  });

  it('refuses a file that is not a mesh', async () => {
    const { viewer } = engine();

    await expect(viewer.load(new ArrayBuffer(10), 'glb')).rejects.toMatchObject({
      name: 'InvalidMeshError',
    });
  });

  it('draws only after something changed', async () => {
    const { viewer, renderer, draw } = engine();

    await viewer.load(glb(['a']), 'glb');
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
  function offCentre(renderer: ReturnType<typeof fakeRenderer>): number {
    const camera = renderer.render.mock.calls.at(-1)![1] as PerspectiveCamera;
    const toModel = new Vector3(0, 0, 15).sub(camera.position);

    return (camera.getWorldDirection(new Vector3()).angleTo(toModel) * 180) / Math.PI;
  }

  it.each([
    ['fit', (viewer: ViewerEngine) => viewer.fit()],
    ['reset', (viewer: ViewerEngine) => viewer.resetView()],
    ['a named view', (viewer: ViewerEngine) => viewer.view('front')],
  ])('brings a model that was moved away back with %s', async (_, recover) => {
    const { viewer, renderer, draw } = engine();

    await viewer.load(glb(['a']), 'glb');
    viewer.panBy(3, 0);
    draw();
    expect(offCentre(renderer)).toBeGreaterThan(20);

    recover(viewer);
    draw();
    expect(offCentre(renderer)).toBeLessThan(0.1);
  });

  it('fits again on a new shape, unless the owner moved the camera', async () => {
    const { viewer, renderer, draw } = engine();
    const distance = () => {
      const camera = renderer.render.mock.calls.at(-1)![1] as PerspectiveCamera;

      return camera.position.distanceTo(new Vector3(0, 0, 15));
    };

    await viewer.load(glb(['a']), 'glb');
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

  it('overlays revisions in the coordinates of their files', async () => {
    const { viewer, renderer, draw } = engine();

    await viewer.load(glb(['a']), 'glb');
    await viewer.loadComparison(glb(['b'], { unit: 'mm' }, 40), 'glb');
    viewer.setCompareMode('overlay');
    draw();

    const scene = renderer.render.mock.calls.at(-1)![0] as Scene;
    const positions = scene.children
      .filter((child) => child instanceof Group)
      .map((group) => group.position.x);

    expect(positions).toEqual([-5, -5]);

    viewer.setCompareMode('side_by_side');
    expect(
      scene.children.filter((child) => child instanceof Group).map((group) => group.position.x),
    ).toEqual([-5, -20]);
  });

  it('draws two revisions side by side or on top of each other', async () => {
    const { viewer, renderer, draw } = engine();

    await viewer.load(glb(['a']), 'glb');
    await viewer.loadComparison(glb(['b']), 'glb');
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

  it('lets the newest load win', async () => {
    const { viewer } = engine();
    const older = viewer.load(glb(['old']), 'glb');
    const newer = viewer.load(glb(['new']), 'glb');

    expect(await older).toBeNull();
    expect(await newer).not.toBeNull();
    expect(viewer.components()[0].name).toBe('new');
  });

  it('frees everything once and ignores a load that finishes afterwards', async () => {
    const { viewer, renderer, draw } = engine();
    const loading = viewer.load(glb(['a']), 'glb');

    viewer.dispose();
    viewer.dispose();

    expect(await loading).toBeNull();
    draw();
    expect(renderer.dispose).toHaveBeenCalledOnce();
    expect(renderer.forceContextLoss).toHaveBeenCalledOnce();
    expect(renderer.render).not.toHaveBeenCalled();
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

  it('splits along the longer side', () => {
    expect(viewports(800, 400, 'side_by_side')[1]).toMatchObject({ x: 400, width: 400 });
    expect(viewports(300, 600, 'side_by_side')[0]).toMatchObject({ y: 300, height: 300 });
    expect(viewports(300, 600, 'overlay')).toHaveLength(1);
  });

  it('hides, isolates and highlights components', () => {
    const state = new ComponentState();

    state.replace([
      { id: '1', name: 'a' },
      { id: '2', name: 'b' },
    ]);
    state.isolate('2');
    state.highlight('2');
    state.highlight('missing');
    state.isolate('missing');

    expect(state.list().map((component) => component.visible)).toEqual([false, true]);
    expect(state.list()[1].highlighted).toBe(false);
  });
});

describe('PreviewMeshSource', () => {
  const preview = '/api/v1/library/files/f1/preview';

  function setup(stlUrl: string | null) {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });

    const result = firstValueFrom(TestBed.inject(PreviewMeshSource).load('f1', stlUrl));
    const http = TestBed.inject(HttpTestingController);
    const refuse = (code: string) =>
      http
        .expectOne(preview)
        .flush(
          new Uint8Array(new TextEncoder().encode(JSON.stringify({ code, detail: code }))).buffer,
          {
            status: 404,
            statusText: 'x',
          },
        );

    return { result, http, refuse };
  }

  it('uses the STL when there is no preview', async () => {
    const { result, http, refuse } = setup('/synthetic.stl');

    refuse('preview_not_ready');
    http.expectOne('/synthetic.stl').flush(new ArrayBuffer(1));

    expect((await result).format).toBe('stl');
  });

  it('says why when there is nothing to show', async () => {
    const { result, refuse } = setup(null);

    refuse('preview_failed');

    await expect(result).rejects.toMatchObject({ code: 'preview_failed' });
  });
});
