import type { components } from "./schema";
import { api } from "./client";
import { requestError } from "./errors";

export type InboxItem = components["schemas"]["InboxItem"];
export type InboxList = components["schemas"]["InboxList"];
export type InboxImport = components["schemas"]["InboxImport"];

export const inboxKeys = {
  list: () => ["inbox", "list"] as const,
};

export async function fetchInbox(): Promise<InboxList> {
  const res = await api.GET("/api/inbox");
  if (res.data === undefined) throw requestError(res.response.status, res.error);
  return res.data;
}

export async function importInboxFile(body: InboxImport) {
  const res = await api.POST("/api/inbox/import", { body });
  if (res.data === undefined) throw requestError(res.response.status, res.error);
  return res.data;
}
