/** Made-up shapes and states for the 3D view and Compare. Nothing here comes from a real model. */

import { Injectable } from '@angular/core';
import { NEVER, Observable, concat, concatMap, delay, from, of, throwError } from 'rxjs';

import { ApiProblem } from '../../core/api/problem';
import type {
  MeshDownload,
  MeshVersion,
  PreviewMeshSource,
} from '../../shared/viewer/preview-mesh-source';
import type { ShapeColours } from '../../shared/viewer/shape-colour';
import type { ViewLayout } from '../../shared/viewer/viewer-types';
import {
  SyntheticPart,
  SyntheticShape,
  box,
  joined,
  pyramid,
  ringPart,
  syntheticMesh,
} from '../../shared/viewer/testing/synthetic-mesh';
import type {
  CompareRow,
  CompareSide,
  Comparison,
  RevisionChoice,
} from '../models/compare/compare-types';
import type { ModelViewSource } from '../models/viewer/view-source';

function halfSleeve(from: number, height: number): SyntheticShape {
  const to = from + 172;

  return joined(ringPart(6, 13.5, from, to, 0, 2), ringPart(6, 9, from, to, 2, height));
}

const sleeve = (height: number) => () =>
  syntheticMesh(
    [
      { name: 'Left half', shape: halfSleeve(94, height) },
      { name: 'Right half', shape: halfSleeve(-86, height) },
    ],
    { unit: null },
  );

function openBox(): ArrayBuffer {
  const whole = box(40, 20, 30);

  // Without its lid; the four edges around the opening are open.
  const lid = 6;
  const shape = {
    corners: whole.corners,
    triangles: whole.triangles.filter((_, index) => index < lid || index >= 2 * lid),
  };

  return syntheticMesh([{ name: 'Hook', shape, openEdges: [4, 5, 5, 6, 6, 7, 7, 4] }]);
}

function twoPlates(): ArrayBuffer {
  return syntheticMesh([
    { name: 'Demo 1', shape: pyramid(20, 20), objectKey: '1', plate: 1 },
    { name: 'Demo 2', shape: pyramid(30, 30), at: [180, 0, 0], objectKey: '2', plate: 2 },
  ]);
}

/** A frame, four rails that share one mesh, and a lid, with the places they have when finished. */
function rack(): ArrayBuffer {
  const rail = box(60, 8, 6);
  const rails: SyntheticPart[] = [0, 1, 2, 3].map((copy) => ({
    name: 'Rail',
    shape: rail,
    at: [200, copy * 14, 0],
    objectKey: 'rail',
    plate: 2,
    copy,
    assembledAt: [copy % 2 ? 70 : 10, copy < 2 ? 10 : 62, copy < 2 ? 20 : 50],
  }));

  return syntheticMesh([
    {
      name: 'Base',
      shape: box(140, 80, 8),
      objectKey: 'base',
      plate: 1,
      assembledAt: [0, 0, 0],
    },
    ...rails,
    {
      name: 'Lid',
      shape: box(140, 80, 5),
      at: [0, 100, 0],
      objectKey: 'lid',
      plate: 1,
      assembledAt: [0, 0, 80],
    },
  ]);
}

/** One shape for each way a colour is known, and two that stay grey. */
function swatches(): ArrayBuffer {
  const shape = pyramid(24, 30);
  const keys = ['black', 'white', 'plate', 'printed', 'several', 'named', 'none'];

  return syntheticMesh(
    keys.map((key, index) => ({ name: key, shape, at: [index * 32, 0, 0], objectKey: key })),
  );
}

function colourOf(objectKey: string, sources: ShapeColours['sources']): ShapeColours {
  return { objectKey, plate: null, sources };
}

const SWATCH_COLOURS: readonly ShapeColours[] = [
  colourOf('black', { app: ['#000000'], file_shape: ['#c0392b'] }),
  colourOf('white', { file_shape: ['#ffffff'] }),
  colourOf('plate', { file_plate: ['#1f6fb2'] }),
  colourOf('printed', { last_print: ['#2e8b57'] }),
  colourOf('several', { file_shape: ['#e67e22', '#222222'] }),
  colourOf('named', { app: [null], file_shape: ['#c0392b'] }),
];

/** Many triangles, to feel and measure how a heavy preview behaves. */
export function heavyMesh(triangles: number): ArrayBuffer {
  const steps = Math.round(triangles / 16);

  return syntheticMesh([
    { name: 'Outer ring', shape: ringPart(40, 50, 0, 359, 0, 30, steps) },
    { name: 'Inner ring', shape: ringPart(20, 30, 0, 359, 0, 50, steps) },
  ]);
}

