import { ApiProblem } from './problem';
import { quickFixtures } from './quick-fixtures';

it('keeps the original reason, errors and row identity without duplicating them', () => {
  const issue = quickFixtures.conflict;
  const problem = ApiProblem.fromBody({
    code: issue.code,
    status: 409,
    detail: 'Review changes.',
    errors: [{ field: issue.field, message: issue.message }],
    context: { issues: [issue, quickFixtures.warning] },
  })!;

  expect(problem.issues).toEqual([issue, quickFixtures.warning]);
  expect(problem.detail).toBe('Review changes.');
  expect(problem.fieldError(issue.field)).toBe(issue.message);
  expect(problem.fieldErrors).toHaveLength(1);
});

it('keeps old field-only refusals actionable and ignores malformed issue data', () => {
  const problem = ApiProblem.fromBody({
    code: 'invalid_input',
    errors: [{ field: 'name', message: 'Enter a name.' }],
    context: { issues: [{}, null] },
  })!;

  expect(problem.issues).toEqual([
    { kind: 'error', code: 'invalid_input', field: 'name', message: 'Enter a name.' },
  ]);
});

it('keeps unknown, estimated, held, refused and reversed outcomes distinct', () => {
  const { unknown, estimate, forecast, refused, saved, undone } = quickFixtures;

  expect(unknown.lines[0].suggested_g).toBeNull();
  expect(estimate.lines[0]).toMatchObject({ suggested_g: '24', origin: 'slicer' });
  expect(forecast.rows[0]).toMatchObject({ estimate_g: '24', reserved_g: '29' });
  expect(forecast.rows[1].estimate_g).toBeNull();
  expect(refused.stored).toBe(false);
  expect(undone.event_id).not.toEqual(saved.event_id);
  expect(undone.undo).toBeNull();
});
