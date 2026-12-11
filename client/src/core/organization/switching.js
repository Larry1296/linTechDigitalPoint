import { api } from "../api/client";

// Moving to another business or branch. Kept apart from the onboarding pages so the workspace's frame does not carry them.
export async function switchBusiness(id) {
  await api("/api/v1/tenancy/select/", {method:"POST",body:JSON.stringify({organization_id:Number(id)})});
  // A document reload discards all old-tenant component state and pending UI work.
  window.location.assign("/admin/dashboard");
}

export async function switchBranch(id) {
  return api("/api/v1/tenancy/select-branch/", {method:"POST", body:JSON.stringify({branch_id:Number(id)})});
}
