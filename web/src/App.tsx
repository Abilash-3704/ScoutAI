import { useEffect, useState } from "react";

export function App() {
  const [status, setStatus] = useState("checking...");

  useEffect(() => {
    fetch("/api/v1/health")
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((body: { status: string }) => setStatus(body.status))
      .catch(() => setStatus("unreachable"));
  }, []);

  return (
    <main style={{ fontFamily: "system-ui", padding: "2rem" }}>
      <h1>Scout</h1>
      <p>API: {status}</p>
    </main>
  );
}
