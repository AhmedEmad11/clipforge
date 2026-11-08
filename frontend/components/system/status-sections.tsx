import { Badge } from "@/components/ui/badge";
import { Progress } from "@/components/ui/progress";
import { formatBytes } from "@/lib/format";
import type { SystemStatus } from "@/lib/api/settings";

export function OllamaLine({ ollama }: { ollama: SystemStatus["ollama"] }) {
  let text: string;
  if (!ollama.reachable) {
    text = `Ollama at ${ollama.url} is not reachable. Run \`ollama serve\` on the host.`;
  } else if (!ollama.model_present) {
    text = `Model ${ollama.model} is not installed. Run \`ollama pull ${ollama.model}\` on the host (needs internet).`;
  } else {
    text = `Model ${ollama.model} is installed.`;
  }
  return (
    <p className="text-sm" data-testid="ollama-model">
      {text}
      {ollama.detail ? <span className="text-muted-foreground"> {ollama.detail}</span> : null}
    </p>
  );
}

export function QueuesTable({ queues }: { queues: SystemStatus["queues"] }) {
  return (
    <table className="w-full text-sm">
      <caption className="sr-only">Job queues</caption>
      <thead>
        <tr className="text-muted-foreground border-b text-left">
          <th scope="col" className="px-2 py-2 font-medium">
            Queue
          </th>
          <th scope="col" className="px-2 py-2 text-right font-medium">
            Queued
          </th>
          <th scope="col" className="px-2 py-2 text-right font-medium">
            Running
          </th>
          <th scope="col" className="px-2 py-2 text-right font-medium">
            Workers
          </th>
          <th scope="col" className="px-2 py-2 font-medium">
            Status
          </th>
        </tr>
      </thead>
      <tbody>
        {queues.map((q) => {
          const stuck = q.queued > 0 && q.workers === 0;
          return (
            <tr key={q.name} className="border-b last:border-0" data-testid={`queue-${q.name}`}>
              <th scope="row" className="px-2 py-2 text-left font-medium">
                {q.name}
              </th>
              <td className="px-2 py-2 text-right tabular-nums">{q.queued}</td>
              <td className="px-2 py-2 text-right tabular-nums">{q.running}</td>
              <td className="px-2 py-2 text-right tabular-nums">{q.workers}</td>
              <td className="px-2 py-2">
                {stuck ? (
                  <Badge variant="destructive">No worker: run `make up` to start the {q.name} worker</Badge>
                ) : (
                  <Badge variant="success">OK</Badge>
                )}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

export function DiskBar({ disk }: { disk: SystemStatus["disk"] }) {
  const used = Math.max(0, disk.total_bytes - disk.free_bytes);
  const pct = disk.total_bytes > 0 ? (used / disk.total_bytes) * 100 : 0;
  return (
    <div className="space-y-2" data-testid="disk-bar">
      <Progress value={pct} label="Media volume used" />
      <p className="text-sm">
        {formatBytes(used)} used, {formatBytes(disk.free_bytes)} free of {formatBytes(disk.total_bytes)}
        <span className="text-muted-foreground"> ({disk.path})</span>
      </p>
    </div>
  );
}

export function Warnings({ warnings }: { warnings: string[] }) {
  if (warnings.length === 0) return null;
  return (
    <div
      role="status"
      className="rounded-md border border-amber-500/60 bg-amber-500/10 p-4 text-sm"
      data-testid="system-warnings"
    >
      <p className="font-medium">Warnings</p>
      <ul className="mt-1 list-disc space-y-1 pl-5">
        {warnings.map((w) => (
          <li key={w}>{w}</li>
        ))}
      </ul>
    </div>
  );
}
