import {
  type EditPlate,
  type PartProgress,
  type Progress,
  partText,
  piecesText,
  plateText,
  platesWith,
} from './build-words';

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

  it('words what is left as one total, so no piece is counted twice', () => {
    const part = (printing: number, planned: number) =>
      ({
        ready: 0,
        needed: 8,
        to_confirm: 0,
        printing,
        planned,
        still_to_do: 8,
        spare: 0,
      }) as PartProgress;

    expect(partText(part(2, 2))).toBe('0 of 8 ready, 8 to go: 2 printing now, 2 planned');
    expect(partText(part(0, 0))).toBe('0 of 8 ready, 8 still to do');
  });
});
