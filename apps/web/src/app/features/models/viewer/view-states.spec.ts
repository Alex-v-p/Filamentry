import type { MeshLoadState } from '../../../shared/viewer/mesh-load';
import type { MeshInfo } from '../../../shared/viewer/viewer-types';
import { isTooLarge } from './load-limits';
import type { ModelViewSource, ViewShape } from './view-source';
import { ViewFacts, describeView } from './view-states';
import { bytesText, progressText, shapesOf, trianglesText } from './view-text';

const SOURCE: ModelViewSource = {
  title: 'Sample, revision 1',
  fileId: 'f1',
  fileName: 'sample.stl',
  standing: { kind: 'readable' },
  pictureUrl: '/picture',
  full: null,
  holeCount: 0,
  isUnitAssumed: false,
};

const INFO: MeshInfo = {
  size: { x: 108, y: 34, z: 20 },
  unit: null,
  simplified: false,
  componentCount: 2,
  canAssemble: false,
  hasHoleEdges: true,
};

const shape = (name: string, isShown = true): ViewShape => ({
  id: name,
  name,
  objectKey: null,
  plate: null,
  isShown,
  isHighlighted: false,
});

function facts(change: Partial<ViewFacts> = {}, source: Partial<ModelViewSource> = {}): ViewFacts {
  return {
    source: { ...SOURCE, ...source },
    load: { kind: 'shown' },
    hasWebGl: true,
    isContextLost: false,
    isLight: false,
    fullVersion: 'fine',
    info: INFO,
    factor: 1,
    shapes: [shape('Left half'), shape('Right half')],
    showsDimensions: false,
    showsHoles: false,
    offered: ['download', 'add_file', 'check_again', 'read_again', 'use_mm', 'use_inches'],
    unreachableSince: null,
    ...change,
  };
}

/** What the owner can press, in order. */
const buttonsOf = (given: ViewFacts) =>
  describeView(given).cells.flatMap(({ buttons }) => buttons.map(({ does }) => does));

const codesOf = (given: ViewFacts) => describeView(given).cells.map(({ code }) => code);

const loading: MeshLoadState = { kind: 'loading', loaded: 14_000, total: 39_000 };

const FULL = { triangles: 4_200_000, bytes: 212_000_000 };

