"""
ui_server.py — Minimal FastAPI server that serves the React player
and exposes the ShowRecord JSON endpoint.

Endpoints:
  GET  /api/show/latest          → ShowRecord JSON (for the UI)
  GET  /shows/{filename}         → serve .mp3 files with Range support
  GET  /                         → serve the React player HTML

Run:  uvicorn ui_server:app --reload --port 8000
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="Saratoga Signal Player")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)

SHOWS_DIR     = Path("./shows")
DEFAULT_USER  = os.environ.get("DEFAULT_USER_ID", "usr_saratoga_001")


# ── API ────────────────────────────────────────────────────────────────────────

@app.get("/api/show/latest")
async def latest_show():
    """Return the most recent ShowRecord from the Vault."""
    try:
        from vault import IdentityVault
        vault = await IdentityVault.connect()
        record = await vault.get_latest_show(DEFAULT_USER)
        await vault.close()

        if record is None:
            raise HTTPException(status_code=404, detail="No shows found.")

        return {
            "user_id":     record.user_id,
            "show_date":   record.show_date,
            "timestamp":   record.timestamp,
            "audio_url":   f"/shows/{Path(record.audio_path).name}" if record.audio_path else None,
            "segments": [
                {
                    "segment_id": s.segment_id,
                    "label":      s.label,
                    "start_sec":  s.start_sec,
                    "end_sec":    s.end_sec,
                }
                for s in record.segments
            ],
        }
    except ImportError:
        # Vault not available — return mock for local dev
        return _mock_show_record()


def _mock_show_record():
    return {
        "user_id":   "usr_saratoga_001",
        "show_date": "2025-07-15",
        "timestamp": "2025-07-15T07:00:00",
        "audio_url": None,
        "segments": [
            {"segment_id": "01", "label": "Intro",      "start_sec": 0,    "end_sec": 90},
            {"segment_id": "02", "label": "The Circle", "start_sec": 90,   "end_sec": 330},
            {"segment_id": "03", "label": "The Break",  "start_sec": 330,  "end_sec": 390},
            {"segment_id": "04", "label": "War Room",   "start_sec": 390,  "end_sec": 810},
            {"segment_id": "05", "label": "Outro",      "start_sec": 810,  "end_sec": 900},
        ],
    }


@app.get("/shows/{filename}")
async def serve_audio(filename: str):
    path = SHOWS_DIR / filename
    if not path.exists() or not path.suffix == ".mp3":
        raise HTTPException(status_code=404, detail="Audio file not found.")
    return FileResponse(str(path), media_type="audio/mpeg")


# ── React Player ───────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def player():
    return HTMLResponse(PLAYER_HTML)


PLAYER_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0"/>
  <title>Saratoga Signal</title>
  <script src="https://unpkg.com/react@18/umd/react.development.js"></script>
  <script src="https://unpkg.com/react-dom@18/umd/react-dom.development.js"></script>
  <script src="https://unpkg.com/@babel/standalone/babel.min.js"></script>
  <style>
    *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      background: #080808; color: #EDEAE2;
      font-family: 'Courier New', monospace;
      min-height: 100vh; display: flex; align-items: center; justify-content: center;
    }
  </style>
</head>
<body>
<div id="root"></div>
<script type="text/babel">
const { useState, useEffect, useRef } = React;

const SEGMENT_COLORS = {
  "01": "#C9A96E",
  "02": "#7B9CFF",
  "03": "#A8FF78",
  "04": "#FF4D4D",
  "05": "#C9A96E",
};

function formatTime(sec) {
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${s.toString().padStart(2, "0")}`;
}

function Player() {
  const [show, setShow] = useState(null);
  const [currentSeg, setCurrentSeg] = useState(null);
  const [progress, setProgress] = useState(0);
  const [duration, setDuration] = useState(900); // 15 min default
  const [playing, setPlaying] = useState(false);
  const [loading, setLoading] = useState(true);
  const audioRef = useRef(null);

  useEffect(() => {
    fetch("/api/show/latest")
      .then(r => r.json())
      .then(data => { setShow(data); setLoading(false); })
      .catch(() => setLoading(false));
  }, []);

  useEffect(() => {
    if (!show || !audioRef.current) return;
    if (show.audio_url) audioRef.current.src = show.audio_url;
  }, [show]);

  const onTimeUpdate = () => {
    if (!audioRef.current || !show) return;
    const t = audioRef.current.currentTime;
    setProgress(t);
    const seg = show.segments.find(s => t >= s.start_sec && t < s.end_sec);
    setCurrentSeg(seg || null);
  };

  const onLoadedMetadata = () => {
    if (audioRef.current) setDuration(audioRef.current.duration);
  };

  const seek = (e) => {
    if (!audioRef.current) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const ratio = (e.clientX - rect.left) / rect.width;
    const t = ratio * duration;
    audioRef.current.currentTime = t;
    setProgress(t);
  };

  const jumpTo = (seg) => {
    if (!audioRef.current) return;
    audioRef.current.currentTime = seg.start_sec;
    setProgress(seg.start_sec);
    if (!playing) { audioRef.current.play(); setPlaying(true); }
  };

  const togglePlay = () => {
    if (!audioRef.current) return;
    if (playing) { audioRef.current.pause(); setPlaying(false); }
    else         { audioRef.current.play();  setPlaying(true);  }
  };

  const segments = show?.segments || [];
  const totalDur = segments.length ? segments[segments.length - 1].end_sec : 900;
  const progressPct = totalDur > 0 ? (progress / totalDur) * 100 : 0;
  const color = currentSeg ? SEGMENT_COLORS[currentSeg.segment_id] : "#C9A96E";

  return (
    <div style={{ width: "100%", maxWidth: 680, padding: "0 20px" }}>
      {/* Header */}
      <div style={{ textAlign: "center", marginBottom: 36 }}>
        <div style={{ fontSize: 10, letterSpacing: 4, color: playing ? color : "#333",
          marginBottom: 8, transition: "color 0.3s" }}>
          {playing ? "● ON AIR" : "○ STANDBY"}
        </div>
        <h1 style={{ fontSize: 42, fontFamily: "Georgia, serif", fontStyle: "italic",
          fontWeight: 900, letterSpacing: -1 }}>𝕏 Saratoga Signal</h1>
        {show && (
          <div style={{ fontSize: 11, color: "#444", letterSpacing: 2, marginTop: 6 }}>
            {show.show_date} · 15 MIN MORNING SHOW
          </div>
        )}
      </div>

      {loading && (
        <div style={{ textAlign: "center", color: "#333", letterSpacing: 3, fontSize: 11 }}>
          LOADING SHOW...
        </div>
      )}

      {!loading && show && (
        <>
          {/* Segment Track */}
          <div style={{ marginBottom: 20 }}>
            <div style={{ display: "flex", gap: 3, height: 8, borderRadius: 4,
              overflow: "hidden", cursor: "pointer" }} onClick={seek}>
              {segments.map(seg => {
                const segWidth = ((seg.end_sec - seg.start_sec) / totalDur) * 100;
                const isActive = currentSeg?.segment_id === seg.segment_id;
                const isPast   = progress >= seg.end_sec;
                return (
                  <div key={seg.segment_id} style={{
                    width: `${segWidth}%`, height: "100%",
                    background: isPast ? SEGMENT_COLORS[seg.segment_id]
                              : isActive ? SEGMENT_COLORS[seg.segment_id] + "CC"
                              : "#1E1E1E",
                    transition: "background 0.3s",
                    position: "relative",
                  }} />
                );
              })}
            </div>

            {/* Segment labels */}
            <div style={{ display: "flex", gap: 3, marginTop: 8 }}>
              {segments.map(seg => {
                const segWidth = ((seg.end_sec - seg.start_sec) / totalDur) * 100;
                const isActive = currentSeg?.segment_id === seg.segment_id;
                return (
                  <div key={seg.segment_id}
                    onClick={() => jumpTo(seg)}
                    style={{
                      width: `${segWidth}%`,
                      fontSize: 9, letterSpacing: 1,
                      color: isActive ? SEGMENT_COLORS[seg.segment_id] : "#333",
                      cursor: "pointer", whiteSpace: "nowrap", overflow: "hidden",
                      transition: "color 0.3s",
                    }}>
                    {seg.label.toUpperCase()}
                  </div>
                );
              })}
            </div>
          </div>

          {/* Scrubber */}
          <div style={{ marginBottom: 20 }}>
            <div style={{ height: 2, background: "#1A1A1A", cursor: "pointer",
              position: "relative" }} onClick={seek}>
              <div style={{ position: "absolute", left: 0, top: 0, bottom: 0,
                width: `${progressPct}%`, background: color, transition: "background 0.3s" }} />
            </div>
            <div style={{ display: "flex", justifyContent: "space-between",
              fontSize: 10, color: "#333", marginTop: 6 }}>
              <span>{formatTime(progress)}</span>
              <span>{formatTime(totalDur)}</span>
            </div>
          </div>

          {/* Now playing */}
          <div style={{ textAlign: "center", marginBottom: 28, minHeight: 28 }}>
            {currentSeg ? (
              <div style={{ fontSize: 13, color: color, letterSpacing: 2, transition: "color 0.3s" }}>
                {currentSeg.segment_id} · {currentSeg.label.toUpperCase()}
              </div>
            ) : (
              <div style={{ fontSize: 11, color: "#2A2A2A", letterSpacing: 2 }}>
                TAP A SEGMENT OR PLAY
              </div>
            )}
          </div>

          {/* Controls */}
          <div style={{ display: "flex", justifyContent: "center", gap: 16 }}>
            {/* Rewind 15s */}
            <button onClick={() => { if(audioRef.current) audioRef.current.currentTime = Math.max(0, progress-15); }}
              style={{ ...btnStyle, fontSize: 12 }}>↩ 15</button>

            {/* Play / Pause */}
            <button onClick={togglePlay} style={{
              ...btnStyle,
              width: 56, height: 56, borderRadius: "50%",
              background: color, border: "none", color: "#000",
              fontSize: 18, fontWeight: 900,
              transition: "background 0.3s",
            }}>
              {playing ? "■" : "▶"}
            </button>

            {/* Skip 15s */}
            <button onClick={() => { if(audioRef.current) audioRef.current.currentTime = Math.min(totalDur, progress+15); }}
              style={{ ...btnStyle, fontSize: 12 }}>15 ↪</button>
          </div>

          {!show.audio_url && (
            <div style={{ textAlign: "center", marginTop: 20, fontSize: 10,
              color: "#2A2A2A", letterSpacing: 2 }}>
              NO AUDIO FILE — RUN WITH --with-audio TO GENERATE
            </div>
          )}
        </>
      )}

      <audio ref={audioRef}
        onTimeUpdate={onTimeUpdate}
        onLoadedMetadata={onLoadedMetadata}
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onEnded={() => setPlaying(false)}
      />

      <div style={{ textAlign: "center", marginTop: 36, fontSize: 9,
        color: "#1E1E1E", letterSpacing: 3 }}>
        SARATOGA SIGNAL · AI BROADCAST NETWORK
      </div>
    </div>
  );
}

const btnStyle = {
  background: "transparent",
  border: "1px solid #222",
  color: "#555",
  width: 44, height: 44,
  cursor: "pointer",
  fontFamily: "Courier New, monospace",
  letterSpacing: 1,
  borderRadius: 2,
  display: "flex", alignItems: "center", justifyContent: "center",
};

ReactDOM.createRoot(document.getElementById("root")).render(<Player />);
</script>
</body>
</html>
"""
