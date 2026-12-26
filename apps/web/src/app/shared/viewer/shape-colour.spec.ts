import { ShapeColours, colourOfShape } from './shape-colour';

const SHAPE = { objectKey: 'lid', plate: '1' };

const known = (sources: ShapeColours['sources'], plate: string | null = null) => [
  { objectKey: 'lid', plate, sources },
];

describe('the colour of a shape', () => {
  it('takes the first source that is known, with its origin', () => {
    const all: ShapeColours['sources'] = {
      app: ['#111111'],
      file_shape: ['#222222'],
      file_plate: ['#333333'],
      last_print: ['#444444'],
    };
    const { app, ...file } = all;
    const { file_shape, ...plate } = file;

    expect(colourOfShape(known(all), SHAPE)).toEqual({ hex: '#111111', origin: 'app' });
    expect(colourOfShape(known(file), SHAPE)?.origin).toBe('file_shape');
    expect(colourOfShape(known(plate), SHAPE)?.origin).toBe('file_plate');
    expect(colourOfShape(known({ last_print: ['#444444'] }), SHAPE)?.origin).toBe('last_print');
  });

  it('draws a shape of several colours in its main one', () => {
    const several = known({ file_shape: ['#aa0000', '#00bb00'] });

    expect(colourOfShape(several, SHAPE)?.hex).toBe('#aa0000');
  });

  it.each<[string, ShapeColours['sources']]>([
    ['only a name is known', { app: [null], file_shape: ['#222222'] }],
    ['any colour is accepted', { app: [], last_print: ['#444444'] }],
    ['the main colour has only a name', { file_shape: [null, '#222222'] }],
    ['the value is no colour', { file_shape: ['white'] }],
    ['nothing is known', {}],
  ])('never guesses when %s', (_, sources) => {
    expect(colourOfShape(known(sources), SHAPE)).toBeNull();
  });

  it('lets a higher source for every plate beat a lower one for this plate', () => {
    const app = known({ app: ['#ff0000'] });

    expect(colourOfShape([...app, ...known({ file_plate: ['#0000ff'] }, '1')], SHAPE)).toEqual({
      hex: '#ff0000',
      origin: 'app',
    });
    expect(colourOfShape([...app, ...known({}, '1')], SHAPE)?.hex).toBe('#ff0000');
  });

  it('keeps to the shape and its plate', () => {
    const plates = [
      ...known({ app: ['#111111'] }),
      ...known({ app: ['#222222'] }, '2'),
      { objectKey: 'base', plate: null, sources: { app: ['#333333'] } },
    ];

    expect(colourOfShape(plates, SHAPE)?.hex).toBe('#111111');
    expect(colourOfShape(plates, { objectKey: 'lid', plate: '2' })?.hex).toBe('#222222');
    expect(colourOfShape(plates, { objectKey: 'rail', plate: '1' })).toBeNull();
  });
});
