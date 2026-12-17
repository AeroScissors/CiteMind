import type { Metadata } from "next";
import { TopBar } from "@/components/shell/top-bar";
import "./globals.css";

export const metadata: Metadata = {
  title: "CiteMind",
  description: "AI search visibility monitoring and evidence-backed optimisation",
};

// Applies the saved theme before first paint (dark by default).
const themeScript = `try{var t=localStorage.getItem("citemind-theme");document.documentElement.classList.toggle("dark",t!=="light")}catch(e){document.documentElement.classList.add("dark")}`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body className="min-h-screen font-sans antialiased">
        <TopBar />
        {children}
      </body>
    </html>
  );
}
