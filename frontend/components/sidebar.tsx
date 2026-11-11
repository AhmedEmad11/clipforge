"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { cn } from "@/lib/utils";

export const NAV_ITEMS = [
  { href: "/videos", label: "Videos" },
  { href: "/campaigns", label: "Campaigns" },
  { href: "/review", label: "Review" },
  { href: "/log", label: "Log" },
  { href: "/settings", label: "Settings" },
  { href: "/system", label: "System" },
] as const;

export function Sidebar() {
  const pathname = usePathname();
  return (
    <aside className="bg-card flex w-56 shrink-0 flex-col gap-6 border-r p-4">
      <Link href="/videos" className="px-2 text-lg font-semibold tracking-tight">
        ClipForge
      </Link>
      <nav aria-label="Main" className="flex flex-col gap-1">
        {NAV_ITEMS.map((item) => {
          const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
          return (
            <Link
              key={item.href}
              href={item.href}
              aria-current={active ? "page" : undefined}
              className={cn(
                "hover:bg-accent rounded-md px-2 py-1.5 text-sm transition-colors",
                active ? "bg-accent text-accent-foreground font-medium" : "text-muted-foreground",
              )}
            >
              {item.label}
            </Link>
          );
        })}
      </nav>
    </aside>
  );
}
