import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import guide from '../../../../../../docs/guide.md' with { loader: 'text' };
import { GUIDE_SECTIONS } from './guide-link';
import { parseGuide } from './guide-markdown';
import { GuidePage } from './guide-page';
import { Clipboard } from '../../shared/ui/feedback/clipboard';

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

  it('says so when the browser does not let a command be copied', async () => {
    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        { provide: Clipboard, useValue: { write: () => Promise.resolve(false) } },
      ],
    });

    const fixture = TestBed.createComponent(GuidePage);
    const page = fixture.nativeElement as HTMLElement;

    await fixture.whenStable();
    page.querySelector('button')!.click();
    await fixture.whenStable();

    expect(page.querySelectorAll('[role="status"]')).toHaveLength(1);
  });
});
