import { parseModel } from './scene-model';
import { box, syntheticMesh } from './testing/synthetic-mesh';

describe('parseModel', () => {
  it('ties the lines around a hole to their own shape of the object', async () => {
    const part = { shape: box(10, 10, 10), objectKey: 'case', copy: 0 };
    const model = await parseModel(
      syntheticMesh([
        { ...part, name: 'closed', shapeNumber: 0 },
        { ...part, name: 'open', shapeNumber: 1, openEdges: [4, 5] },
      ]),
    );

    const [closed, open] = model.components;

    expect([closed.name, open.name]).toEqual(['closed', 'open']);
    expect(model.holeEdges.map(({ componentId }) => componentId)).toEqual([open.id]);
  });
});
