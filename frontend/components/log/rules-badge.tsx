import { Badge } from "@/components/ui/badge";

export type RulesStatus = "passed" | "overridden" | "failed" | null;

/** Rules status of a Log clip (FR-CMP-11): null when no campaign check ran. */
export function rulesStatus(c: {
  rules_passed?: boolean | null;
  rules_override_reason?: string | null;
}): RulesStatus {
  if (c.rules_override_reason) return "overridden";
  if (c.rules_passed === true) return "passed";
  if (c.rules_passed === false) return "failed";
  return null;
}

export function RulesBadge({
  rulesPassed,
  overrideReason,
}: {
  rulesPassed?: boolean | null;
  overrideReason?: string | null;
}) {
  const status = rulesStatus({ rules_passed: rulesPassed, rules_override_reason: overrideReason });
  if (!status) return null;
  if (status === "passed") return <Badge variant="success">Rules passed</Badge>;
  if (status === "failed") return <Badge variant="destructive">Rules failed</Badge>;
  return (
    <Badge variant="secondary" title={`Kept with override: ${overrideReason}`}>
      Rules overridden
    </Badge>
  );
}
