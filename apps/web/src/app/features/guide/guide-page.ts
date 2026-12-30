import { NgTemplateOutlet } from '@angular/common';
import { Component, ElementRef, afterNextRender, inject, signal } from '@angular/core';
import { Title } from '@angular/platform-browser';
import { ActivatedRoute } from '@angular/router';

import guide from '../../../../../../docs/guide.md' with { loader: 'text' };
import { Clipboard } from '../../shared/ui/feedback/clipboard';
import { parseGuide } from './guide-markdown';

/**
 * The setup guide (docs/design/D9.md): one column, no header, readable without signing in. Its text
 * is part of the build, so it works without the server and without internet.
 */
@Component({
  selector: 'app-guide-page',
  imports: [NgTemplateOutlet],
  templateUrl: './guide-page.html',
  host: { class: 'mx-auto block max-w-[752px] px-4 py-12' },
})
export class GuidePage {
  protected readonly blocks = parseGuide(guide);

  /** The command that was copied last. */
  protected readonly copied = signal<string | null>(null);

  /** The command that the browser didn't let us copy, such as over http on the home network. */
  protected readonly notCopied = signal<string | null>(null);

  private readonly clipboard = inject(Clipboard);

  constructor() {
    inject(Title).setTitle('Setup guide, Filamentry');

    const route = inject(ActivatedRoute);
    const element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

    // A link from the app opens the guide at its section, which exists only after this page draws.
    afterNextRender(() => {
      const anchor = route.snapshot.fragment;
      const section = anchor ? element.ownerDocument.getElementById(anchor) : null;

      if (section && element.contains(section)) {
        section.scrollIntoView();
        // Otherwise Tab and Enter would start at the top, on another section's command. A heading
        // takes focus only by script, so it gets no place in the tab order.
        section.tabIndex = -1;
        section.focus({ preventScroll: true });
      }
    });
  }

  /** A long setting name breaks after a `_` or `=`, not in the middle of a word. */
  protected breakable(code: string): string[] {
    return code.split(/(?<=[_=])/);
  }

  protected async copy(command: string): Promise<void> {
    const isCopied = await this.clipboard.write(command);

    this.copied.set(isCopied ? command : null);
    this.notCopied.set(isCopied ? null : command);
  }
}
