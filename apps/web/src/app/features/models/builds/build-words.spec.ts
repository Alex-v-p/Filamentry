import { type EditPlate, type Progress, piecesText, plateText, platesWith } from './build-words';

const progress = (ready: number, needed: number, unknown = 0) =>
  ({ pieces_ready: ready, pieces_needed: needed, plates_unknown: unknown }) as Progress;

const plate = (number: string, ...parts: string[]) =>
  ({ number, name: null, part_names: parts }) as EditPlate;

describe('build words', () => {
  it('keeps unknown plates apart from the count and never calls them 0', () => {
    expect(piecesText(progress(4, 14, 1))).toBe('4 of 14 pieces, unknown for 1 plate');
    expect(piecesText(progress(0, 0))).toBe('No needed parts');
  });

  it('offers the plate with only the part first and names what comes along', () => {
    const found = platesWith(
      [plate('06', 'Grille', 'Hood'), plate('07', 'Hood'), plate('08', 'Frame')],
      'Hood',
    );

    expect(found.map((one) => plateText(one, 'Hood'))).toEqual([
      'Plate 07: Hood only',
      'The whole of plate 06, with Grille too',
    ]);
  });
});