const MESHES: Record<string, () => ArrayBuffer> = {
  'sleeve-a': sleeve(18),
  'sleeve-b': sleeve(12),
  'open-box': openBox,
  'two-plates': twoPlates,
  swatches,
  rack,
  heavy: () => heavyMesh(300_000),
  'full-fails': rack,
  'full-making': rack,
  damaged: () => new ArrayBuffer(16),
};

const STEPS = 5;
const STEP_MS = 120;

/** Answers like the server, with a little waiting, so that the loading can be seen. */
@Injectable()
export class SyntheticMeshSource implements Pick<PreviewMeshSource, 'load'> {
  load(fileId: string, version: MeshVersion = 'light'): Observable<MeshDownload> {
    if (fileId === 'slow') {
      return concat(of({ kind: 'progress', loaded: 14_000, total: 39_000 } as const), NEVER);
    }

    if (fileId === 'making') {
      return refuse('preview_not_ready');
    }

    if (fileId === 'full-fails' && version === 'full') {
      return refuse('preview_failed');
    }

    if (fileId === 'full-making' && version === 'full') {
      return refuse('preview_not_ready');
    }

    const mesh = MESHES[fileId];

    if (!mesh) {
      return refuse('offline');
    }

    const data = mesh();
    const progress = Array.from({ length: STEPS }, (_, step) => ({
      kind: 'progress' as const,
      loaded: Math.round((data.byteLength * (step + 1)) / STEPS),
      total: data.byteLength,
    }));

    return from([...progress, { kind: 'done' as const, data }]).pipe(
      concatMap((download) => of(download).pipe(delay(STEP_MS))),
    );
  }
}

function refuse(code: string): Observable<never> {
  const problem = new ApiProblem({
    kind: code === 'offline' ? 'offline' : 'problem',
    status: code === 'offline' ? 0 : 404,
    code,
    detail: code,
  });

  return throwError(() => problem);
}

/** A drawing in place of the saved picture of a real model. */
const PICTURE =
  'data:image/svg+xml,' +
  encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 300"><path d="M90 200 200 240 310 200 ' +
      '310 110 200 80 90 110Z" fill="#555c57"/><path d="M90 110 200 150 310 110 200 80Z" ' +
      'fill="#8a918c"/></svg>',
  );

function source(fileId: string, change: Partial<ModelViewSource> = {}): ModelViewSource {
  return {
    title: 'Split Ethernet sleeve, revision b',
    fileId,
    fileName: `${fileId}.stl`,
    standing: { kind: 'readable' },
    pictureUrl: PICTURE,
    full: null,
    holeCount: 0,
    isUnitAssumed: false,
    ...change,
  };
}

export interface ViewScene {
  name: string;
  source: ModelViewSource;
  factor: number | null;
  layouts: readonly { name: string; layout: ViewLayout }[];
  /** A click chooses a part, and the others fade. */
  choosesParts: boolean;
}

const AS_SAVED = [{ name: 'As saved', layout: { kind: 'as_saved' } as const }];

function scene(
  name: string,
  shown: ModelViewSource,
  options: Partial<Pick<ViewScene, 'factor' | 'layouts' | 'choosesParts'>> = {},
): ViewScene {
  return { name, source: shown, factor: 1, layouts: AS_SAVED, choosesParts: false, ...options };
}

/** In the order of board G8, then the pages with plates and parts. */
export const VIEW_SCENES: readonly ViewScene[] = [
  scene('Normal', source('sleeve-b', { isUnitAssumed: true })),
  scene('1. Loading', source('slow')),
  scene('2. Didn’t load', source('no-connection')),
  scene('3. Light version', source('rack', { full: { triangles: 4_200_000, bytes: 212_000_000 } })),
  scene('3. Full one fails', source('full-fails', { full: { triangles: 250_000, bytes: 9e6 } })),
  scene(
    '3. Full one being made',
    source('full-making', { full: { triangles: 250_000, bytes: 9e6 } }),
  ),
  scene('4. Damaged', source('open-box', { holeCount: 1 })),
  scene('5. Unit unknown', source('sleeve-a'), { factor: null }),
  scene(
    '7. Not reached',
    source('sleeve-b', { standing: { kind: 'unreachable', since: '2026-01-15T16:40:00Z' } }),
  ),
  scene(
    '8. Not opened',
    source('grommet', { fileName: 'desk-grommet.step', standing: { kind: 'not_opened' } }),
  ),
  scene(
    '9. Too big',
    source('house', {
      fileName: 'garden-house.3mf',
      standing: { kind: 'too_big', unpackedBytes: 1.4e9, limitBytes: 1e9 },
    }),
  ),
  scene('13. Being made', source('making', { pictureUrl: null })),
  scene('14. Can’t be read', source('damaged', { fileName: 'sleeve-c.stl' })),
  scene('No shape', source('gcode', { standing: { kind: 'no_shape' } })),
  scene('Filament colours', source('swatches', { colours: SWATCH_COLOURS })),
  scene('Two plates', source('two-plates'), {
    layouts: [
      { name: 'Side by side', layout: { kind: 'plates', order: ['1', '2'] } },
      { name: 'Plate 2', layout: { kind: 'one_plate', plate: '2' } },
    ],
  }),
  scene('Several parts', source('rack'), {
    choosesParts: true,
    layouts: [
      { name: 'All parts', layout: { kind: 'all_parts' } },
      { name: 'One plate', layout: { kind: 'one_plate', plate: '2' } },
      { name: 'Taken apart', layout: { kind: 'taken_apart' } },
      { name: 'Assembled', layout: { kind: 'assembled' } },
    ],
  }),
  scene('Heavy', source('heavy')),
];

