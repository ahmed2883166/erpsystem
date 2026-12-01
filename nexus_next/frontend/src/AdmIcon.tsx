import type { ReactNode, SVGProps } from "react";

export type AdmIconName =
  | "dashboard" | "journal" | "accounts" | "cost-centers" | "calendar" | "refresh"
  | "customers" | "sales" | "suppliers" | "purchases" | "inventory" | "treasury"
  | "assets" | "hr" | "reports" | "tax" | "backup" | "settings" | "monitor"
  | "approvals" | "users" | "about" | "add" | "save" | "disable" | "edit" | "export" | "close" | "check" | "print";

const paths: Record<AdmIconName, ReactNode> = {
  dashboard: <><rect x="3" y="3" width="8" height="8" rx="2"/><rect x="13" y="3" width="8" height="5" rx="2"/><rect x="13" y="10" width="8" height="11" rx="2"/><rect x="3" y="13" width="8" height="8" rx="2"/></>,
  journal: <><path d="M8 7h12M8 12h12M8 17h7"/><path d="M4 6h.01M4 12h.01M4 18h.01"/><path d="M17 16v5m-2.5-2.5h5"/></>,
  accounts: <><path d="M4 5h16M4 10h16M4 15h10M4 20h10"/><path d="M17 14v7m-3.5-3.5h7"/></>,
  "cost-centers": <><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4"/><path d="M12 3v5m9 4h-5"/></>,
  calendar: <><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M16 3v4M8 3v4M3 10h18M8 14h3m2 0h3m-8 4h3"/></>,
  refresh: <><path d="M20 7v5h-5M4 17v-5h5"/><path d="M5.6 9A7 7 0 0 1 18 6l2 6M4 12l2 6a7 7 0 0 0 12.4-3"/></>,
  customers: <><path d="M16 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="10" cy="7" r="4"/><path d="M20 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/></>,
  sales: <><path d="M4 17 10 11l4 4 6-8"/><path d="M14 7h6v6"/></>,
  suppliers: <><path d="M3 21h18M5 21V7l7-4 7 4v14M9 21v-6h6v6"/><path d="M9 9h.01M15 9h.01"/></>,
  purchases: <><path d="M3 7h18l-2 13H5L3 7Z"/><path d="M8 7a4 4 0 0 1 8 0M9 12v4m6-4v4"/></>,
  inventory: <><path d="m12 3 9 5-9 5-9-5 9-5Z"/><path d="m3 12 9 5 9-5M3 16l9 5 9-5M12 13v8"/></>,
  treasury: <><rect x="3" y="5" width="18" height="15" rx="2"/><path d="M3 9h18m-5 5h2"/><circle cx="8" cy="14" r="1"/></>,
  assets: <><path d="M4 21V5l8-3 8 3v16M8 21v-6h8v6"/><path d="M8 8h.01M16 8h.01M12 8h.01"/></>,
  hr: <><circle cx="9" cy="8" r="4"/><path d="M2 21v-2a7 7 0 0 1 14 0v2m2-13h4m-2-2v4"/></>,
  reports: <><path d="M5 3h10l4 4v14H5z"/><path d="M14 3v5h5M8 16v-3m4 3V9m4 7v-5"/></>,
  tax: <><circle cx="7" cy="7" r="3"/><circle cx="17" cy="17" r="3"/><path d="m19 5-14 14"/></>,
  backup: <><path d="M12 3v12m-4-4 4 4 4-4"/><path d="M4 17v3h16v-3"/></>,
  settings: <><path d="M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8Z"/><path d="m19.4 15 .1.1 1.4 1.1-1.4 2.4-1.7-.6a8 8 0 0 1-1.5.9l-.3 1.8h-2.8l-.3-1.8a8 8 0 0 1-1.5-.9l-1.7.6-1.4-2.4 1.4-1.1a7 7 0 0 1 0-1.8l-1.4-1.1 1.4-2.4 1.7.6a8 8 0 0 1 1.5-.9l.3-1.8h2.8l.3 1.8a8 8 0 0 1 1.5.9l1.7-.6 1.4 2.4-1.4 1.1a7 7 0 0 1 0 1.8Z" transform="translate(-1 -1) scale(1.05)"/></>,
  monitor: <><rect x="3" y="4" width="18" height="14" rx="2"/><path d="M8 21h8m-4-3v3M7 13l3-3 2 2 4-5"/></>,
  approvals: <><path d="m5 12 4 4L19 6"/><circle cx="12" cy="12" r="9"/></>,
  users: <><circle cx="9" cy="8" r="3.5"/><path d="M2.5 20v-1.5a6.5 6.5 0 0 1 13 0V20m2-11a3.5 3.5 0 0 1 0 7m2 4v-1.5a5 5 0 0 0-2-4"/></>,
  about: <><circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-8h.01"/></>,
  add: <><path d="M12 5v14M5 12h14"/></>,
  save: <><path d="M5 3h12l4 4v14H3V3h2Z"/><path d="M7 3v6h10V3M7 21v-7h10v7"/></>,
  disable: <><circle cx="12" cy="12" r="9"/><path d="m9 9 6 6m0-6-6 6"/></>,
  edit: <><path d="m15 5 4 4M4 20l4-.8L19 8a2.8 2.8 0 0 0-4-4L4 15v5Z"/></>,
  export: <><path d="M12 3v12m-4-4 4 4 4-4"/><path d="M5 17v4h14v-4"/></>,
  close: <><path d="m6 6 12 12M18 6 6 18"/></>,
  check: <><path d="m5 12 4 4L19 6"/></>,
  print: <><path d="M7 8V3h10v5M7 17H5a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><path d="M7 14h10v7H7z"/></>,
};

export default function AdmIcon({ name, size = 20, strokeWidth = 1.8, ...props }: SVGProps<SVGSVGElement> & { name: AdmIconName; size?: number; strokeWidth?: number }) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={strokeWidth} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false" {...props}>{paths[name]}</svg>;
}
