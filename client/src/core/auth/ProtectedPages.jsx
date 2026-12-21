import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, Outlet, useLocation } from "react-router-dom";
import { ShieldCheck } from "lucide-react";
import { api } from "../api/client";
import { PasswordField } from "../../components/forms/PasswordField";
import { FormError } from "../../components/forms/FormNotice";
import { Loading } from "../../components/States";
import { PinField } from "./PinField";
import { LockCountdown, WARNING_MS } from "./LockCountdown";
import { setPrivateGate } from "./privateGate";
import { PageClosed } from "../data/liveRefresh";

const STATUS = "/api/v1/auth/protected/";
// A private page left untouched this long locks again, so figures are not left on a screen customers can see.
export const PRIVATE_IDLE_MS = 5 * 60 * 1000;
// Every private page closed, as when the workspace locks.
const closeAll = (current) => current && { ...current,
  pages: Object.fromEntries(Object.entries(current.pages).map(([key, info]) => [key, { ...info, unlocked: false }])) };
// The sign-in ran out or the workspace locked: the page just closes, with nothing said (2026-12-03, owner). Signing in
// or unlocking again is handled by the app; the page checks itself once more after that.
const sessionEnded = (err) => [401, 423].includes(err?.status);
const pageOf = (pathname) => (pathname.startsWith("/admin/investments") ? "investments" : "mpesa");

// The private pages (M-Pesa and investments) are the only pages that lock by themselves. Each opens only with a PIN,
// and each person has their own: the owner's, and each employee's for the pages the owner gave them, set by them the
// first time and reset only by the owner. Investments are the owner's alone. An open page locks again
// after five minutes untouched, with "Lock now", or when the workspace locks or they sign out.
// A page that locks is only hidden, never thrown away: its PIN brings it back exactly as it was left (a count half
// done, an open form, the place scrolled to). Leaving the page or signing out drops it.
export function ProtectedPages() {
  const { pathname } = useLocation();
  const page = pageOf(pathname);
  const [state, setState] = useState(null);
  const [error, setError] = useState("");
  const check = useCallback(() => api(STATUS).then((data) => { setError(""); setState(data.protected); })
    .catch((err) => { if (sessionEnded(err)) setState(closeAll); else setError(err.message); }), []);
  const lockNow = useCallback(() => api("/api/v1/auth/protected/lock/", { method: "POST" }).then((data) => setState(data.protected)).catch(() => {}), []);
  useEffect(() => {
    void check();
    const relock = () => void check();
    // The workspace locking closes every private page at once, here as on the server, so unlocking the workspace shows
    // the page's PIN form, never a glimpse of the page: only its own PIN opens it again.
    const close = () => setState(closeAll);
    window.addEventListener("protected-locked", relock);
    window.addEventListener("session-unlocked", relock);
    window.addEventListener("workspace-locked", close);
    window.addEventListener("session-expired", close);
    return () => {
      window.removeEventListener("protected-locked", relock);
      window.removeEventListener("session-unlocked", relock);
      window.removeEventListener("workspace-locked", close);
      window.removeEventListener("session-expired", close);
    };
  }, [check]);
  const open = Boolean(state?.pages[page]?.unlocked);
  const [warnEnds, keepOpen] = useIdleLock(open, lockNow);
  // The address whose page was opened here, kept while it is locked. Another address starts behind its own PIN.
  const [openedAt, setOpenedAt] = useState(null);
  const keep = open || (openedAt === pathname && Boolean(state?.pages[page]?.allowed));
  const keptAt = keep ? pathname : null;
  if (openedAt !== keptAt) setOpenedAt(keptAt);
  useEffect(() => { setPrivateGate({ page, open }); }, [page, open, state]);
  useEffect(() => () => setPrivateGate(null), []);
  if (!state) return error ? <FormError message={error} /> : <Loading />;
  return <>
    {open && <p className="protectedBar"><ShieldCheck size={16} aria-hidden="true" /> Private page. It locks after 5 minutes untouched.
      <button type="button" className="linkButton" onClick={() => void lockNow()}>Lock now</button></p>}
    {keep && <KeptPage key={pathname} open={open}><Outlet /></KeptPage>}
    {warnEnds != null && <LockCountdown endsAt={warnEnds} title={`${state.pages[page].label || "This page"} is about to lock`}
      message="Nobody has touched this private page for a while. It locks when the count reaches 0, and then opens again only with the PIN."
      onStay={keepOpen} onLockNow={() => void lockNow()} />}
    {!open && <LockArea><PrivatePageLock page={page} state={state} onOpen={setState} /></LockArea>}
  </>;
}

