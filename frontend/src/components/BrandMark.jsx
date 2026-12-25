export default function BrandMark({ className = 'h-7 w-7' }) {
  return (
    <span
      className={`inline-flex shrink-0 items-center justify-center rounded-xl bg-accent text-white ${className}`}
      aria-hidden="true"
    >
      <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M5 13h14" />
        <path d="M7 13a5 5 0 0 0 10 0" />
        <path d="M9 19h6" />
        <path d="M12 5v4" />
      </svg>
    </span>
  );
}
