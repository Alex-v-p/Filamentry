import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { Provider } from '@angular/core';

import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { answer, setUpOrganise } from '../../library/select/organise-testing';
import { FailedPlate } from './failed-plate';

describe('FailedPlate', () => {
  afterEach(cleanUpPage);

  it('draws nothing for a proposal that can be accepted', async () => {
    const http = await setUpOrganise([provideRouter([]) as unknown as Provider]);
    const fixture = TestBed.createComponent(FailedPlate);

    fixture.componentRef.setInput('proposalId', 'p1');
    await settle();
    await answer(http, '/api/v1/planner/proposals/p1', {
      state: 'proposal',
      can_accept: true,
      shortages: [],
      causes: [{ code: 'print_failed', facts: {} }],
    });

    expect(fixture.nativeElement.textContent.trim()).toBe('');
  });
});
