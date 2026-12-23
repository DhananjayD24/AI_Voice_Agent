"use client";

import { useEffect, useState } from "react";
import { AudioLines, Building2, CalendarDays, CalendarCheck2, Headset, LockKeyhole, PhoneIncoming, Hotel } from "lucide-react";
import { useCall } from "../lib/useCall";
import { Overview, type Property } from "../components/Overview";
import { Records } from "../components/Records";
import { Voice } from "../components/Voice";

const tabs = ["AI Receptionist", "Hotel Overview", "Bookings", "Callback Requests"];
const icons = [Headset, Building2, CalendarCheck2, PhoneIncoming];

export default function Home(){
  const [tab,setTab] = useState(0);
  const [date,setDate] = useState("");
  const [property,setProperty] = useState<Property>();
  const [failed,setFailed] = useState(false);
  const [key,setKey] = useState("");
  const call = useCall();

  function load(){
    setFailed(false);
    fetch("/api/hotel",{cache:"no-store"}).then(r=>{
      if(!r.ok) throw Error();
      return r.json();
    }).then(setProperty).catch(()=>setFailed(true));
  }
  useEffect(()=>{
    load();
    const update = ()=>setDate(new Date().toLocaleDateString("en-GB",{timeZone:"Asia/Kolkata",weekday:"short",day:"numeric",month:"short",year:"numeric"}));
    update();
    const id = setInterval(update,60000);
    const refreshHotel = setInterval(load, 7 * 60 * 1000);
    return ()=>{
      clearInterval(id);
      clearInterval(refreshHotel);
    };
  },[]);
  return <>
    <aside>
      <div className="brand"><span><AudioLines size={28}/></span>Arya</div>
      <nav>{tabs.map((name,i)=>{
        const Icon = icons[i];
        return <button key={name} aria-current={tab===i?"page":undefined} onClick={()=>setTab(i)}><Icon/>{name}</button>;
      })}</nav>
      <div className="property">
        {key && <button onClick={()=>setKey("")}><LockKeyhole/>Lock staff views</button>}
        {property && <div><Hotel/><strong>{property.hotel.name}</strong><p>{property.hotel.city}, {property.hotel.state}</p></div>}
      </div>
    </aside>
    <main>
      <header><h1>{tabs[tab]}</h1><span><CalendarDays size={17}/>{date}</span></header>
      <div className="content">
        {tab>0 && call.room && <button className="pill mb-4" onClick={()=>setTab(0)}><i/>Return to Arya · {call.time}</button>}
        <div hidden={tab!==0}><Voice call={call}/></div>
        {tab===1 && (property ? <Overview data={property}/> : failed ? <button onClick={load}>Retry hotel lookup</button> : "Loading hotel…")}
        {tab>=2 && <Records key={tab} bookings={tab===2} access={key} unlock={setKey}/>}
      </div>
    </main>
  </>;
}
