import { api } from "./client";
import { httpError } from "./errors";

export async function fetchHealth() {
  const { data, response } = await api.GET("/api/health");
  if (!data) throw httpError(response.status);
  return data;
}

export async function enqueuePing(payload: string) {
  const { data, response } = await api.POST("/api/jobs/ping", { body: { payload } });
  if (!data) throw httpError(response.status);
  return data;
}

export async function fetchJob(jobId: string) {
  const { data, response } = await api.GET("/api/jobs/{job_id}", { params: { path: { job_id: jobId } } });
  if (!data) throw httpError(response.status);
  return data;
}
