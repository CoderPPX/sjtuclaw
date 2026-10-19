// Pending-interaction run state (approval banner, ask_user card). Pure so the
// guards - which are the whole point - can be tested without a DOM.

/** How each kind of pending card is stored on a run, and the status it parks in. */
const KINDS = {
  approval: { field: "pendingApproval", idField: "approval_id", status: "approval" },
  ask: { field: "pendingAsk", idField: "ask_id", status: "ask" },
};

/**
 * Hide the card while its decision is on the wire.
 *
 * A mismatched id means the run already moved on to a newer request, so the
 * newer one must survive.
 */
export function clearPending(runs, key, kind, id) {
  const { field, idField } = KINDS[kind];
  const run = runs[key];
  if (!run || run[field]?.[idField] !== id) return runs;
  return { ...runs, [key]: { ...run, [field]: null, status: "streaming" } };
}

/**
 * Put the card back after a decision failed to submit.
 *
 * The run is still parked on that request, so the stream will not resume
 * without it. Only while nothing is pending: a newer request - of either kind -
 * owns the banner from then on.
 */
export function restorePending(runs, key, kind, interaction, generation) {
  const { field, status } = KINDS[kind];
  const run = runs[key];
  if (generation != null && run?.generation !== generation) return runs;
  if (!run || Object.values(KINDS).some((pending) => run[pending.field])) return runs;
  return { ...runs, [key]: { ...run, [field]: interaction, status } };
}
