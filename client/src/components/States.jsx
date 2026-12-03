import { SESSION_EXPIRED_MESSAGE } from "../core/api/messages";
const HEART = "M50 88 C22 68 4 50 4 30 C4 15 16 4 29 4 C38 4 46 9 50 17 C54 9 62 4 71 4 C84 4 96 15 96 30 C96 50 78 68 50 88 Z";

export const Loading = () => (
  <div className="loadingScreen" role="status" aria-label="Loading">
    <svg className="heart" viewBox="0 0 100 92" aria-hidden="true">
      <path d={HEART} />
    </svg>
  </div>
);
export const Empty = ({ children }) => <div className="state">{children}</div>;
// A sign-in that ran out is not an error to read: the app signs in or unlocks again by itself, so the page just waits.
export const ErrorState = ({ message, retry }) => (message === SESSION_EXPIRED_MESSAGE ? <Loading /> :
  <div className="state error">
    <b>Something went wrong</b>
    <span>{message}</span>
    {retry && <button onClick={retry}>Retry</button>}
  </div>
);
