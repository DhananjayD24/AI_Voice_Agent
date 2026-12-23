import { useEffect, useRef } from "react";
import { RoomAudioRenderer, RoomContext, useTracks, useTrackVolume } from "@livekit/components-react";
import { Track } from "livekit-client";
import { AudioLines, Mic, MicOff, Phone, PhoneOff, MessagesSquare, Timer, ShieldCheck, Globe2, MessageCircleMore } from "lucide-react";
import type { useCall } from "../lib/useCall";

function Orb({level=0}: {level?:number}) {
  return <div className="halo">
    <svg viewBox="0 0 300 300" className="orb" aria-hidden style={{transform:"scale("+(1+Math.min(level*1.6,.16))+")"}}>
      <defs>
        <radialGradient id="sky" cx="31%" cy="18%" r="91%">
          <stop stopColor="#c6ffff"/><stop offset=".33" stopColor="#44e6e1"/>
          <stop offset=".62" stopColor="#1887fc"/><stop offset=".89" stopColor="#2442da"/><stop offset="1" stopColor="#5c92ff"/>
        </radialGradient>
        <linearGradient id="silk" x2=".85" y2="1">
          <stop stopColor="white"/><stop offset=".4" stopColor="#82faff"/><stop offset="1" stopColor="#138afe" stopOpacity=".1"/>
        </linearGradient>
        <clipPath id="ball"><circle cx="150" cy="150" r="143"/></clipPath>
      </defs>
      <circle cx="150" cy="150" r="143" fill="url(#sky)"/>
      <g clipPath="url(#ball)" fill="none" stroke="url(#silk)" strokeWidth=".86">
        {Array.from({length:100},(_,i)=><path opacity={.26+i*.005} key={i} d={`M-30 ${85+i*1.64} C80 ${-40+i*3.35} 185 ${395-i*3.6} 330 ${76+i*.8}`}/>)}
        {Array.from({length:59},(_,i)=><path opacity=".48" key={i} d={`M-15 ${195-i*.9} Q115 ${284-i*2.7} 183 ${144-i*.84} T315 ${105+i*2.5}`}/>)}
      </g>
    </svg>
  </div>;
}

function Audio() {
  const tracks = useTracks([Track.Source.Microphone]);
  const local = useTrackVolume(tracks.find(t=>t.participant.isLocal));
  const remote = useTrackVolume(tracks.find(t=>!t.participant.isLocal));
  return <><RoomAudioRenderer/><Orb level={Math.max(local,remote)}/></>;
}

export function Voice({call:c}: {call:ReturnType<typeof useCall>}) {
  const scroll = useRef<HTMLDivElement>(null);
  useEffect(()=>{
    const el = scroll.current;
    if (el) el.scrollTop = el.scrollHeight;
  },[c.lines,c.partial]);
  return <section className="voice">
    <article className="stage">
      <div className="flex items-center justify-between">
        <span className="pill" role="status"><i/>{c.phase}</span>
        <span className="flex items-center gap-2 tabular-nums"><Timer size={17}/>{c.time}</span>
      </div>
      <div className="center">
        {c.room ? <RoomContext.Provider value={c.room}><Audio/></RoomContext.Provider> : <Orb/>}
        <h2>Arya</h2>
        <p>{c.phase === "Ending call" ? "Goodbye" : c.muted ? "Microphone muted" : c.connected ? "Ask about rooms, dining or your stay" : "AI voice receptionist"}</p>
      </div>
      <div className="actions">
        {c.error && <p role="alert">{c.error}</p>}
        <div className="flex justify-center gap-3">
          {c.room ? <button className="primary danger" onClick={()=>c.end()}><PhoneOff/>End Call</button> :
            <button className="primary" onClick={c.start}><Phone/>Start Call</button>}
          <button className="mute" aria-label={c.muted?"Unmute":"Mute"} title={c.muted?"Unmute":"Mute"} disabled={!c.connected || c.phase === "Ending call"} onClick={c.toggle}>{c.muted?<MicOff/>:<Mic/>}</button>
        </div>
        <small><Globe2 size={15}/> English <b>·</b> Hindi <b>·</b> Hinglish</small>
      </div>
    </article>
    <article className="conversation">
      <h3><MessagesSquare/>Live transcript</h3>
      <div className="log" ref={scroll} role="log">
        {!c.lines.length && !c.partial && <div className="empty">
          <span><MessageCircleMore size={37}/></span>
          <h4>{c.connected?"Arya is joining you":"No conversation yet"}</h4>
          <p>{c.connected?"Your words will appear here as you speak.":"Start a call to see your conversation with Arya here in real time."}</p>
        </div>}
        {c.lines.map((line,i)=><div className={line.who} key={i}><strong>{line.who==="Arya" && <AudioLines size={16}/>}{line.who}</strong><p>{line.text}</p></div>)}
        {c.partial && <div className="You italic opacity-70"><strong>You</strong><p>{c.partial}</p></div>}
      </div>
      <small><ShieldCheck size={16}/>Transcript clears when the call ends</small>
    </article>
  </section>;
}
