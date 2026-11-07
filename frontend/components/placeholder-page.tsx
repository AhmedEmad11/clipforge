import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

export function PlaceholderPage({ title, phase }: { title: string; phase: number }) {
  return (
    <div className="mx-auto max-w-2xl space-y-4">
      <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
      <Card>
        <CardHeader>
          <CardTitle>Coming in Phase {phase}</CardTitle>
          <CardDescription>This section is not built yet.</CardDescription>
        </CardHeader>
        <CardContent>
          <Badge variant="secondary">Phase {phase}</Badge>
        </CardContent>
      </Card>
    </div>
  );
}
