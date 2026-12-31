import type { MeshLoadState } from '../../../shared/viewer/mesh-load';
import type { MeshInfo } from '../../../shared/viewer/viewer-types';
import type { ModelViewSource } from '../viewer/view-source';
import { revisionOptions } from './choose-sides';
import type { CompareDifference, CompareRow, CompareSide, Comparison } from './compare-types';
import {
  amountText,
  asksBeforeUse,
  differenceText,
  isRealDifference,
  mainButton,
  messagesOf,
  overlayWords,
  rowTitle,
  scaleWords,
  shownRows,
  titleOf,
} from './compare-words';
import { drawingFactors, overlayProblem, sideState } from './side-state';

const VIEW: ModelViewSource = {
  title: 'Sample',
  fileId: 'f1',
  fileName: 'sample.stl',
  standing: { kind: 'readable' },
  pictureUrl: null,
  full: null,
  holeCount: 0,
  isUnitAssumed: true,
};

function side(label: string, change: Partial<CompareSide> = {}): CompareSide {
  return {
    modelId: 'm1',
    modelName: 'Sample',
    revisionId: label,
    label,
    status: 'fits',
    isInUse: label === 'b',
    view: VIEW,
    factor: 1,
    unitOrigin: 'assumed',
    unit: null,
    ...change,
  };
}

const HEIGHT: CompareRow = {
  key: 'height',
  left: { kind: 'length', mm: 18 },
  right: { kind: 'length', mm: 12 },
  difference: { code: 'height', mm: -6 },
};

function comparison(change: Partial<Comparison> = {}): Comparison {
  return { left: side('a'), right: side('b'), sameness: null, rows: [HEIGHT], ...change };
}

describe('the words of Compare', () => {
  it.each<[CompareDifference, string]>([
    [{ code: 'height', mm: -6 }, '6 mm shorter'],
    [{ code: 'height', mm: 6.04 }, '6 mm taller'],
    [{ code: 'height', mm: 0.01 }, 'Same'],
    [{ code: 'footprint', widthMm: 0, depthMm: 0 }, 'Same'],
    [{ code: 'footprint', widthMm: 4, depthMm: -2.5 }, '4 mm wider, 2.5 mm less deep'],
    [{ code: 'grams', grams: '0.500', isExact: false }, '0.5 g more'],
    [{ code: 'grams', grams: '-0.500', isExact: true }, '0.50 g less'],
    [{ code: 'grams', grams: '0.000', isExact: false }, 'Same'],
    [{ code: 'seconds', seconds: 120 }, '2 min longer'],
    [{ code: 'cannot_compare' }, 'Can’t compare'],
  ])('writes %o', (difference, text) => {
    expect(differenceText(difference)).toBe(text);
  });

  it('never writes an unknown amount as a number', () => {
    expect(amountText({ kind: 'unknown' })).toBe('Unknown');
    expect(amountText({ kind: 'grams', grams: '', isExact: false })).toBe('Unknown');
    expect(isRealDifference({ code: 'cannot_compare' })).toBe(false);
  });

  it('leaves out a row only when both sides have nothing', () => {
    const note = (left: string | null): CompareRow => ({
      key: 'note',
      left: left === null ? null : { kind: 'text', text: left },
      right: null,
      difference: null,
    });

    expect(shownRows(comparison({ rows: [note(null)] }))).toEqual([]);
    expect(shownRows(comparison({ rows: [note('First try')] }))).toHaveLength(1);
  });

  it('says beside the height which side is assumed', () => {
    const one = comparison({ left: side('a', { unitOrigin: 'owner', unit: 'mm' }) });
    const none = comparison({
      left: side('a', { unitOrigin: 'file' }),
      right: side('b', { unitOrigin: 'file' }),
    });

    expect(rowTitle(HEIGHT, comparison())).toBe('Height, assumed mm');
    expect(rowTitle(HEIGHT, one)).toBe('Height, b assumed mm');
    expect(rowTitle(HEIGHT, none)).toBe('Height');
  });

  it('compares no sizes and names the side when one unit is unknown', () => {
    const footprint: CompareRow = {
      key: 'footprint',
      left: { kind: 'footprint', widthMm: 27, depthMm: 27 },
      right: { kind: 'footprint', widthMm: 30, depthMm: 27 },
      difference: { code: 'footprint', widthMm: 3, depthMm: 0 },
    };
    const unknown = comparison({
      left: side('a', { factor: null, unitOrigin: 'unknown' }),
      rows: [HEIGHT, footprint],
    });

    for (const row of shownRows(unknown)) {
      expect(row.left).toEqual({ kind: 'unknown' });
      expect(row.right).not.toEqual({ kind: 'unknown' });
      expect(row.difference).toEqual({ code: 'cannot_compare' });
    }

    expect(overlayWords(unknown, 80)).not.toContain('18 mm');
    expect(scaleWords(unknown, false)).toMatch(/Not at the same scale.*revision a/);
  });

  it('names the model of an unknown size, and says nothing of scale when both are unknown', () => {
    const unknown = { factor: null, unitOrigin: 'unknown' } as const;
    const twoModels = comparison({
      right: side('1', { ...unknown, modelId: 'm2', modelName: 'Other' }),
    });
    const both = comparison({ left: side('a', unknown), right: side('b', unknown) });

    expect(scaleWords(twoModels, false)).toMatch(/size of Other, revision 1 is unknown/);
    expect(scaleWords(both, false)).toBeNull();
  });

  it('warns when one unit was chosen and the other is assumed', () => {
    const units = (left: Partial<CompareSide>) =>
      messagesOf(comparison({ left: side('a', left) })).map(({ setUnitOf }) => setUnitOf?.label);

    expect(units({ unitOrigin: 'owner', unit: 'inch' })).toEqual(['b']);
    expect(units({ unitOrigin: 'assumed' })).toEqual([]);
    expect(units({ unitOrigin: 'unknown', factor: null })).toEqual([]);
  });

  it('names the revision on the right on the dark button, and two models have none', () => {
    const notInUse = comparison({ right: side('c', { isInUse: false }) });
    const twoModels = comparison({ right: side('b', { modelId: 'm2', modelName: 'Other' }) });

    expect(mainButton(comparison())).toEqual({ action: 'print', label: 'Print revision b' });
    expect(mainButton(notInUse)).toEqual({ action: 'use', label: 'Use revision c' });
    expect(mainButton(twoModels)).toBeNull();
    expect(titleOf(twoModels)).toBe('Compare Sample and Other');
  });

  it('asks before using a revision that did not fit or failed', () => {
    const statuses = ['fits', 'not_checked', 'poor_fit', 'print_failed'] as const;

    expect(statuses.map((status) => asksBeforeUse(side('c', { status })))).toEqual([
      false,
      false,
      true,
      true,
    ]);
  });

  it('says which model of the overlay is see-through, by where the slider stands', () => {
    expect(overlayWords(comparison(), 80)).toBe(
      'See-through: a, 18 mm high. Solid: b, 12 mm high.',
    );
    expect(overlayWords(comparison(), 20)).toMatch(/^Solid: a.*See-through: b/);
  });

  it('keeps the revision of the other side in the list, but not to choose', () => {
    const options = revisionOptions(
      [
        { revisionId: 'b', label: 'b', note: 'Shorter collar', isNewest: true },
        { revisionId: 'a', label: 'a', note: null, isNewest: false },
      ],
      'a',
    );

    expect(options[0]).toMatchObject({ detail: 'Shorter collar, newest', unavailable: undefined });
    expect(options[1].unavailable).toBeTruthy();
  });
});

