/** The sheets a label can be printed on, in millimetres (D4, "Labels"). */

export type SheetId = 'a4-24' | 'a4-21' | 'printer' | 'plain';

export interface Sheet {
  id: SheetId;

  name: string;

  pageWidth: number;

  pageHeight: number;

  labelWidth: number;

  labelHeight: number;

  columns: number;

  rows: number;

  marginLeft: number;

  marginTop: number;

  columnGap: number;

  /** Cutting lines are printed. */
  hasCuttingLines: boolean;

  /** A sheet of labels can be used a second time; plain paper and a label printer can't. */
  hasFirstFree: boolean;
}

const A4 = { pageWidth: 210, pageHeight: 297 };

const A4_24 = {
  ...A4,
  labelWidth: 70,
  labelHeight: 37,
  columns: 3,
  rows: 8,
  marginLeft: 0,
  marginTop: 0.5,
  columnGap: 0,
};

export const SHEETS: readonly Sheet[] = [
  {
    ...A4_24,
    id: 'a4-24',
    name: 'A4, 24 labels of 70 × 37 mm',
    hasCuttingLines: false,
    hasFirstFree: true,
  },
  {
    ...A4,
    id: 'a4-21',
    name: 'A4, 21 labels of 63.5 × 38.1 mm',
    labelWidth: 63.5,
    labelHeight: 38.1,
    columns: 3,
    rows: 7,
    marginLeft: 7.2,
    marginTop: 15.1,
    columnGap: 2.5,
    hasCuttingLines: false,
    hasFirstFree: true,
  },
  {
    id: 'printer',
    name: 'Label printer, 62 × 29 mm',
    pageWidth: 62,
    pageHeight: 29,
    labelWidth: 62,
    labelHeight: 29,
    columns: 1,
    rows: 1,
    marginLeft: 0,
    marginTop: 0,
    columnGap: 0,
    hasCuttingLines: false,
    hasFirstFree: false,
  },
  {
    ...A4_24,
    id: 'plain',
    name: 'Plain A4, cut them yourself',
    hasCuttingLines: true,
    hasFirstFree: false,
  },
];

export function sheetById(id: SheetId): Sheet {
  return SHEETS.find((sheet) => sheet.id === id)!;
}

export function isSheetId(value: unknown): value is SheetId {
  return SHEETS.some((sheet) => sheet.id === value);
}

export function labelsPerPage(sheet: Sheet): number {
  return sheet.columns * sheet.rows;
}

export interface Position {
  left: number;

  top: number;
}

/** Where the label of this cell starts; cells count from 0, left to right, top to bottom. */
export function cellPosition(sheet: Sheet, cell: number): Position {
  const column = cell % sheet.columns;
  const row = Math.floor(cell / sheet.columns);

  return {
    left: sheet.marginLeft + column * (sheet.labelWidth + sheet.columnGap),
    top: sheet.marginTop + row * sheet.labelHeight,
  };
}

export interface LabelPage<Label> {
  /** One entry per cell: null for one that is left blank. */
  cells: (Label | null)[];

  /** Cells before the first free one, only on the first page. */
  used: number;
}

/** `firstFree` counts from 1 and only counts for the first page. */
export function labelPages<Label>(
  sheet: Sheet,
  labels: readonly Label[],
  firstFree: number,
): LabelPage<Label>[] {
  const size = labelsPerPage(sheet);
  const used = sheet.hasFirstFree ? firstFree - 1 : 0;
  const cells: (Label | null)[] = [...Array<null>(used).fill(null), ...labels];
  const pages: LabelPage<Label>[] = [];

  for (let start = 0; start < cells.length; start += size) {
    const page = cells.slice(start, start + size);

    pages.push({
      cells: [...page, ...Array<null>(size - page.length).fill(null)],
      used: start === 0 ? used : 0,
    });
  }

  return labels.length ? pages : [];
}
