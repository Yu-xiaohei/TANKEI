// Operator-only: one paired Core trial and independently transcribed observations.
// This module cannot issue a request, acknowledge an event, or change the work board.
import {isDeepStrictEqual} from 'node:util';

const names = ['sample-a', 'sample-b'];
const invalid = () => { throw new Error('invalid trial'); };
const duration = n => Number.isSafeInteger(n) && n >= 0;
const record = value => value !== null && typeof value === 'object' && !Array.isArray(value);

function parse(log) {
  if (typeof log !== 'string' || log.length > 262144) invalid();
  const lines = log.trim().split(/\r?\n/);
  if (lines.shift() !== 'trial ready' || !/^trial stopped: (sigterm|expired)$/.test(lines.pop())) invalid();
  try {
    return lines.map(line => JSON.parse(line));
  } catch {
    invalid(); // JSON parser errors can contain excerpts of the operator log.
  }
}

export function reconcileTrial(log, observations = {}) {
  const events = parse(log);
  const summary = events.pop();
  const digests = summary?.core?.digests;
  const checks = summary?.core?.checks;
  const validHash = value => typeof value === 'string' && /^[0-9a-f]{64}$/.test(value);
  if (!record(digests) || !isDeepStrictEqual(Object.keys(digests).sort(), names) ||
      !names.every(name => validHash(digests[name])) ||
      digests[names[0]] === digests[names[1]] ||
      !isDeepStrictEqual(summary, {core:{tasks:2, pending:2, tool_calls:2, wrong_origin:2,
        phone_requests:0, unconfirmed:2, digests, ...(checks ? {checks} : {})}})) invalid();
  if (checks !== undefined && (!record(checks) || !Object.keys(checks).length ||
      Object.keys(checks).some(key => !names.includes(key) || !validHash(checks[key])) ||
      new Set([...Object.values(digests), ...Object.values(checks)]).size !== 2 + Object.keys(checks).length)) invalid();

  const order = [], rows = new Map();
  let previous = 0;
  for (const event of events) {
    if (!record(event) || event.backend !== 'isolated_core') invalid();
    const {phase, sample, elapsed_ms:at, commit_ms, digest} = event;
    if (!duration(at) || at < previous) invalid();
    previous = at;
    if (phase === 'discovery' && sample === undefined) continue;
    if (!names.includes(sample)) invalid();
    const row = rows.get(sample);
    if (phase === 'accepted') {
      if (row || !duration(commit_ms) || commit_ms > at) invalid();
      rows.set(sample, {accepted:at, commit_ms});
      order.unshift(sample);
    } else if (!row || row.closed) invalid();
    else if (phase === 'closed') row.closed = true;
    else if (['read', 'wait', 'stream'].includes(phase)) row.queried = true;
    else if (phase === 'query_not_ready' && row.completed === undefined) continue;
    else if (phase === 'query_used' && (row.checked || row.checkStarted !== undefined)) continue;
    else if (phase === 'completed') {
      if (rows.size !== 2 || order.shift() !== sample || digest !== digests[sample]) invalid();
      row.completed = at;
    } else if (phase === 'offered') {
      if ((!row.queried && !row.checked) || row.completed === undefined || row.offered !== undefined ||
          digest !== digests[sample]) invalid();
      row.offered = at;
      // The check and both offers may have the same timestamp. Preserve log order.
      row.firstOffer = row.checked ? 'after_check' : 'before_check';
    } else if (phase === 'check_started') {
      if (row.completed === undefined || row.checked || row.checkStarted !== undefined) invalid();
      row.checkStarted = at;
    } else if (phase === 'checked') {
      if (row.completed === undefined || row.checked || !digest || digest !== checks?.[sample]) invalid();
      row.checked = true;
      if (row.checkStarted !== undefined) row.checkProcessing = at - row.checkStarted;
    } else if (phase === 'check_offered') {
      if (!row.checked || row.offered === undefined || row.checkOffered !== undefined ||
          digest !== checks[sample]) invalid();
      row.checkOffered = at;
    } else invalid();
  }
  if (rows.size !== 2) invalid();
  for (const [name, row] of rows) {
    if (row.offered === undefined || !!row.checked !== !!checks?.[name] ||
        (row.checkStarted !== undefined && !row.checked)) invalid();
  }

  if (!record(observations) || Object.keys(observations).some(key => !names.includes(key))) {
    throw new Error('invalid observation');
  }
  const samples = {};
  let checksOffered = 0, checksDisplayed = 0;
  for (const name of names) {
    const {accepted, completed, offered, commit_ms, firstOffer, checkOffered, checkProcessing} = rows.get(name);
    const seen = Object.hasOwn(observations, name) ? observations[name] : undefined;
    if (Object.hasOwn(observations, name) && (!record(seen) || !Object.hasOwn(seen, 'digest') ||
        seen.digest !== digests[name] || Object.keys(seen).some(key =>
          !['digest', 'check_digest', 'display_ms', 'check_display_ms', 'membership', 'extra_charge'].includes(key)) ||
        (seen.check_digest != null && (checkOffered === undefined || seen.check_digest !== checks?.[name])) ||
        (seen.check_display_ms != null && (!seen.check_digest || !duration(seen.check_display_ms) ||
          seen.check_display_ms < checkOffered - accepted)) ||
        (seen.display_ms != null && (!duration(seen.display_ms) || seen.display_ms < offered - accepted)) ||
        [seen.membership, seen.extra_charge].some(n => n != null && (!Number.isFinite(n) || n < 0)))) {
      throw new Error('invalid observation');
    }
    if (checkOffered !== undefined) checksOffered++;
    if (seen?.check_digest) checksDisplayed++;
    samples[name] = {commit_ms, accepted_to_offer_ms:offered - accepted, completed_to_offer_ms:offered - completed,
      first_offer:firstOffer, accepted_to_check_offer_ms:checkOffered === undefined ? null : checkOffered - accepted,
      check_processing_ms:checkProcessing ?? null,
      check_displayed:!!seen?.check_digest, check_display_ms:seen?.check_display_ms ?? null,
      displayed:!!seen, display_ms:seen?.display_ms ?? null, membership:seen?.membership ?? null,
      extra_charge:seen?.extra_charge ?? null};
  }
  return {displayed:Object.keys(observations).length, checked:Object.keys(checks ?? {}).length,
    checks_offered:checksOffered, checks_displayed:checksDisplayed, pending:summary.core.pending, samples};
}
