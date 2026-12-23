import { BedDouble, ConciergeBell, MapPin, Utensils, BookOpenCheck } from "lucide-react";

type Category = {id:string; name:string; capacity:number; total_count:number};
type Rule = {min_hours_inclusive?:number;max_hours_exclusive?:number;refund_percent?:number;action?:string};
export type Property = {
  hotel: {
    name:string; city:string; state:string; address:string; contact_number:string; email:string;
    description:string; check_in_time:string; check_out_time:string;
    restaurant_opening_time:string; restaurant_closing_time:string;
    amenities: Record<string,string>; additional_information:Record<string,unknown>;
    cancellation_policy: Record<string,Rule[]>;
  };
  room_types: (Category & {description:string;facilities:string[];rate_per_night:string})[];
  table_types: (Category & {reservation_duration_minutes:number})[];
};
export const money = (v:string)=>Number(v).toLocaleString("en-IN",{style:"currency",currency:"INR",minimumFractionDigits:0});
const label = (key:string)=>key.replaceAll("_"," ");
const clock = (v:string)=>v.slice(0,5);

export function Overview({data}: {data:Property}) {
  const h = data.hotel;
  return <div className="overview">
    <article className="intro">
      <h2>{h.name}</h2>
      <p className="flex items-center gap-2"><MapPin size={16}/>{h.address}</p>
      <p>{h.description}</p>
      <strong>{h.contact_number} · {h.email}</strong>
      <div className="flex flex-wrap gap-6 mt-5">
        <div>Check-in <strong>{clock(h.check_in_time)}</strong></div>
        <div>Check-out <strong>{clock(h.check_out_time)}</strong></div>
        <div>Restaurant <strong>{clock(h.restaurant_opening_time)} – {clock(h.restaurant_closing_time)}</strong></div>
      </div>
    </article>
    <article><h3><BedDouble/>Rooms</h3>
      {data.room_types.map(r=><section key={r.id}>
        <strong className="float-right text-blue-700">{money(r.rate_per_night)} / night</strong>
        <h4>{r.name}</h4>{r.total_count} rooms · Up to {r.capacity} guests per room
        <p>{r.description}</p>
        <div className="flex flex-wrap gap-2">{r.facilities.map(f=><span key={f}>{f}</span>)}</div>
      </section>)}
    </article>
    <article><h3><Utensils/>Dining</h3>
      {data.table_types.map(t=><section key={t.id}><strong>{t.name}</strong>
        <p>{t.total_count} tables · Seats {t.capacity} · {t.reservation_duration_minutes} min</p></section>)}
    </article>
    <article><h3><ConciergeBell/>Amenities</h3>
      {Object.entries(h.amenities).map(([k,v])=><section key={k}><strong className="capitalize">{label(k)}</strong><p>{v}</p></section>)}
    </article>
    <article><h3><BookOpenCheck/>Policies & details</h3>
      {Object.entries(h.cancellation_policy).map(([k,rules])=><section key={k}>
        <strong className="capitalize">{k} cancellation</strong>
        {rules.map((r,i)=><p key={i}>{r.min_hours_inclusive != null ? r.min_hours_inclusive+"h or more " : ""}
          {r.max_hours_exclusive != null ? "under "+r.max_hours_exclusive+"h " : ""}before arrival · {r.refund_percent != null ? r.refund_percent+"% refund": label(r.action || "")}</p>)}
      </section>)}
      {Object.entries(h.additional_information).map(([k,v])=>{
        if(k==="faq" || v==null || typeof v==="object" && !Array.isArray(v)) return null;
        return <section key={k}><strong className="capitalize">{label(k)}</strong><p>{Array.isArray(v)?v.join(", "):String(v)}</p></section>;
      })}
    </article>
  </div>;
}
