import { SHEETS, cellPosition, labelPages, sheetById } from './label-sheets';
import { SpoolLabel, chosenAtFirst, emptyWeightText } from './label-data';

const label = (id: string, changes: Partial<SpoolLabel> = {}) =>
  ({ id, wasPrinted: false, isSample: false, ...changes }) as SpoolLabel;

const fiveLabels = ['a', 'b', 'c', 'd', 'e'];

describe('label sheets', () => {
  it('puts five labels starting at 4 on labels 4 to 8', () => {
    const [page, ...more] = labelPages(sheetById('a4-24'), fiveLabels, 4);

    expect(page.cells.slice(0, 9)).toEqual([null, null, null, 'a', 'b', 'c', 'd', 'e', null]);
    expect(page.used).toBe(3);
    expect(more).toEqual([]);
  });

  it('starts the second page at its first label', () => {
    const pages = labelPages(sheetById('a4-24'), fiveLabels, 22);

    expect(pages).toHaveLength(2);
    expect(pages[1].cells.slice(0, 2)).toEqual(['d', 'e']);
  });

  it('has one label per page on a label printer, and no first free label', () => {
    expect(labelPages(sheetById('printer'), fiveLabels, 4)).toHaveLength(5);
  });

  it('has no page without labels', () => {
    expect(labelPages(sheetById('a4-21'), [], 1)).toEqual([]);
  });

  it('fits every sheet on its paper with the margins of D4', () => {
    for (const sheet of SHEETS) {
      const last = cellPosition(sheet, sheet.columns * sheet.rows - 1);

      const right = sheet.pageWidth - last.left - sheet.labelWidth;
      const bottom = sheet.pageHeight - last.top - sheet.labelHeight;

      expect(right).toBeCloseTo(sheet.marginLeft, 0);
      expect(bottom).toBeCloseTo(sheet.marginTop, 0);
    }
  });
});

describe('what a label says and which are ticked', () => {
  it('says unknown, never 0, without an empty weight', () => {
    expect(emptyWeightText(null, false)).toBe('empty weight unknown');
    expect(emptyWeightText('199.00', true)).toBe('empty about 199 g');
  });

  it('ticks the spools that were asked for', () => {
    const labels = [label('a'), label('b', { wasPrinted: true })];

    expect([...chosenAtFirst(labels, ['b'])]).toEqual(['b']);
  });

  it('else ticks what was never printed, without samples beside own spools', () => {
    const labels = [label('a'), label('b', { wasPrinted: true }), label('c', { isSample: true })];

    expect([...chosenAtFirst(labels, [])]).toEqual(['a']);
    expect([...chosenAtFirst([label('c', { isSample: true })], [])]).toEqual(['c']);
  });
});
