const PATHS: Record<string, string> = {
  overview: "M4 13h4l2.5-7 3.5 12 2.5-8H20",
  jobs: "M4 6h16M4 12h16M4 18h10",
  schedules: "M12 7v5l3 2M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z",
  plus: "M12 5v14M5 12h14",
  x: "M6 6l12 12M18 6 6 18",
  retry: "M4 12a8 8 0 0 1 14-5.3L20 9M20 4v5h-5M20 12a8 8 0 0 1-14 5.3L4 15M4 20v-5h5",
  stop: "M7 7h10v10H7z",
  trash: "M5 7h14M10 7V5h4v2M7 7l1 12h8l1-12",
  search: "M11 5a6 6 0 1 0 0 12 6 6 0 0 0 0-12ZM16 16l4 4",
  bolt: "M13 3 5 13h6l-1 8 8-10h-6l1-8Z",
  play: "M8 5v14l11-7Z",
  link: "M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1",
  logout: "M10 5H5v14h5M15 8l4 4-4 4M19 12H9",
  chevron: "M9 6l6 6-6 6",
  check: "M5 12.5l4.5 4.5L19 7.5",
  alert: "M12 8v5M12 16.5v.5M12 3 2.5 20h19L12 3Z",
  pipeline: "M5 5h4v4H5zM15 5h4v4h-4zM10 15h4v4h-4zM7 9v2a2 2 0 0 0 2 2h1M17 9v2a2 2 0 0 1-2 2h-1",
};

export function Icon({ name, size = 18 }: { name: keyof typeof PATHS | string; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8}
         strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className="icon">
      <path d={PATHS[name] ?? ""} />
    </svg>
  );
}
