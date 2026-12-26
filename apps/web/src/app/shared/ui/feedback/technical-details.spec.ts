import { TestBed } from '@angular/core/testing';

import { ApiProblem } from '../../../core/api/problem';
import { Clipboard } from './clipboard';
import { TechnicalDetails, technicalFacts } from './technical-details';

describe('technicalFacts', () => {
  it('never carries the message of the error', () => {
    const problem = new ApiProblem({
      kind: 'problem',
      status: 503,
      code: 'database_not_ready',
      detail: 'could not connect to /var/run/db',
      correlationId: '7f3a-21c9',
    });

    const facts = technicalFacts(
      problem,
      'Loading the library',
      Date.parse('2026-01-15T17:16:04Z'),
    );

    expect(facts).toEqual({
      when: 'Thu 15 Jan, 18:16:04',
      what: 'Loading the library',
      answer: '503, database not ready',
      reference: '7f3a-21c9',
    });
  });
});

describe('TechnicalDetails', () => {
  it('says that the details were copied', async () => {
    TestBed.configureTestingModule({
      providers: [{ provide: Clipboard, useValue: { write: () => Promise.resolve(true) } }],
    });

    const fixture = TestBed.createComponent(TechnicalDetails);
    const element = fixture.nativeElement as HTMLElement;

    fixture.componentRef.setInput('facts', technicalFacts(null, 'Loading the library', 0));
    await fixture.whenStable();
    element.querySelector('button')!.click();
    await fixture.whenStable();

    expect(element.querySelector('[role="status"]')!.textContent).toBe('Details copied');
  });
});
