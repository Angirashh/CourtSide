import { openDB, type DBSchema, type IDBPDatabase } from 'idb'
import type { ScoreUpdatePayload } from './api/live-matches'

// Phase 2.2's point-tapping outbox (architecture.md S:6.3): "Outbox in IndexedDB keyed by
// match_id -- only the latest payload per match is kept; resend on reconnect/visibility
// change." Pure storage, no React/hooks here -- 2.2.3 wires this into the actual tapping
// interaction (write here first, then attempt the network call; on failure/offline, leave
// it queued for 2.2.1's reconnect flush to resend).
//
// Genuinely new to this frontend -- no prior IndexedDB usage exists anywhere in this
// codebase to follow a convention from.

const DB_NAME = 'courtside-live-outbox'
const DB_VERSION = 1
const STORE_NAME = 'pending-scores'

interface LiveOutboxSchema extends DBSchema {
  [STORE_NAME]: {
    key: string // match_id
    value: ScoreUpdatePayload
  }
}

let dbPromise: Promise<IDBPDatabase<LiveOutboxSchema>> | null = null

function getDb(): Promise<IDBPDatabase<LiveOutboxSchema>> {
  if (!dbPromise) {
    dbPromise = openDB<LiveOutboxSchema>(DB_NAME, DB_VERSION, {
      upgrade(db) {
        db.createObjectStore(STORE_NAME)
      },
    })
  }
  return dbPromise
}

/** Overwrites any previously-queued payload for this match -- only the latest point taken
    matters once an earlier one is superseded, same "latest payload wins" rule the server's
    own `seq` check applies. */
export async function putPending(matchId: string, payload: ScoreUpdatePayload): Promise<void> {
  const db = await getDb()
  await db.put(STORE_NAME, payload, matchId)
}

export async function getPending(matchId: string): Promise<ScoreUpdatePayload | undefined> {
  const db = await getDb()
  return db.get(STORE_NAME, matchId)
}

export async function clearPending(matchId: string): Promise<void> {
  const db = await getDb()
  await db.delete(STORE_NAME, matchId)
}

/** Every match_id with a payload still waiting to be resent -- 2.2.1's reconnect flush uses
    this to know what to retry without the caller needing to track match ids itself. */
export async function listPendingMatchIds(): Promise<string[]> {
  const db = await getDb()
  return db.getAllKeys(STORE_NAME)
}
