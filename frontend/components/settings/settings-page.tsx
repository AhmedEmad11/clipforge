"use client";

import { useQuery } from "@tanstack/react-query";

import { SettingsForm } from "@/components/settings/settings-form";
import { describeApiError } from "@/lib/api/errors";
import { fetchSettings, settingsKeys } from "@/lib/api/settings";

export function SettingsPage() {
  const q = useQuery({ queryKey: settingsKeys.all, queryFn: fetchSettings });
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <h1 className="text-2xl font-semibold tracking-tight">Settings</h1>
      {q.isPending && <p className="text-muted-foreground text-sm">Loading settings...</p>}
      {q.isError && (
        <p role="alert" className="text-destructive text-sm">
          {describeApiError("Loading settings", q.error)}
        </p>
      )}
      {q.data && <SettingsForm view={q.data} />}
    </div>
  );
}
