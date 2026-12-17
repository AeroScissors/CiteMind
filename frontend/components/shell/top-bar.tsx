import { Settings } from "lucide-react";
import Link from "next/link";
import { ThemeToggle } from "./theme-toggle";

export function TopBar() {
  return (
    <header className="sticky top-0 z-30 flex h-14 items-center justify-between border-b border-border bg-background/90 px-4 backdrop-blur">
      <Link href="/" className="flex items-center gap-2 font-semibold tracking-tight">
        <span aria-hidden className="grid size-7 place-items-center rounded-md bg-accent text-[13px] font-bold text-accent-foreground">C</span>
        CiteMind
      </Link>
      <nav className="flex items-center gap-1">
        <Link href="/settings" className="inline-flex h-9 items-center gap-2 rounded-md px-3 text-sm text-muted hover:bg-surface-2 hover:text-foreground">
          <Settings className="size-4" /> Providers & settings
        </Link>
        <ThemeToggle />
      </nav>
    </header>
  );
}
