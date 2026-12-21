import type { Metadata } from "next";
import { Gate } from "@/components/Shell";
import { Providers } from "@/components/Providers";
import "./globals.css";

export const metadata: Metadata = {
  title: "EXBOT",
  description: "Quantitative research terminal for crypto, Forex, options, and gold.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" data-theme="dark">
      <head>
        <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.2/css/all.min.css" />
      </head>
      <body className="font-sans antialiased">
        <script dangerouslySetInnerHTML={{ __html: "try{document.documentElement.dataset.theme=localStorage.getItem('exbot_theme')||'dark'}catch(e){}" }} />
        <Providers>
          <Gate>{children}</Gate>
        </Providers>
      </body>
    </html>
  );
}
