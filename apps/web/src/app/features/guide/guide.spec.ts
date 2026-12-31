import { TestBed } from '@angular/core/testing';
import { ActivatedRoute, provideRouter } from '@angular/router';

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

  it('puts the keyboard at the section it was opened at', async () => {
    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        { provide: ActivatedRoute, useValue: { snapshot: { fragment: 'reset' } } },
      ],
    });
    // jsdom lays nothing out, so it has no scrolling of its own.
    Element.prototype.scrollIntoView = () => undefined;

    const fixture = TestBed.createComponent(GuidePage);

    document.body.append(fixture.nativeElement);
    await fixture.whenStable();

    expect(document.activeElement?.id).toBe('reset');
    fixture.nativeElement.remove();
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

  it('draws a line as written and lets a long setting name break only between its words', async () => {
    TestBed.configureTestingModule({ providers: [provideRouter([])] });

    const fixture = TestBed.createComponent(GuidePage);
    const page = fixture.nativeElement as HTMLElement;

    await fixture.whenStable();

    const paragraph = blocks.find(
      (block) => block.kind === 'paragraph' && block.parts.some((part) => part.kind === 'code'),
    );

    if (paragraph?.kind !== 'paragraph') {
      throw new Error('The guide has no paragraph with a setting name.');
    }

    // No space appears between a part and the comma or full stop that follows it.
    const written = paragraph.parts.map((part) => part.text).join('');
    const drawn = [...page.querySelectorAll('p')].map((element) => element.textContent);

    expect(drawn).toContain(written);

    const setting = [...page.querySelectorAll('code')].find(
      (element) => element.textContent === 'FILAMENTRY_SESSION_COOKIE_SECURE=true',
    )!;

    // Three underscores and the equals sign, and no break after the last piece.
    expect(setting.querySelectorAll('wbr')).toHaveLength(4);
    expect(setting.lastElementChild!.textContent).toBe('true');
  });
});
