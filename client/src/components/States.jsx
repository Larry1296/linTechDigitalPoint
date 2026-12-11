import { SESSION_EXPIRED_MESSAGE } from "../core/api/messages";
import { useState } from "react";
import { splashBrand } from "../core/organization/presentation";

// Page loading looks like the opening screen: inside a business, the business's own logo (or its initials and name) over
// one continuous loading bar; outside one, DukaFlow's mark and name. It fades in after a moment, so a quick page never flashes it.
export function Loading() {
  const brand = splashBrand();
  const [logoFailed, setLogoFailed] = useState(false);
  const label = `Opening ${brand?.name || "DukaFlow"}`;
  return <div className="loadingScreen appLoader" role="status" aria-label={label}>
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