/** The numbered cells of board G8. 12 (tips) and 15 (full screen) are no state of the file. */
describe('describeView', () => {
  it('1: shows the picture while loading, with how much has arrived', () => {
    const view = describeView(facts({ load: loading }));

    expect(view.stage).toBe('picture');
    expect(view.progress).toEqual({
      text: 'Loading 3D view, 14 of 39 kB',
      percent: expect.closeTo(35.9, 1),
    });
  });

  it('1: makes up no percentage when the server gives no total', () => {
    const view = describeView(facts({ load: { ...loading, total: null } }));

    expect(view.progress?.percent).toBeNull();
  });

  it.each<MeshLoadState>([{ kind: 'stopped' }, { kind: 'failed', isConnection: true }])(
    '2: keeps the picture and offers 3D again after %o',
    (load) => {
      expect(describeView(facts({ load })).stage).toBe('picture');
      expect(codesOf(facts({ load }))).toEqual(['picture_only']);
      expect(buttonsOf(facts({ load }))).toEqual(['show_3d']);
    },
  );

  it('2: calls the file fine only when nothing says otherwise', () => {
    const text = (isConnection: boolean) =>
      describeView(facts({ load: { kind: 'failed', isConnection } })).cells[0].text;

    expect(text(true)).toContain('fine');
    expect(text(false)).not.toContain('fine');
  });

  it('3: says that it is the light version, and opens the full one', () => {
    const light = facts({ isLight: true }, { full: FULL });

    expect(codesOf(light)).toEqual(['light']);
    expect(describeView(light).cells[0].text).toContain('4.2 million triangles, 212 MB');
    expect(buttonsOf(light)).toEqual(['open_full', 'show_shapes']);
  });

  it('3: calls a simplified shape light, also when nobody knows about a full one', () => {
    const simplified = facts({ info: { ...INFO, simplified: true }, isLight: true });
    const [cell] = describeView(simplified).cells;

    expect(cell).toMatchObject({ code: 'light', buttons: [] });
    expect(cell.badge).toBeDefined();
  });

  it('3: warns of a heavy full version only', () => {
    const text = (fullVersion: ViewFacts['fullVersion']) =>
      describeView(facts({ isLight: true, fullVersion }, { full: FULL })).cells[0].text;

    expect(text('heavy')).toContain('freeze');
    expect(text('fine')).not.toContain('freeze');
    expect(text('failed')).not.toContain('freeze');
  });

  it('3: keeps the model while the full version is being made', () => {
    const waiting = facts({ isLight: true, load: { kind: 'shown_light' } }, { full: FULL });

    expect(describeView(waiting).stage).toBe('model');
    expect(codesOf(waiting)).toEqual(['light', 'making']);
    expect(buttonsOf(waiting)).toEqual(['show_shapes']);
  });

  it('4: tells of holes, and shows them only when the preview has them', () => {
    const damaged = { holeCount: 3 };

    expect(buttonsOf(facts({}, damaged))).toEqual(['toggle_holes', 'download']);
    expect(buttonsOf(facts({ info: { ...INFO, hasHoleEdges: false } }, damaged))).toEqual([
      'download',
    ]);
    expect(codesOf(facts({}, { holeCount: null }))).toEqual(['shown']);
  });

  it('5: shows an unknown unit as unknown and offers the size it would give', () => {
    const unknown = facts({ factor: null, showsDimensions: true });
    const [cell] = describeView(unknown).cells;

    expect(cell.code).toBe('unit_unknown');
    expect(cell.buttons.map(({ label }) => label)).toEqual([
      'Millimetres, 108 × 34 × 20 mm',
      'Inches',
    ]);
  });

  it('6: keeps the picture in a browser without 3D', () => {
    const view = describeView(facts({ hasWebGl: false, load: { kind: 'idle' } }));

    expect(view).toMatchObject({ stage: 'picture', cells: [{ code: 'no_webgl', buttons: [] }] });
  });

  it('7: shows the saved picture and since when the files are away', () => {
    const away = facts(
      { unreachableSince: '17:40' },
      { standing: { kind: 'unreachable', since: '2026-01-15T16:40:00Z' } },
    );

    expect(describeView(away).stage).toBe('picture');
    expect(describeView(away).cells[0].badge?.text).toContain('17:40');
    expect(buttonsOf(away)).toEqual(['check_again']);
  });

  it('8 and 9: names a file that is kept but never opened', () => {
    const attached = facts({}, { standing: { kind: 'not_opened' } });
    const large = facts(
      {},
      { standing: { kind: 'too_big', unpackedBytes: 1.4e9, limitBytes: 1e9 } },
    );

    expect(describeView(attached).words?.text).toBe('sample.stl');
    expect(buttonsOf(attached)).toEqual(['download', 'add_file']);
    expect(describeView(large).cells[0].text).toContain('1.4 GB when unpacked');
    expect(buttonsOf(large)).toEqual(['download']);
  });

  it('10: says so when the lines are in millimetres nobody confirmed', () => {
    const assumed = { isUnitAssumed: true };

    expect(codesOf(facts({ showsDimensions: true }, assumed))).toEqual(['assumed_unit']);
    expect(codesOf(facts({}, assumed))).toEqual(['shown']);
  });

  it('11: says which shape is hidden and brings it back', () => {
    const hidden = facts({ shapes: [shape('Left half'), shape('Right half', false)] });

    expect(describeView(hidden).cells[0].heading).toContain('Right half');
    expect(buttonsOf(hidden)).toEqual(['show_all']);
  });

  it('13: waits without a button, and offers another try once it takes too long', () => {
    expect(describeView(facts({ load: { kind: 'making' } })).words?.icon).toBe('busy');
    expect(buttonsOf(facts({ load: { kind: 'making' } }))).toEqual([]);
    expect(buttonsOf(facts({ load: { kind: 'overdue' } }))).toEqual(['try_again']);
  });

  it('14: names a shape that cannot be read, also when there is a picture', () => {
    const unreadable = facts({ load: { kind: 'unreadable' } });

    expect(describeView(unreadable).words?.text).toBe('sample.stl');
    expect(buttonsOf(unreadable)).toEqual(['download', 'read_again']);
  });

  it('adds up what is true of a shape that is shown', () => {
    const everything = facts({ isLight: true, factor: null }, { full: FULL, holeCount: 1 });

    expect(codesOf(everything)).toEqual(['light', 'damaged', 'unit_unknown']);
  });

  it('gives no button for what the page cannot do', () => {
    const closed = { offered: [] };

    expect(buttonsOf(facts({ ...closed, factor: null }))).toEqual([]);
    expect(buttonsOf(facts({ ...closed, load: { kind: 'unreadable' } }))).toEqual([]);
    expect(buttonsOf(facts(closed, { standing: { kind: 'not_opened' } }))).toEqual([]);
  });

  it('has words instead of a broken picture when there is none', () => {
    const view = describeView(facts({ load: { kind: 'stopped' } }, { pictureUrl: null }));

    expect(view).toMatchObject({ stage: 'words', words: { text: 'sample.stl' } });
  });
});

describe('the light version', () => {
  it('starts above 1 million triangles or 50 MB on a computer', () => {
    expect(isTooLarge({ triangles: 1_000_000, bytes: 50e6 }, false)).toBe(false);
    expect(isTooLarge({ triangles: 1_000_001, bytes: 1 }, false)).toBe(true);
    expect(isTooLarge({ triangles: 1, bytes: 50e6 + 1 }, false)).toBe(true);
  });

  it('starts above 300,000 triangles or 15 MB on a phone or tablet', () => {
    expect(isTooLarge({ triangles: 300_000, bytes: 15e6 }, true)).toBe(false);
    expect(isTooLarge({ triangles: 300_001, bytes: 1 }, true)).toBe(true);
    expect(isTooLarge({ triangles: 1, bytes: 15e6 + 1 }, true)).toBe(true);
  });
});

describe('amounts in the view', () => {
  it('writes both amounts of a download in the unit of the whole', () => {
    expect(progressText(900_000, 3_000_000)).toBe('1 of 3 MB');
    expect(progressText(14_000, null)).toBe('14 kB');
    expect([39_000, 212e6, 1.4e9, 999_900].map(bytesText)).toEqual([
      '39 kB',
      '212 MB',
      '1.4 GB',
      '1 MB',
    ]);
    expect(trianglesText(680_000)).toBe('680,000 triangles');
  });

  it('tells shapes apart that have no name or the same one', () => {
    const component = (name: string | null) => ({
      id: '',
      name,
      objectKey: null,
      plate: null,
      visible: true,
      highlighted: false,
    });
    const names = shapesOf(['Rail', null, 'Rail', 'Lid'].map(component)).map(({ name }) => name);

    expect(names).toEqual(['Rail 1', 'Shape 2', 'Rail 2', 'Lid']);
  });
});