// The private page itself. While it is locked nothing of it shows or can be reached (a question it had open included),
// and it reads nothing; opened again, it is at the same place, in the box that was being typed in.
function KeptPage({ open, children }) {
  const node = useRef(null);
  const left = useRef({ top: 0, field: null });
  useLayoutEffect(() => {
    if (!open) return undefined;
    const { top, field } = left.current;
    if (top > 0) window.scrollTo({ top, behavior: "instant" });
    if (field?.isConnected) field.focus({ preventScroll: true });
    const page = node.current;
    const scrolled = () => { left.current.top = window.scrollY; };
    const focused = (event) => { left.current.field = event.target; };
    window.addEventListener("scroll", scrolled, { passive: true });
    page.addEventListener("focusin", focused);
    return () => { window.removeEventListener("scroll", scrolled); page.removeEventListener("focusin", focused); };
  }, [open]);
  useLayoutEffect(() => {
    document.documentElement.classList.toggle("privatePageClosed", !open);
    return () => document.documentElement.classList.remove("privatePageClosed");
  }, [open]);
  return <div ref={node} style={{ display: open ? "contents" : "none" }} inert={!open} aria-hidden={open ? undefined : true}>
    <PageClosed.Provider value={!open}>{children}</PageClosed.Provider>
  </div>;
}

// The private page's lock card sits in the middle of what is left of the screen below the bar and back link, whole
// and with no scrolling: the area stretches from where it starts down to the bottom of the screen, kept right as the
// screen turns or resizes, and the page is brought back to its top so the card is in view.
function LockArea({ children }) {
  const area = useRef(null);
  useEffect(() => {
    const node = area.current;
    if (!node) return;
    if (window.scrollY > 0) window.scrollTo(0, 0);
    const fit = () => {
      const top = node.getBoundingClientRect().top + window.scrollY;
      const screen = window.visualViewport?.height || window.innerHeight;
      node.style.minHeight = `${Math.max(0, screen - top - 12)}px`;
    };
    fit();
    window.addEventListener("resize", fit);
    window.visualViewport?.addEventListener("resize", fit);
    return () => { window.removeEventListener("resize", fit); window.visualViewport?.removeEventListener("resize", fit); };
  }, []);
  return <div ref={area} className="protectedLockArea">{children}</div>;
}

// Locks the open private page once nobody has touched the screen or keyboard for PRIVATE_IDLE_MS, also while the tab
// was hidden or the computer asleep (the time is measured, not counted down). For the last 30 seconds a warning counts
// down; then only its "Keep it open" keeps the page open (touching elsewhere does not), so nobody answering locks it.
// Gives the time the page locks while the warning shows, or null.
function useIdleLock(open, lockNow) {
  const last = useRef(0);
  const warned = useRef(false);
  const [warnEnds, setWarnEnds] = useState(null);
  const keepOpen = useCallback(() => { last.current = Date.now(); warned.current = false; setWarnEnds(null); }, []);
  useEffect(() => {
    if (!open) { warned.current = false; setWarnEnds(null); return; }
    last.current = Date.now();
    const touched = (event) => { if (event.isTrusted && !warned.current) last.current = Date.now(); };
    const check = () => {
      const idle = Date.now() - last.current;
      if (idle >= PRIVATE_IDLE_MS) { warned.current = false; setWarnEnds(null); void lockNow(); }
      else if (idle >= PRIVATE_IDLE_MS - WARNING_MS && !warned.current) { warned.current = true; setWarnEnds(last.current + PRIVATE_IDLE_MS); }
    };
    const events = ["pointerdown", "keydown", "wheel", "touchstart"];
    for (const event of events) window.addEventListener(event, touched, { passive: true, capture: true });
    const timer = window.setInterval(check, 1000);
    document.addEventListener("visibilitychange", check);
    return () => {
      for (const event of events) window.removeEventListener(event, touched, { capture: true });
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", check);
    };
  }, [open, lockNow]);
  return [warnEnds, keepOpen];
}

