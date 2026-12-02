const BEAT = "M0 30 H28 Q33 23 38 30 H46 L50 35 L56 6 L62 52 L66 30 H76 Q85 19 94 30 H148 Q153 23 158 30 H166 L170 35 L176 6 L182 52 L186 30 H196 Q205 19 214 30 H240";

export const Loading = () => (
  <div className="state" role="status" aria-live="polite">
    <svg className="heartbeat" viewBox="0 0 240 60" preserveAspectRatio="none" aria-hidden="true">
      <path className="heartbeatBase" d={BEAT} pathLength="100" />
      <path className="heartbeatTrace" d={BEAT} pathLength="100" />
    </svg>
    <span className="heartbeatLabel">Loading…</span>
  </div>
);
export const Empty = ({ children }) => <div className="state">{children}</div>;
export const ErrorState = ({ message, retry }) => (
  <div className="state error">
    <b>Something went wrong</b>
    <span>{message}</span>
    {retry && <button onClick={retry}>Retry</button>}
  </div>
);
