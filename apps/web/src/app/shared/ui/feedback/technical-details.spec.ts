import { ApiProblem } from '../../../core/api/problem';
import { technicalFacts } from './technical-details';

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
