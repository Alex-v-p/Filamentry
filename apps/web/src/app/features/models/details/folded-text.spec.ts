import { TestBed } from '@angular/core/testing';
import { describe, expect, it } from 'vitest';

import { FoldedText } from './folded-text';

async function show(text: string): Promise<HTMLElement> {
  const fixture = TestBed.createComponent(FoldedText);

  fixture.componentRef.setInput('text', text);
  fixture.componentRef.setInput('name', 'description');
  await fixture.whenStable();

  return fixture.nativeElement;
}

describe('a long text', () => {
  it.each(['long '.repeat(100), 'a\nb\nc\nd\ne'])('can be opened completely', async (text) => {
    expect((await show(text)).querySelector('button')).not.toBeNull();
  });

  it('has nothing to open when it is short', async () => {
    expect((await show('For a 25 mm hole.')).querySelector('button')).toBeNull();
  });
});
