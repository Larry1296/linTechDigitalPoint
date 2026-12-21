import { useEffect, useState } from "react";
import { api } from "../../core/api/client";
import { useAuth } from "../../core/auth/AuthContext";
import { businessCurrency } from "../../core/organization/presentation";

const money = (value) => `${businessCurrency()} ${Number(value || 0).toLocaleString(undefined, { maximumFractionDigits: 2 })}`;
const day = (value) => new Date(`${String(value).slice(0, 10)}T12:00:00`).toLocaleDateString("en-KE", { day: "numeric", month: "short" });

// Money taken out of an investment and not spent yet (2026-12-21, owner: "i cannot withdraw from investment just to
// invest again"). It is in the business's till, drawer or bank already; the forms that spend money offer it first. Only those who may see investments ask for it.
export function useMoneyToSpend() {
  const { user } = useAuth();
  const allowed = Boolean(user?.permissions?.includes("accounting.view_investment"));
  const [taken, setTaken] = useState([]);
  const reload = async () => allowed && api("/api/v1/accounting/expenses/to-spend/")
    .then((rows) => setTaken(Array.isArray(rows) ? rows : [])).catch(() => setTaken([]));
  useEffect(() => { void reload(); }, [allowed]);
  return { taken, reload };
}

// "KSh 1,000 taken out on 21 Dec for rent, in the Lipa na M-Pesa till"
export const takenWords = (row) => `${money(row.left)}${Number(row.left) < Number(row.amount) ? ` left of ${money(row.amount)}` : ""} taken out on ${day(row.on)}${row.for ? ` for ${row.for}` : ""}, in ${row.place}`;

// The one a payment most likely comes from: the same amount, else the smallest that covers it, else the oldest.
export function likelyTaken(rows, amount) {
  const need = Number(amount) || 0;
  if (!rows.length || !need) return rows[0] || null;
  return rows.find((row) => Math.abs(Number(row.left) - need) < 0.005)
    || [...rows].filter((row) => Number(row.left) > need).sort((a, b) => Number(a.left) - Number(b.left))[0] || rows[0];
}

// What paying ``amount`` from it leaves, or where the rest of a bigger payment comes from.
export function takenLeaves(row, amount) {
  const left = Math.round((Number(row.left) - (Number(amount) || 0)) * 100) / 100;
  return left > 0.004 ? `${money(left)} of it stays to be spent.` : left < -0.004 ? `The other ${money(-left)} also comes out of ${row.place}.` : "All of it is spent.";
}
