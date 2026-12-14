import "./globals.css";
import "@/components/heatmap/heatmap.css";
import "@/components/today/today.css";
import "./assistant.css";
import "./brutal.css";
import "./v2.css";
import "./refine.css";

export const metadata = {
  title: "Dashboard",
  description: "Vivaan's dashboard and PC agent",
  manifest: "manifest.webmanifest", // relative: works under a proxy prefix
  icons: { icon: "icon.svg", apple: "apple-touch-icon.png" },
  // Add to Home Screen on iPhone: opens full screen with the "Dash" name (needs the safe-area padding in brutal.css)
  appleWebApp: { capable: true, title: "Dash", statusBarStyle: "black-translucent" },
  other: { "apple-mobile-web-app-capable": "yes" }, // older iOS only reads the apple- name
};

export const viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#f3efe6" },
    { media: "(prefers-color-scheme: dark)", color: "#1e1e1e" },
  ],
};

export default function RootLayout({ children }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="" />
        <link
          href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;650;700&family=Space+Grotesk:wght@500;700&family=JetBrains+Mono:wght@400;600&family=Instrument+Serif&display=swap"
          rel="stylesheet"
        />
        {/* behind a prefix (/hermes) the URL must end in / or relative asset paths resolve to the host root */}
        <script dangerouslySetInnerHTML={{ __html: '(function(l){var p=l.pathname;if(p.slice(-1)!=="/"&&p.slice(-5)!==".html")l.replace(p+"/"+l.search+l.hash)})(location)' }} />
        {/* apply saved theme/accent before first paint (no flash); full prefs load from /api/ui after */}
        <script
          dangerouslySetInnerHTML={{
            __html: `try{var p=JSON.parse(localStorage.getItem("dash-ui")||"{}"),e=document.documentElement,A={orange:"#f97316",amber:"#ea7a00",yellow:"#eab308",green:"#16a34a",teal:"#0f9f8f",blue:"#2563eb",indigo:"#4f46e5",violet:"#7c3aed",pink:"#db2777",rose:"#e11d48",slate:"#475569"};if(p.theme&&p.theme!=="auto")e.setAttribute("data-theme",p.theme);e.setAttribute("data-density",p.density||"comfortable");e.setAttribute("data-style",p.style||"clean");e.setAttribute("data-font",p.font||"auto");e.setAttribute("data-radius",p.radius||"soft");if(p.glow)e.setAttribute("data-glow","");var c=p.accent==="custom"?p.accentHex:A[p.accent];if(c)e.style.setProperty("--acc-base",c)}catch(_){}`,
          }}
        />
      </head>
      <body>{children}</body>
    </html>
  );
}
