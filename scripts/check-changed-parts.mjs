// How check-changed splits one pytest run into parts that run side by side. Pure functions, so
// scripts/check-changed.test.mjs can test them without Docker.

const PYTEST_PASSED = 0
const PYTEST_NO_TESTS_RAN = 5

/** Starting a container costs a few seconds, so a part is only worth it for this many files. */
const MIN_FILES_PER_PART = 6

export function countParts(fileCount, maxParts) {
  return Math.max(1, Math.min(maxParts, Math.floor(fileCount / MIN_FILES_PER_PART)))
}

/**
 * Every file lands in exactly one part. Heaviest first, each into the part that is lightest so
 * far; `weightOf` only has to be a rough stand-in for how long the file's tests take.
 */
export function splitIntoParts(files, partCount, weightOf) {
  const parts = Array.from({ length: partCount }, () => ({ files: [], weight: 0 }))
  const heaviestFirst = [...files].sort((left, right) => weightOf(right) - weightOf(left) || left.localeCompare(right))

  for (const file of heaviestFirst) {
    const lightest = parts.reduce((best, part) => (part.weight < best.weight ? part : best))

    lightest.files.push(file)
    lightest.weight += weightOf(file)
  }

  return parts.filter((part) => part.files.length).map((part) => part.files.sort())
}

/**
 * The exit status one pytest run over all the files would have had. A part with nothing to run
 * (status 5) neither fails the others nor hides their failures; only when every part had
 * nothing to run is that the answer. A null status (killed, or never started) is a failure.
 */
export function combineStatuses(statuses) {
  const failure = statuses.find((status) => status !== PYTEST_PASSED && status !== PYTEST_NO_TESTS_RAN)

  if (failure !== undefined) return failure ?? 1

  return statuses.includes(PYTEST_PASSED) ? PYTEST_PASSED : PYTEST_NO_TESTS_RAN
}

/** The `FAILED` and `ERROR` lines of pytest's short summary. */
export function failedTests(output) {
  return output.split('\n').filter((line) => /^(FAILED|ERROR) \S/.test(line))
}
