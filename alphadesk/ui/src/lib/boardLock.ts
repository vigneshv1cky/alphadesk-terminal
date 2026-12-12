import { useSyncExternalStore } from "react"

/** THE LAYOUT LOCK (2026-12-12, the owner: "adding a lock in place would be
 * good", after the board became draggable).
 *
 * One switch for every board in this browser: locked, a tile cannot be moved
 * or resized by a gesture, so a slip of the mouse cannot undo an arrangement.
 * The tiles stay exactly where they are drawn, the grips and edge handles
 * go, and the Customize panel (an explicit act) still works. It is kept in
 * this browser and not on the account: the account holds WHAT the board
 * looks like, and the lock is about how careful THIS hand should be (a phone
 * cannot drag at all). Unlocked is the default, because dragging is a
 * feature a reader has to be able to find.
 */

export const LOCK_KEY = "alphadesk.board.locked"

/** What is stored: "1" is locked, anything else (or nothing) is not. */
export function parseLocked(raw: string | null | undefined): boolean {
  return raw === "1"
}

const listeners = new Set<() => void>()

// What this page was last told, so a click is honoured even where storage
// cannot be written (private mode). Null until then: storage decides.
let memory: boolean | null = null

function read(): boolean {
  try { return parseLocked(localStorage.getItem(LOCK_KEY)) } catch { return false }
}

export function setBoardLocked(on: boolean): void {
  try {
    if (on) localStorage.setItem(LOCK_KEY, "1")
    else localStorage.removeItem(LOCK_KEY)
  } catch { /* the lock lasts until the page is closed */ }
  memory = on
  listeners.forEach(f => f())
}

function subscribe(cb: () => void) {
  listeners.add(cb)
  // Another tab of the app locks or unlocks: this one follows.
  const onStorage = (e: StorageEvent) => { if (e.key === LOCK_KEY || e.key === null) { memory = null; cb() } }
  window.addEventListener("storage", onStorage)
  return () => { listeners.delete(cb); window.removeEventListener("storage", onStorage) }
}

const snapshot = () => memory ?? read()

/** Whether the boards are locked, and the switch. */
export function useBoardLocked(): [boolean, (on: boolean) => void] {
  const locked = useSyncExternalStore(subscribe, snapshot, () => false)
  return [locked, setBoardLocked]
}
