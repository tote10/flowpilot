import { Activity, CalendarClock, Cable, Files, KeyRound, LayoutDashboard, LayoutTemplate, Table2, Settings, UsersRound, Workflow } from "lucide-react";

export const sections = [
  { href: "/", name: "Overview", icon: LayoutDashboard, group: "Workspace" },
  { href: "/workflows", name: "Workflows", icon: Workflow, group: "Workspace" },
  { href: "/templates", name: "Templates", icon: LayoutTemplate, group: "Workspace" },
  { href: "/files", name: "Files", icon: Files, group: "Workspace" },
  { href: "/data-studio", name: "Data studio", icon: Table2, group: "Workspace" },
  { href: "/executions", name: "Executions", icon: Activity, group: "Workspace" },
  { href: "/schedules", name: "Schedules", icon: CalendarClock, group: "Workspace" },
  { href: "/integrations", name: "Integrations", icon: Cable, group: "Manage" },
  { href: "/credentials", name: "Credentials", icon: KeyRound, group: "Manage", admin: true },
  { href: "/team", name: "Team", icon: UsersRound, group: "Manage" },
  { href: "/settings", name: "Settings", icon: Settings, group: "Manage" },
];