function side(label: string, change: Partial<CompareSide> = {}): CompareSide {
  return {
    modelId: 'sleeve',
    modelName: 'Split Ethernet sleeve',
    revisionId: label,
    label,
    status: label === 'b' ? 'fits' : 'poor_fit',
    isInUse: label === 'b',
    view: source(`sleeve-${label}`, { title: `Split Ethernet sleeve, revision ${label}` }),
    factor: 1,
    unitOrigin: 'assumed',
    unit: null,
    ...change,
  };
}

const LEFT = side('a');

const RIGHT = side('b');

const ROWS: readonly CompareRow[] = [
  {
    key: 'height',
    left: { kind: 'length', mm: 18 },
    right: { kind: 'length', mm: 12 },
    difference: { code: 'height', mm: -6 },
  },
  {
    key: 'footprint',
    left: { kind: 'footprint', widthMm: 27, depthMm: 27 },
    right: { kind: 'footprint', widthMm: 27, depthMm: 27 },
    difference: { code: 'same' },
  },
  {
    key: 'note',
    left: { kind: 'text', text: 'Lip did not sit flat' },
    right: { kind: 'text', text: 'Shorter collar' },
    difference: null,
  },
  {
    key: 'material',
    left: { kind: 'unknown' },
    right: { kind: 'text', text: 'PETG' },
    difference: { code: 'cannot_compare' },
  },
  {
    key: 'used',
    left: { kind: 'unknown' },
    right: { kind: 'grams', grams: '12.700', isExact: false },
    difference: { code: 'cannot_compare' },
  },
  {
    key: 'result',
    left: { kind: 'result', result: 'printed_poor_fit' },
    right: { kind: 'result', result: 'printed_fits' },
    difference: null,
  },
];

function comparison(change: Partial<Comparison> = {}): Comparison {
  return { left: LEFT, right: RIGHT, sameness: null, rows: ROWS, ...change };
}

export const COMPARE_SCENES: readonly { name: string; comparison: Comparison }[] = [
  { name: 'Two revisions', comparison: comparison() },
  {
    name: '1. One without preview',
    comparison: comparison({ left: side('a', { view: null, factor: null }) }),
  },
  {
    name: '2. Neither',
    comparison: comparison({
      left: side('a', { view: null, factor: null }),
      right: side('b', { view: null, factor: null }),
    }),
  },
  { name: '3. Same file', comparison: comparison({ sameness: 'same_file' }) },
  { name: '4. Same shape', comparison: comparison({ sameness: 'same_shape' }) },
  {
    name: '5. Units',
    comparison: comparison({ left: side('a', { unitOrigin: 'owner', unit: 'mm' }) }),
  },
  { name: '6. Loading', comparison: comparison({ left: side('a', { view: source('slow') }) }) },
  {
    name: '7. One didn’t load',
    comparison: comparison({ left: side('a', { view: source('no-connection') }) }),
  },
  {
    name: '10. Not in use',
    comparison: comparison({ right: side('b', { isInUse: false, status: 'not_checked' }) }),
  },
  {
    name: '11. Two models',
    comparison: comparison({
      right: side('b', { modelId: 'first-try', modelName: 'Cable sleeve, first try' }),
    }),
  },
  {
    name: 'One unit unknown',
    comparison: comparison({ left: side('a', { factor: null, unitOrigin: 'unknown' }) }),
  },
  {
    name: 'Inches',
    comparison: comparison({
      right: side('b', { factor: 25.4, unitOrigin: 'owner', unit: 'inch' }),
    }),
  },
];

export const REVISION_CHOICES: readonly RevisionChoice[] = [
  { revisionId: 'b', label: 'b', note: 'Shorter collar', isNewest: true },
  { revisionId: 'a', label: 'a', note: 'Lip did not sit flat', isNewest: false },
];
