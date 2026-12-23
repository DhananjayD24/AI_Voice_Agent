import { useEffect, useState } from "react";
import { LockKeyhole, RefreshCw, ChevronRight, ChevronLeft, Search } from "lucide-react";
import { money } from "./Overview";

type Guest = {customer_name:string; customer_phone:string; status:string};
type RecordRow = Guest & ({
  booking_reference:string; booking_type:string; category:string; quantity:number;
  guest_count:number; start_time:string; end_time:string; total_amount:string;
} | {id:string; reason:string; created_at:string});
type Page = {total:number; items:RecordRow[]};
const time = (s:string)=>new Date(s).toLocaleString("en-IN",{
  timeZone:"Asia/Kolkata",dateStyle:"medium",timeStyle:"short"
});

export function Records({bookings,access,unlock}:{
  bookings:boolean;access:string;unlock:(s:string)=>void
}){
  const [q,search] = useState("");
  const [kind,filter] = useState("");
  const [status,select] = useState("");
  const [page,go] = useState(1);
  const [version,refresh] = useState(0);
  const [error,setError] = useState("");
  const [data,setData] = useState<Page>();
  const [busy,setBusy] = useState(false);
  const endpoint = bookings ? "bookings" : "callbacks";
  const states = bookings ? ["confirmed","cancelled","completed"] : ["pending","completed"];

  useEffect(()=>{
    setData(undefined);
    if (!access) return;
    const controller = new AbortController();
    const {signal} = controller;
    const params = new URLSearchParams({q,page:String(page)});
    if (kind) params.set("kind",kind);
    if (status) params.set("status",status);
    let poll:ReturnType<typeof setTimeout>;
    async function request(){
      setBusy(true);
      try{
        const res = await fetch("/api/"+endpoint+"?"+params,{
          signal,cache:"no-store",headers:{Authorization:"Bearer "+access}
        });
        if(signal.aborted) return;
        if(res.status===401){
          setError("Staff key rejected. Check the key and try again.");
          unlock("");
          return;
        }
        if(!res.ok) throw Error();
        const result:Page = await res.json();
        if(!signal.aborted){
          setError("");
          if(!result.items.length && page>1) go(1);
          else setData(result);
        }
      }catch{
        if(!signal.aborted) setError("Could not refresh records. Please retry.");
      }finally{
        if(!signal.aborted){
          setBusy(false);
          poll = setTimeout(request,15000);
        }
      }
    }
    setBusy(true);
    const debounce = setTimeout(request,250);
    return ()=>{clearTimeout(debounce); clearTimeout(poll); controller.abort();};
  },[access,q,kind,status,page,endpoint,version,unlock]);

  if(!access) return <article className="gate">
    <form onSubmit={event=>{
      event.preventDefault();
      const key = String(new FormData(event.currentTarget).get("key")).trim();
      if(key) {setError("");unlock(key);}
    }}>
      <LockKeyhole className="mx-auto text-blue-600 mb-4"/>
      <h3 className="justify-center">Staff access</h3>
      <p>Enter your staff key to view {bookings?"bookings":"callback requests"}.</p>
      <input name="key" type="password" placeholder="Staff key" aria-label="Staff key" required autoComplete="off"/>
      {error && <p role="alert">{error}</p>}
      <button className="primary">Unlock</button>
    </form>
  </article>;

  return <article className="records">
    <div className="filters">
      <label><Search size={17}/><input type="search" aria-label="Search" placeholder={bookings?"Name, phone or reference":"Name, phone or reason"} maxLength={100} value={q} onChange={e=>{search(e.target.value);go(1);}}/></label>
      {bookings && <select aria-label="Reservation type" value={kind} onChange={e=>{filter(e.target.value);go(1);}}>
        <option value="">All types</option><option value="room">Room</option><option value="table">Table</option>
      </select>}
      <select aria-label="Status" value={status} onChange={e=>{select(e.target.value);go(1);}}>
        <option value="">All statuses</option>
        {states.map(s=><option key={s} value={s}>{s[0].toUpperCase()+s.slice(1)}</option>)}
      </select>
      <button onClick={()=>refresh(version+1)} disabled={busy}><RefreshCw size={16}/>Refresh</button>
    </div>
    {error && <p role="alert">{error}</p>}
    {!data && busy && <p role="status">Loading records…</p>}
    {data && <>
      <div className="overflow-x-auto">
        <table><thead><tr>
          <th>Guest</th>
          {bookings ? <><th>Reservation</th><th>Guests</th><th>Start & end · IST</th><th>Amount</th></> : <><th>Reason</th><th>Created · IST</th></>}
          <th>Status</th>
        </tr></thead>
        <tbody>{data.items.map(row=><tr key={"id" in row ? row.id:row.booking_reference}>
          <td><strong>{row.customer_name}</strong><p>{row.customer_phone}</p></td>
          {"id" in row ? <><td className="whitespace-normal">{row.reason}</td><td>{time(row.created_at)}</td></> :
            <><td><strong>{row.booking_reference}</strong><p>{row.booking_type} · {row.quantity} × {row.category}</p></td>
            <td>{row.guest_count}</td><td>{time(row.start_time)}<p>{time(row.end_time)}</p></td><td>{money(row.total_amount)}</td></>}
          <td><span className={"pill "+row.status}>{row.status}</span></td>
        </tr>)}</tbody></table>
      </div>
      {!data.total && <p role="status">No matching records</p>}
      <footer>{data.total} results
        <button aria-label="Previous page" disabled={page===1} onClick={()=>go(page-1)}><ChevronLeft/></button>
        Page {page} of {Math.max(1,Math.ceil(data.total/10))}
        <button aria-label="Next page" disabled={page*10>=data.total} onClick={()=>go(page+1)}><ChevronRight/></button>
      </footer>
    </>}
  </article>;
}
