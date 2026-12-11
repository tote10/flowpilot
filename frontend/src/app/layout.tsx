import type { Metadata } from "next";
import "./globals.css";
import "./product/product.css";
import "./product/refinement.css";
import { WorkflowWorkspace } from "./workflows/workspace";

export const metadata: Metadata = {
  title: "FlowPilot",
  description: "Build, run, and inspect business automations.",
  referrer: "no-referrer",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body><WorkflowWorkspace />{children}</body>
    </html>
  );
}
