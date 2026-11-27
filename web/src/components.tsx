import type { ReactNode } from 'react';
const paths: Record<string, ReactNode> = {
  logo: (
    <>
      <path d="M12 2 22 8v8l-10 6-10-6V8z" />
      <path d="m2 8 10 6 10-6M12 14v8m-5-11 5-3 5 3" />
    </>
  ),
  plus: <path d="M12 5v14M5 12h14" />,
  folder: <path d="M3 7V5h6l2 2h10v13H3z" />,
  chevron: <path d="m9 6 6 6-6 6" />,
  down: <path d="m6 9 6 6 6-6" />,
  chat: <path d="M20 17H9l-5 3V4h16z" />,
  chart: <path d="M4 19V5m0 14h16M8 15l4-5 3 3 5-6" />,
  trace: (
    <>
      <path d="M7 6h13M11 12h9m-5 6h5M4 4v14h7" />
    </>
  ),
  state: <path d="M3 17h5v-6h6V6h7" />,
  graph: (
    <>
      <circle cx="5" cy="12" r="2" />
      <circle cx="17" cy="5" r="2" />
      <circle cx="18" cy="18" r="2" />
      <path d="m7 11 8-5m-8 7 9 4" />
    </>
  ),
  send: <path d="m4 12 16-8-5 16-3-7zm8 1 8-9" />,
  stop: <rect x="6" y="6" width="12" height="12" rx="2" />,
  panel: (
    <>
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M15 4v16" />
    </>
  ),
  clock: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v5l3 2" />
    </>
  ),
  book: <path d="M4 5h7l1 2 1-2h7v14h-7l-1 2-1-2H4zM12 7v14" />,
  arrow: <path d="M5 12h14m-6-6 6 6-6 6" />,
  info: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 11v5m0-8v1" />
    </>
  ),
  external: <path d="M13 4h7v7m0-7-9 9m7 0v7H4V6h7" />,
  close: <path d="m6 6 12 12M18 6 6 18" />,
  expand: <path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" />,
  shrink: <path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5" />,
};
export function Icon({ name, size = 18 }: { name: string; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.65"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {paths[name]}
    </svg>
  );
}
export function Status({ status }: { status?: string | null }) {
  const names: Record<string, string> = {
    running: '运行中',
    waiting: '待回复',
    completed: '已完成',
    ok: '已完成',
    error: '失败',
    interrupted: '已中断',
  };
  return status ? (
    <span className={`status ${status}`}>
      <i />
      {names[status] || status}
    </span>
  ) : null;
}
export function Empty({
  icon = 'trace',
  title,
  children,
}: {
  icon?: string;
  title: string;
  children?: ReactNode;
}) {
  return (
    <div className="empty">
      <span className="empty-icon">
        <Icon name={icon} size={24} />
      </span>
      <strong>{title}</strong>
      {children && <div>{children}</div>}
    </div>
  );
}
