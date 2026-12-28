import {
  type EditPlate,
  type PartProgress,
  type Progress,
  partText,
  piecesText,
  plateText,
  platesWith,
  platesText,
  otherPartsText,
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

  it('keeps a partly good plate counted while saying a piece is still needed', () => {
    const partlyGood = { ...progress(13, 14), plates_done: 11, plates_total: 11 };

    expect(platesText(partlyGood)).toBe('11 plates counted so far. 1 piece still needed.');
    expect(platesText({ ...partlyGood, plates_unknown: 1 })).toBe(
      '11 plates counted so far. Some pieces couldn’t be counted.',
    );
    expect(platesText({ ...partlyGood, pieces_ready: 14 })).toBe('11 of 11 plates');
    expect(platesText({ ...partlyGood, plates_done: 0, plates_total: 1 })).toBe('0 of 1 plate');
  });

  it('names optional parts separately from the parts that are ready', () => {
    const part = (kind: PartProgress['kind']) => ({ kind }) as PartProgress;

    expect(otherPartsText([part('needed')], [part('optional'), part('test')])).toBe(
      '1 part ready, 1 optional part, 1 test part',
    );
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
