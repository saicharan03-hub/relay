/** Two dots and a hand-off: one runner passing the baton to the next. */
export function Logo({ size = 32 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="9" fill="#2B45F5" />
      <path d="M8.5 20.5c3.2-7 11.8-7 15 0" fill="none" stroke="#fff" strokeOpacity=".55" strokeWidth="2" strokeLinecap="round" />
      <circle cx="8.5" cy="20.5" r="3" fill="#fff" />
      <circle cx="23.5" cy="20.5" r="3" fill="#fff" />
      <rect x="13.5" y="9" width="5" height="9" rx="2.5" fill="#fff" transform="rotate(-18 16 13.5)" />
    </svg>
  );
}
