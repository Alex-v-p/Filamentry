import guide from '../../../../../../docs/guide.md' with { loader: 'text' };
import { GUIDE_SECTIONS } from './guide-link';
import { parseGuide } from './guide-markdown';

describe('the setup guide', () => {
  const blocks = parseGuide(guide);

  it('has exactly the sections that the app links to', () => {
    const anchors = blocks.flatMap((block) =>
      block.kind === 'heading' && block.anchor ? [block.anchor] : [],
    );

    expect(anchors).toEqual([...GUIDE_SECTIONS]);
  });

  it('draws HTML in the file as text, never as elements', () => {
    const [block] = parseGuide('<img src=x> and `<b>`');

    expect(block).toEqual({
      kind: 'paragraph',
      parts: [
        { kind: 'text', text: '<img src=x> and ' },
        { kind: 'code', text: '<b>' },
      ],
    });
  });
});
