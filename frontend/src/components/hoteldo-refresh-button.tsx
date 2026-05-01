"use client";

import { useState } from "react";
import { motion } from "framer-motion";
import { RefreshCw, ExternalLink, CheckCircle2, AlertCircle } from "lucide-react";

type Phase = "idle" | "session_ready" | "capturing" | "done" | "error";

interface StartResp {
  session_id: string;
  viewer_url: string;
  expires_at: number;
  login_url: string;
  ttl_seconds: number;
}

interface FinishResp {
  cookies_captured: number;
  blob_chars: number;
  railway_pushed: boolean;
  redeployed: boolean;
  railway_error: string | null;
}

export function HotelDoRefreshButton() {
  const [phase, setPhase] = useState<Phase>("idle");
  const [session, setSession] = useState<StartResp | null>(null);
  const [result, setResult] = useState<FinishResp | null>(null);
  const [error, setError] = useState<string>("");

  async function start() {
    setError("");
    setResult(null);
    setPhase("capturing");
    try {
      const res = await fetch("/api/internal/hoteldo-refresh/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        cache: "no-store",
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      setSession(data as StartResp);
      setPhase("session_ready");
      // Auto-open viewer for the user.
      if (data.viewer_url) window.open(data.viewer_url, "_blank", "noopener,noreferrer");
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e));
      setPhase("error");
    }
  }

  async function finish() {
    if (!session) return;
    setPhase("capturing");
    setError("");
    try {
      const res = await fetch("/api/internal/hoteldo-refresh/finish", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        cache: "no-store",
        body: JSON.stringify({
          session_id: session.session_id,
          expires_at: session.expires_at,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      setResult(data as FinishResp);
      setPhase("done");
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e));
      setPhase("error");
    }
  }

  function reset() {
    setPhase("idle");
    setSession(null);
    setResult(null);
    setError("");
  }

  if (phase === "idle") {
    return (
      <motion.button
        onClick={start}
        whileHover={{ scale: 1.02 }}
        whileTap={{ scale: 0.98 }}
        className="flex h-9 items-center gap-2 rounded-lg border border-[#635bff]/30 bg-white px-4 text-[13px] font-medium text-[#635bff]"
      >
        <RefreshCw className="h-4 w-4" />
        Refresh HotelDO Session
      </motion.button>
    );
  }

  return (
    <div className="rounded-lg border border-[#635bff]/20 bg-white p-4 text-[13px]">
      {phase === "capturing" && !session && (
        <div className="flex items-center gap-2 text-[#666]">
          <RefreshCw className="h-4 w-4 animate-spin" />
          Creating Steel session…
        </div>
      )}

      {phase === "session_ready" && session && (
        <div className="space-y-3">
          <div className="text-[#444]">
            <p className="font-medium text-[#0a0a0a]">Steel session ready.</p>
            <p className="mt-1 text-[#666]">
              In the new tab: log into HotelDO, solve any CAPTCHA, and wait until you land on the
              dashboard. Then click the button below.
            </p>
            <p className="mt-1 text-[12px] text-[#888]">
              Session expires in ~{Math.floor(session.ttl_seconds / 60)} min.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <a
              href={session.viewer_url}
              target="_blank"
              rel="noopener noreferrer"
              className="flex h-9 items-center gap-2 rounded-lg border border-black/[0.1] bg-white px-3 text-[13px] text-[#0a0a0a]"
            >
              <ExternalLink className="h-3.5 w-3.5" />
              Open Steel Viewer
            </a>
            <motion.button
              onClick={finish}
              whileHover={{ scale: 1.02 }}
              whileTap={{ scale: 0.98 }}
              className="flex h-9 items-center gap-2 rounded-lg bg-[#0a0a0a] px-4 text-[13px] font-medium text-white"
            >
              <CheckCircle2 className="h-4 w-4" />
              I&apos;m Logged In — Capture
            </motion.button>
            <button
              onClick={reset}
              className="h-9 px-3 text-[12px] text-[#888] hover:text-[#444]"
            >
              Cancel
            </button>
          </div>
        </div>
      )}

      {phase === "capturing" && session && (
        <div className="flex items-center gap-2 text-[#666]">
          <RefreshCw className="h-4 w-4 animate-spin" />
          Capturing cookies and pushing to Railway…
        </div>
      )}

      {phase === "done" && result && (
        <div className="space-y-2">
          <div className="flex items-center gap-2 text-[#0a7f3f]">
            <CheckCircle2 className="h-4 w-4" />
            <span className="font-medium">Session refreshed.</span>
          </div>
          <ul className="ml-6 list-disc text-[12px] text-[#666]">
            <li>{result.cookies_captured} cookies captured</li>
            <li>Railway env updated: {result.railway_pushed ? "yes" : "no"}</li>
            <li>Redeploy triggered: {result.redeployed ? "yes" : "no"}</li>
            {result.railway_error && (
              <li className="text-[#b34]">Note: {result.railway_error}</li>
            )}
          </ul>
          <button
            onClick={reset}
            className="text-[12px] text-[#635bff] hover:underline"
          >
            Done
          </button>
        </div>
      )}

      {phase === "error" && (
        <div className="space-y-2">
          <div className="flex items-center gap-2 text-[#b34]">
            <AlertCircle className="h-4 w-4" />
            <span className="font-medium">Refresh failed.</span>
          </div>
          <p className="ml-6 text-[12px] text-[#666] break-all">{error}</p>
          <button
            onClick={reset}
            className="ml-6 text-[12px] text-[#635bff] hover:underline"
          >
            Try again
          </button>
        </div>
      )}
    </div>
  );
}
