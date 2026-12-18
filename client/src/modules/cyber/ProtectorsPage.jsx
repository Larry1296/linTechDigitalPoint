import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Search, X } from "lucide-react";
import { useLiveRefresh } from "../../core/data/liveRefresh";
import { ErrorState, Loading } from "../../components/States";
import { getProtectors, searchProtectors } from "./protectorsApi";
import { Fit, FitButtons, money, Photo, Stock, useFitTaps } from "./ProtectorParts";
import "./protectors.css";

const PAUSE = 200; // ms after the last letter before looking

function Offer({ item, phone, taps }) {
  return (
    <li className={`protectorOffer${Number(item.quantity) > 0 ? "" : " noStock"}`}>
      <Photo item={item} />
      <div className="offerText">
        <Link to={`/admin/cyber/protectors/${item.id}`}><b>{item.code}</b> {item.name}</Link>
        <span className="offerPlace">{item.place || "No place given"}</span>
        <span className="offerFigures"><Stock item={item} /> <b>{money(item.selling_price)}</b></span>
        <Fit status={item.fit} />{item.note && <small className="muted">{item.note}</small>}
      </div>
      <FitButtons status={item.fit} phone={`${phone.brand} ${phone.name}, ${item.code}`} busy={taps.busy} onTap={(fits) => void taps.tap(item.id, phone.id, fits)} />
    </li>
  );
}

const Group = ({ group, taps }) => (
  <section className="formCard phoneGroup" aria-label={`${group.brand} ${group.name}`}>
    <h3>{group.brand} {group.name}{group.aliases.length > 0 && <small> also {group.aliases.join(", ")}</small>}</h3>
    {group.protectors.length ? <ul>{group.protectors.map((item) => <Offer key={item.id} item={item} phone={group} taps={taps} />)}</ul>
      : <p>No protector listed for this phone.</p>}
  </section>
);

function Results({ result, taps, onPick }) {
  const exact = result.groups.filter((group) => group.exact);
  const others = result.groups.filter((group) => !group.exact);
  return <>
    {!result.found && !exact.length && <p className="noProtector" role="status"><b>No protector listed for this phone</b> ({result.query}).</p>}
    {exact.map((group) => <Group key={group.id} group={group} taps={taps} />)}
    {others.length > 0 && <><h2 className="otherPhones">{exact.length ? "Other phones with a name like it" : "Phones whose name has this in it"}</h2>
      <p className="muted">These are different phones. Check the customer&apos;s model first.</p>
      {others.map((group) => <Group key={group.id} group={group} taps={taps} />)}</>}
    {result.suggestions.length > 0 && <section className="formCard" aria-label="Similar names">
      <h3>Did you mean one of these?</h3><p className="muted">Names that look alike. Their protectors are not known to fit this phone.</p>
      <div className="actionRow">{result.suggestions.map((phone) => <button key={phone.id} type="button" className="secondary" onClick={() => onPick(`${phone.brand} ${phone.name}`)}>{phone.brand} {phone.name}</button>)}</div>
    </section>}
  </>;
}

export function ProtectorsPage() {
  const [text, setText] = useState("");
  const [result, setResult] = useState(null);
  const [searchError, setSearchError] = useState("");
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const box = useRef(null);
  const asked = useRef(null);
  const typed = text.trim();

  const load = useCallback(() => getProtectors().then((found) => { setData(found); setError(""); }, (err) => setError(err.message)), []);
  const look = useCallback(async () => {
    asked.current?.abort();
    if (!typed) { setResult(null); return; }
    const mine = asked.current = new AbortController();
    try {
      const found = await searchProtectors(typed, mine.signal);
      if (!mine.signal.aborted) { setResult(found); setSearchError(""); }
    } catch (err) {
      if (!mine.signal.aborted) setSearchError(err.message);
    }
  }, [typed]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => { if (data) box.current?.focus(); }, [Boolean(data)]);
  useEffect(() => {
    const timer = setTimeout(() => void look(), PAUSE);
    return () => { clearTimeout(timer); asked.current?.abort(); };
  }, [look]);
  useLiveRefresh(() => Promise.all([load(), look()]));
  const taps = useFitTaps(look);

  if (error && !data) return <ErrorState message={error} retry={() => void load()} />;
  if (!data) return <Loading />;
  return (
    <section className="protectorsPage">
      <span className="eyebrow">Services</span>
      <h1>Screen protectors</h1>
      <div className="phoneSearch">
        <Search size={22} aria-hidden="true" />
        <input ref={box} type="search" aria-label="Customer's phone" placeholder="Customer's phone, e.g. Spark 8C" value={text} autoComplete="off" autoCorrect="off" spellCheck="false" enterKeyHint="search"
          onChange={(event) => { setText(event.target.value); taps.clear(); }} />
        {text && <button type="button" className="secondary" aria-label="Clear" onClick={() => { setText(""); taps.clear(); box.current?.focus(); }}><X size={20} /></button>}
      </div>
      {taps.notice}
      {searchError && <p className="formNotice formNoticeError" role="alert">{searchError}</p>}
      {typed ? result && <Results result={result} taps={taps} onPick={setText} /> : <>
        {data.manages && <div className="actionRow">
          <Link className="button" to="/admin/cyber/protectors/import">Import protectors</Link>
          <Link className="button secondary" to="/admin/cyber/protectors/new">Add one</Link>
          <Link className="button secondary" to="/admin/cyber/protectors/changes">Fit changes</Link>
        </div>}
        <section className="formCard" aria-label="All protectors">
          <h2>All protectors ({data.protectors.length})</h2>
          {data.protectors.length ? <ul className="protectorList">{data.protectors.map((item) => (
            <li key={item.id}><Link to={`/admin/cyber/protectors/${item.id}`}>
              <Photo item={item} />
              <span className="offerText"><span><b>{item.code}</b> {item.name}</span><span className="offerPlace">{item.place || "No place given"}</span>
                <span className="offerFigures"><Stock item={item} /> <b>{money(item.selling_price)}</b> <small>{item.phones} {item.phones === 1 ? "phone" : "phones"}</small>{!item.is_active && <span className="fitBadge">Deactivated</span>}</span></span>
            </Link></li>))}</ul> : <p>None yet.{data.manages ? " Import your protectors, or add one." : " The owner adds them."}</p>}
        </section>
      </>}
    </section>
  );
}
