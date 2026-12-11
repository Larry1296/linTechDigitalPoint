import { api } from "../api/client";

// The business dashboard's figures, kept in memory only (never on the phone's storage) for the person and business
// they were read for. The workspace asks for them as it opens, alongside the dashboard's own code, and coming back to
// the dashboard shows the last figures at once while fresh ones load.
const kept = new Map();
const asking = new Map();

const keyFor = (user, query = "") => `${user?.id ?? user?.username}|${user?.organization?.id}|${query}`;

export function keptSnapshot(user, query) {
  return kept.get(keyFor(user, query)) || null;
}

export function loadSnapshot(user, query = "") {
  const key = keyFor(user, query);
  if (!asking.has(key)) {
    asking.set(key, api("/api/v1/inventory/dashboard/" + query)
      .then((data) => { kept.set(key, data); return data; })
      .finally(() => asking.delete(key)));
  }
  return asking.get(key);
}

// Only the owner's dashboard reads these figures; an employee's is their own.
export function prefetchSnapshot(user) {
  if (!user?.organization || user.roles?.[0] === "EMPLOYEE" || keptSnapshot(user, "")) return;
  loadSnapshot(user, "").catch(() => {});
}

export function forgetSnapshots() {
  kept.clear();
}
