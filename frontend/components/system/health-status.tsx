import { Badge } from "@/components/ui/badge";
import type { components } from "@/lib/api/schema";

type Health = components["schemas"]["HealthResponse"];

const SERVICES = [
  { key: "database", label: "Database", hint: "run `make up` and `make migrate`" },
  { key: "redis", label: "Redis", hint: "run `make up`" },
  { key: "ollama", label: "Ollama", hint: "run `ollama serve` on the host" },
] as const;

export function HealthStatus({ health }: { health: Health }) {
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2 text-sm">
        <span>Overall:</span>
        <Badge variant={health.status === "ok" ? "success" : "destructive"}>{health.status}</Badge>
        <span className="text-muted-foreground">API v{health.version}</span>
      </div>
      <ul className="divide-y rounded-md border">
        {SERVICES.map(({ key, label, hint }) => {
          const check = health.checks[key];
          return (
            <li
              key={key}
              className="flex items-center justify-between gap-4 px-4 py-3"
              data-testid={`check-${key}`}
            >
              <div>
                <div className="font-medium">{label}</div>
                <div className="text-muted-foreground text-sm">
                  {check.detail ?? (check.ok ? "Reachable" : `Unreachable: ${hint}`)}
                </div>
              </div>
              <Badge variant={check.ok ? "success" : "destructive"}>{check.ok ? "OK" : "Down"}</Badge>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
