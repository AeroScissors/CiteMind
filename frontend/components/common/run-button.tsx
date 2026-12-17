"use client";
import { Play } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { ErrorBox } from "@/components/ui/states";
import { send } from "@/lib/api";
import type { Run } from "@/lib/types";

export function RunAuditButton({ projectId, authorised, label = "Run audit" }: { projectId: string; authorised: boolean; label?: string }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  return (
    <div className="flex flex-col items-end gap-2">
      <Button
        disabled={busy || !authorised}
        title={authorised ? undefined : "Confirm you are authorised to crawl this site in project settings first"}
        onClick={async () => {
          setBusy(true);
          setError(null);
          try {
            const run = await send<Run>("POST", `/projects/${projectId}/runs`, { kind: "audit" });
            router.push(`/projects/${projectId}/runs/${run.id}`);
          } catch (e) {
            setError(e);
            setBusy(false);
          }
        }}
      >
        <Play /> {label}
      </Button>
      {error ? <ErrorBox error={error} className="max-w-md" /> : null}
    </div>
  );
}

