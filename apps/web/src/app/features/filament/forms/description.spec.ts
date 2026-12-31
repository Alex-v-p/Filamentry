import type { components } from '../../../core/api/generated/api';
import { descriptionBody, descriptionOf } from './description';

type SpoolView = components['schemas']['SpoolView'];

function stored(changes: Partial<SpoolView>): SpoolView {
  const spool = {
    label: 'Black A',
    material: 'PETG',
    colour_name: 'Black',
    colour_hex: '#2A2D2B',
    brand: null,
    price: null,
    bought_net_g: null,
    ...changes,
  };

  return spool as SpoolView;
}

function savedAfterRenaming(spool: SpoolView) {
  return descriptionBody({ ...descriptionOf(spool), name: 'Black Z' }, spool);
}

describe('editing a spool', () => {
  it.each([
    ['a colour name without a code', 'Teal', null],
    ['a chip name without a code', 'Black', null],
    ['a chip name with its own code', 'Black', '#111111'],
  ])('keeps %s as it was stored', (_case, name, hex) => {
    const body = savedAfterRenaming(stored({ colour_name: name, colour_hex: hex }));

    expect(body).toMatchObject({ colour_name: name, colour_hex: hex, bought_net_g: null });
  });

  it('takes the code of a colour that is chosen anew', () => {
    const spool = stored({ colour_name: 'Teal', colour_hex: null });
    const body = descriptionBody({ ...descriptionOf(spool), colour: 'White' }, spool);

    expect(body).toMatchObject({ colour_name: 'White', colour_hex: '#F7F7F4' });
  });
});