describe('the previews of Compare', () => {
  const state = (change: Partial<CompareSide>, load: MeshLoadState = { kind: 'shown' }) =>
    sideState({ side: side('a', change), isBothWithoutFile: false, load, canDraw: true });

  it('offers another try only where that can help', () => {
    const canRetry = (load: MeshLoadState) => {
      const shown = state({}, load);

      return shown.kind === 'words' && shown.canRetry;
    };

    expect(canRetry({ kind: 'failed', isConnection: true })).toBe(true);
    expect(canRetry({ kind: 'unreadable' })).toBe(false);
    expect(canRetry({ kind: 'making' })).toBe(false);
  });

  it('needs both previews, 3D and both units for Overlay, but waits while they load', () => {
    const both = [side('a'), side('b')];
    const shown = { kind: 'shown' } as const;
    const loading = { kind: 'loading' } as const;
    const missing = state({ view: null });

    expect(overlayProblem(both, [shown, loading], true)).toBeNull();
    expect(overlayProblem(both, [shown, missing], true)).toBeTruthy();
    expect(overlayProblem(both, [shown, shown], false)).toBeTruthy();
    expect(
      overlayProblem([both[0], side('b', { factor: null })], [shown, shown], true),
    ).toBeTruthy();
  });

  it('draws a shape without a unit as large as the other one, not as millimetres', () => {
    const info = (x: number) => ({ size: { x, y: 1, z: 1 } }) as MeshInfo;

    expect(
      drawingFactors({ factor: 25.4, info: info(2) }, { factor: null, info: info(10) }).right,
    ).toBeCloseTo(5.08);
    expect(drawingFactors({ factor: 25.4, info: info(2) }, { factor: 1, info: info(10) })).toEqual({
      left: 25.4,
      right: 1,
    });
  });
});
