import type { Metadata } from "next";
import "./globals.css";
export const metadata: Metadata = {
  title: "CloudForge AI · Learning workspace",
  description: "A personal cloud learning workspace. Study a Kubernetes concept, practice, and keep an honest record of your progress."
};
export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
