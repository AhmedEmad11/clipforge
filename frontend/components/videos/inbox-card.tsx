"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { LanguageSelect } from "@/components/videos/language-select";
import { PermissionFields } from "@/components/videos/permission-fields";
import { describeApiError } from "@/lib/api/errors";
import { fetchInbox, importInboxFile, inboxKeys, type InboxItem } from "@/lib/api/inbox";
import { sourceKeys, type PermissionType } from "@/lib/api/sources";
import { formatBytes } from "@/lib/format";
import { DEFAULT_LANGUAGE, type SourceLanguage } from "@/lib/language";
import { validateNote } from "@/lib/validation";

export function InboxRow({ item, onImported }: { item: InboxItem; onImported?: () => void }) {
  const [type, setType] = useState<PermissionType>("own_content");
  const [note, setNote] = useState("");
  const [language, setLanguage] = useState<SourceLanguage>(DEFAULT_LANGUAGE);
  const [touched, setTouched] = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);
  const queryClient = useQueryClient();

  const noteError = validateNote(note);
  const importer = useMutation({
    mutationFn: () =>
      importInboxFile({
        relative_path: item.relative_path,
        permission_type: type,
        permission_note: note.trim(),
        language,
      }),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: sourceKeys.all }),
        queryClient.invalidateQueries({ queryKey: inboxKeys.list() }),
      ]);
      toast.success(`Imported ${item.relative_path}. Processing started.`);
      onImported?.();
    },
    onError: (err) => {
      setServerError(describeApiError("Importing the file", err));
      void queryClient.invalidateQueries({ queryKey: inboxKeys.list() });
    },
  });

  const meta = <span className="text-muted-foreground text-xs">{formatBytes(item.size_bytes)}</span>;
  const name = (
    <span className="font-medium break-all" title={item.relative_path}>
      {item.relative_path}
    </span>
  );

  if (item.status === "unsupported") {
    return (
      <li className="space-y-1 py-3">
        <div className="flex flex-wrap items-baseline gap-2">
          {name}
          {meta}
        </div>
        <p className="text-muted-foreground text-sm">Not imported: {item.reason}</p>
      </li>
    );
  }
  if (item.status === "waiting") {
    return (
      <li className="space-y-1 py-3">
        <div className="flex flex-wrap items-baseline gap-2">
          {name}
          {meta}
        </div>
        <p className="text-muted-foreground text-sm">Waiting for copy to finish</p>
      </li>
    );
  }

  const idPrefix = `inbox-${item.relative_path.replace(/[^a-zA-Z0-9]/g, "-")}`;
  return (
    <li className="py-3">
      <form
        className="space-y-3"
        noValidate
        aria-label={`Import ${item.relative_path}`}
        onSubmit={(e) => {
          e.preventDefault();
          setTouched(true);
          if (noteError || importer.isPending) return;
          setServerError(null);
          importer.mutate();
        }}
      >
        <div className="flex flex-wrap items-baseline gap-2">
          {name}
          {meta}
          <span className="text-sm">Needs permission</span>
        </div>
        <PermissionFields
          idPrefix={idPrefix}
          type={type}
          note={note}
          disabled={importer.isPending}
          error={touched ? (noteError ?? undefined) : undefined}
          onTypeChange={setType}
          onNoteChange={setNote}
          onNoteBlur={() => setTouched(true)}
        />
        <LanguageSelect
          idPrefix={`${idPrefix}-language`}
          value={language}
          disabled={importer.isPending}
          onChange={setLanguage}
        />
        {serverError && (
          <p role="alert" className="text-destructive text-sm">
            {serverError}
          </p>
        )}
        <Button type="submit" size="sm" disabled={importer.isPending}>
          {importer.isPending ? "Importing..." : "Import"}
        </Button>
      </form>
    </li>
  );
}

export function InboxItems({ data }: { data: { inbox_path_hint: string; items: InboxItem[] } }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Inbox</CardTitle>
        <CardDescription>
          Files in <code>{data.inbox_path_hint}</code>. Put them in <code>own/</code>,{" "}
          <code>campaign/&lt;name&gt;/</code> or <code>other/&lt;note&gt;/</code> to import automatically;
          files elsewhere need a permission below. Add an <code>ar/</code> or <code>en/</code> folder after
          that (for example <code>own/ar/</code>) to set the spoken language; the default is English.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <ul className="divide-y">
          {data.items.map((item) => (
            <InboxRow key={item.relative_path} item={item} />
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}

/** Shown only when the inbox holds files that need attention. */
export function InboxCard() {
  const inbox = useQuery({ queryKey: inboxKeys.list(), queryFn: fetchInbox, refetchInterval: 5000 });
  if (!inbox.data || inbox.data.items.length === 0) return null;
  return <InboxItems data={inbox.data} />;
}