function PrivatePageLock({ page, state, onOpen }) {
  const info = state.pages[page];
  const owner = state.is_owner;
  const [form, setForm] = useState({ password: "", pin: "", again: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // A PIN is numbers only: anything else typed into a PIN box is dropped as it is typed.
  const field = (key) => ({ value: form[key], readOnly: busy, required: true,
    onChange: (event) => setForm({ ...form, [key]: key === "password" ? event.target.value : event.target.value.replace(/\D/g, "").slice(0, 6) }) });
  async function send(body) {
    setBusy(true); setError("");
    try {
      const data = await api("/api/v1/auth/protected/unlock/", { method: "POST", body: JSON.stringify({ page, ...body }) });
      onOpen(data.protected);
      return true;
    } catch (err) {
      if (err.data?.protected) onOpen(err.data.protected);
      setError(err.message);
      return false;
    } finally { setBusy(false); }
  }
  // The person sets their own PIN for the page the first time, confirmed with their sign-in password.
  async function setPin(event) {
    event.preventDefault();
    if (!/^\d{4,6}$/.test(form.pin)) { setError("A PIN is 4 to 6 numbers (0 to 9), with no letters."); return; }
    if (form.pin !== form.again) { setError("The two PINs are not the same."); return; }
    setBusy(true); setError("");
    try {
      await api("/api/v1/auth/lock-pin/", { method: "POST", body: JSON.stringify({ page, password: form.password, pin: form.pin }) });
    } catch (err) { setError(err.message); setBusy(false); return; }
    setBusy(false);
    await send({ pin: form.pin });
  }
  if (!info.allowed) return <section className="sessionLockCard protectedCard" aria-labelledby="protected-title">
    <span className="sessionLockIcon"><ShieldCheck size={28} /></span>
    <h1 id="protected-title">{info.kept_out === "hidden" ? `${info.label} is not open to you` : `${info.label} is for the business owner only`}</h1>
    <p>{info.kept_out === "hidden" ? "The business owner has not given you this page. Ask them if you need it." : "Only the owner of the business can open it, or someone they give it to."}</p>
  </section>;
  if (!info.pin_set) return <section className="sessionLockCard protectedCard" aria-labelledby="protected-title">
    <span className="sessionLockIcon"><ShieldCheck size={28} /></span>
    <h1 id="protected-title">{owner ? `Set the ${info.label} PIN` : `Set your ${info.label} PIN`}</h1>
    {info.can_set !== false ? <>
      <p>{info.label} is a private page: it opens only with your own PIN for it, 4 to 6 numbers, different from your lock PIN and any other page's.
        {owner ? " Each employee you give it to sets their own. You can change or reset yours in Settings."
          : " Keep it to yourself. If you forget it, the business owner resets it and you set a new one."}</p>
      <form onSubmit={setPin}>
        <PasswordField label="Your sign-in password" autoComplete="current-password" autoFocus {...field("password")} />
        <PasswordField label={`${info.label} PIN (4–6 digits)`} inputMode="numeric" autoComplete="off" maxLength={6} {...field("pin")} />
        <PasswordField label="The PIN again" inputMode="numeric" autoComplete="off" maxLength={6} {...field("again")} />
        <button type="submit" disabled={busy}>{busy ? "Saving…" : "Save and open"}</button>
        <FormError title="Could not save." message={error} />
      </form>
    </> : <p>Ask the business owner to reset your PIN, then set a new one here.</p>}
  </section>;
  const waiting = state.blocked_until && new Date(state.blocked_until) > new Date();
  return <section className="sessionLockCard protectedCard" aria-labelledby="protected-title">
    <span className="sessionLockIcon"><ShieldCheck size={28} /></span>
    <h1 id="protected-title">Enter your {info.label} PIN</h1>
    <p>{info.label} opens only with your own PIN for it.</p>
    {waiting
      ? <p className="formNotice formNoticeError" role="alert">Too many wrong PINs. Wait a few minutes and try again.</p>
      : <PinField length={info.pin_length} busy={busy} error={error} onPin={(pin) => send({ pin })} />}
    {owner ? <small>Forgot it? Reset it in <Link to="/admin/settings">Settings</Link> with your sign-in password.</small>
      : <small>Forgot it? Ask the business owner to reset it, then set a new one.</small>}
  </section>;
}
