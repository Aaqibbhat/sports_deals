"use client";

import { useEffect, useState } from "react";
import { api, currentUser } from "@/lib/api";

type Run = {
  run_id: string;
  kind: string;
  status: string;
  started_at: string;
  finished_at: string;
};

export default function PipelinePage() {
  const [runs, setRuns] = useState<Run[]>([]);
  const [message, setMessage] = useState("");
  const role = currentUser()?.role;

  function load() {
    api<{ items: Run[] }>("/api/v1/runs")
      .then((body) => setRuns(body.items))
      .catch((exc: Error) => setMessage(exc.message));
  }
  useEffect(load, []);

  async function start(path: string) {
    try {
      await api(path, { method: "POST" });
      setMessage("Run started. Refresh in a minute.");
      load();
    } catch (exc) {
      setMessage(exc instanceof Error ? exc.message : "Request failed");
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-3xl font-semibold">Pipeline</h1>
      <p className="text-sm text-ink/70">
        An admin can start a run. A second run is refused while one is going.
      </p>
      {role === "admin" ? (
        <div className="flex gap-2">
          <button
            className="bg-ink text-paper rounded px-3 py-2"
            onClick={() => start("/api/v1/runs/incremental")}
          >
            Incremental refresh
          </button>
        </div>
      ) : (
        <p className="text-sm">
          This account can see runs. Starting one needs the admin role.
        </p>
      )}
      {message && <p>{message}</p>}
      {runs.map((run) => (
        <div key={run.run_id} className="bg-white border rounded p-3 text-sm">
          {run.kind} · {run.status} · {run.finished_at || run.started_at}
        </div>
      ))}
    </div>
  );
}
