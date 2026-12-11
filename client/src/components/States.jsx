import { SESSION_EXPIRED_MESSAGE } from "../core/api/messages";
import { useEffect, useLayoutEffect, useState, useSyncExternalStore } from "react";
import { useLocation } from "react-router-dom";
import { splashBrand } from "../core/organization/presentation";
import { isOpening, loaderMounted, startOpening, subscribe } from "../core/ui/pageLoad";

// A part still waiting for its figures. It shows nothing itself: the one loading screen (PageLoader) stays over the page
// until every such part and every request is done, so a page never appears half empty.
export function Loading() {
  useEffect(() => loaderMounted(), []);
  return null;
}

const WORKSPACE = /^\/admin(\/|$)/;

// The loading screen looks like the opening screen: inside a business, the business's own logo (or its initials and name)
// over one continuous loading bar; outside one, DukaFlow's mark and name. It covers each workspace page from the moment
// it opens until all its content is in place, then fades away.
export function PageLoader() {
  const { pathname } = useLocation();
  const opening = useSyncExternalStore(subscribe, isOpening, isOpening);
  const [leaving, setLeaving] = useState(false);
  const [shown, setShown] = useState(opening);
  // Before the new page paints, so it is never seen half drawn.
  useLayoutEffect(() => { if (WORKSPACE.test(pathname)) startOpening(); }, [pathname]);
  useEffect(() => {
    if (opening) { setShown(true); setLeaving(false); return undefined; }
    setLeaving(true);
    const timer = setTimeout(() => setShown(false), 260);
    return () => clearTimeout(timer);
  }, [opening]);
  if (!opening && !shown) return null;
  return <LoadingScreen leaving={!opening && leaving} />;
}

function LoadingScreen({ leaving }) {
  const brand = splashBrand();
  const [logoFailed, setLogoFailed] = useState(false);
  const label = `Opening ${brand?.name || "DukaFlow"}`;
  return <div className={`loadingScreen appLoader${leaving ? " loaderOut" : ""}`} role="status" aria-label={label}>
    <div className="splashStage">
      {!brand ? <>
        <div className="splashTile"><img className="splashMark" src="/splash-mark.svg" alt="" /><div className="splashShine" /></div>
        <p className="splashName">Duka<span>Flow</span></p>
      </> : brand.logo && !logoFailed ? <>
        <div className="splashLogo"><img src={brand.logo} alt={brand.name} onError={() => setLogoFailed(true)} /></div>
      </> : <>
        <div className="splashTile"><span className="splashMark splashInitials" aria-hidden="true">{brand.initials}</span><div className="splashShine" /></div>
        <p className="splashName splashBusinessName">{brand.name}</p>
      </>}
      <div className="splashBar" />
    </div>
  </div>;
}
export const Empty = ({ children }) => <div className="state">{children}</div>;
// A sign-in that ran out is not an error to read: the app signs in or unlocks again by itself, so the page just waits.
export const ErrorState = ({ message, retry }) => (message === SESSION_EXPIRED_MESSAGE ? <Loading /> :
  <div className="state error">
    <b>Something went wrong</b>
    <span>{message}</span>
    {retry && <button onClick={retry}>Retry</button>}
  </div>
);
