import { useEffect, useRef, useState } from "react";
import { Room, RoomEvent, Track } from "livekit-client";

type Line = { who: "You" | "Arya"; text: string };
export function useCall() {
  const current = useRef<Room | null>(null);
  const [room, setRoom] = useState<Room>();
  const [phase, setPhase] = useState("Ready to call");
  const [error, setError] = useState("");
  const [lines, setLines] = useState<Line[]>([]);
  const [partial, setPartial] = useState("");
  const [muted, setMuted] = useState(false);
  const [startTime, setStart] = useState(0);
  const [seconds, setSeconds] = useState(0);

  useEffect(() => {
    if (!startTime) return;
    const id = setInterval(() => setSeconds(Math.floor((Date.now()-startTime)/1000)), 500);
    return () => clearInterval(id);
  }, [startTime]);
  useEffect(() => () => {
    const old = current.current;
    current.current = null;
    void old?.disconnect();
  }, []);

  function end(message = "") {
    const old = current.current;
    current.current = null;
    void old?.disconnect();
    setRoom(undefined);
    setLines([]);
    setPartial("");
    setMuted(false);
    setStart(0);
    setSeconds(0);
    setPhase("Ready to call");
    setError(message);
  }

  async function start() {
    if (current.current) return;
    if (!navigator.mediaDevices?.getUserMedia) {
      setError("Open this page on localhost or HTTPS to use your microphone.");
      return;
    }
    const client = new Room({ audioCaptureDefaults: { echoCancellation: true, noiseSuppression: true } });
    current.current = client;
    setRoom(client);
    setPhase("Connecting");
    setError("");
    const active = () => current.current === client;
    const fail = (message: string) => { if (active()) end(message); };
    const timeout = setTimeout(() => fail("Arya did not connect. Check the voice worker and retry."), 35000);
    let continuing = false;
    let ready = false;
    client.on(RoomEvent.Disconnected, () => {
      clearTimeout(timeout);
      fail("Call disconnected. You can start a new call.");
    });
    client.on(RoomEvent.ParticipantDisconnected, p => {
      if (p.isAgent) fail("Arya left the call. Please reconnect.");
    });
    client.on(RoomEvent.Reconnecting, () => active() && setPhase("Reconnecting"));
    client.on(RoomEvent.Reconnected, () => active() && setPhase(ready ? "Listening" : "Connecting"));
    // The initial data packet may precede data-channel negotiation.
    // Only enable controls once both the worker and the microphone are ready.
    let published = false;
    let worker = false;
    function markReady() {
      if (!active() || ready || !published || !worker) return;
      ready = true;
      clearTimeout(timeout);
      setStart(Date.now());
      setPhase("Listening");
    }
    client.on(RoomEvent.TrackSubscribed, (track, _, participant) => {
      if (participant.isAgent && track.kind === Track.Kind.Audio) {
        worker = true;
        markReady();
      }
    });
    client.on(RoomEvent.DataReceived, (bytes, from, _, topic) => {
      if (!active() || topic !== "arya.events" || !from?.isAgent) return;
      const {kind, value} = JSON.parse(new TextDecoder().decode(bytes));
      switch (kind) {
        case "ended": end(); break;
        case "ready":
          worker = true;
          markReady();
          break;
        case "speech":
          continuing = false;
          setPhase(value === "started" ? "Listening" : "Thinking");
          if (value === "started") { setPartial(""); setError(""); }
          break;
        case "partial": setPartial(value); break;
        case "final":
          setPartial("");
          setLines(prev => [...prev, {who:"You", text:value}]);
          break;
        case "response": {
          const append = continuing;
          continuing = true;
          setLines(prev => append ?
            [...prev.slice(0,-1), {who:"Arya", text:prev[prev.length-1].text + value}] :
            [...prev, {who:"Arya", text:value}]);
          break;
        }
        case "response_end": continuing = false; break;
        case "speaking": setPhase("Speaking"); break;
        case "audio_error":
        case "error": setError(value); setPartial(""); setPhase("Listening"); break;
        case "playback_end": setPhase("Listening"); break;
      }
    });
    try {
      await client.startAudio();
      const response = await fetch("/api/token", { method:"POST", headers:{"X-Arya-Call":"start"} });
      if (!response.ok) return fail(response.status === 429 ? "Please wait a minute before calling." : "Call service unavailable. Please retry.");
      const {url, token} = await response.json();
      if (!active()) return;
      await client.connect(url, token);
      if (!active()) return void client.disconnect();
      await client.localParticipant.setMicrophoneEnabled(true);
      published = true;
      markReady();
      if (!active()) await client.disconnect();
    } catch (e) {
      clearTimeout(timeout);
      fail(e instanceof DOMException && e.name === "NotAllowedError" ?
        "Allow microphone access in your browser, then try again." :
        "Could not connect. Check your microphone and LiveKit connection.");
    }
  }

  async function toggle() {
    if (!room) return;
    try {
      await room.localParticipant.setMicrophoneEnabled(muted);
      if (current.current === room) setMuted(!room.localParticipant.isMicrophoneEnabled);
    } catch {
      if (current.current === room) end("Microphone unavailable. Check device permissions.");
    }
  }
  const time = [Math.floor(seconds/60), seconds%60].map(n => String(n).padStart(2,"0")).join(":");
  return {room, phase, lines, partial, error, time, muted, start, end, toggle, connected: !!startTime};
}
