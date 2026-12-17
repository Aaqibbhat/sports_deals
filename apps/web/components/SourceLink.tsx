"use client";

export function SourceLink({
  href,
  className,
  children,
}: {
  href: string;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <a
      href={href}
      className={className}
      target="_blank"
      rel="noopener noreferrer"
      onClick={(event) => {
        event.preventDefault();
        const opened = window.open(href, "_blank");
        if (opened) {
          opened.opener = null;
          opened.blur();
        }
        window.focus();
      }}
    >
      {children}
    </a>
  );
}
