/** Renders untrusted data as text only (React escapes it; no HTML is injected). */
export function JsonView({ value, className = "" }: { value: unknown; className?: string }) {
  return (
    <pre className={`max-h-96 overflow-auto rounded-md border border-border bg-background p-3 font-mono text-[11px] leading-relaxed max-w-full min-w-0 whitespace-pre-wrap [overflow-wrap:anywhere] ${className}`}>
      {typeof value === "string" ? value : JSON.stringify(value, null, 2)}
    </pre>
  );
}

export function ExternalLink({ href, children }: { href: string; children?: React.ReactNode }) {
  // Only http(s) links are rendered as links; anything else is shown as text.
  const safe = /^https?:\/\//i.test(href);
  if (!safe) return <span className="break-all">{children ?? href}</span>;
  return (
    <a href={href} target="_blank" rel="noopener noreferrer nofollow" className="break-all text-accent hover:underline">
      {children ?? href}
    </a>
  );
}
