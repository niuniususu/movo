/**
 * Lightweight cross-component signal for job result changes.
 *
 * The final source of truth for job results is the server artifact list
 * (`GET /api/job-artifacts?sessionId=`); JobCards bumps this revision when a
 * job reaches a terminal state (or exposes an artifact) so the host can refresh
 * the 产出物 badge/drawer. Nothing here is a source of display data.
 */
import { ref } from 'vue'

/** Bumped whenever a subscribed job reports a terminal state / artifact. */
export const jobResultRevision = ref(0)

export function notifyJobResultChange(_jobId?: string): void {
  jobResultRevision.value += 1
}
