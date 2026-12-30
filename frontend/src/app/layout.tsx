import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";

import "@fontsource-variable/fraunces";
import "@fontsource-variable/fraunces/wght-italic.css";
import "@fontsource-variable/manrope";
import "./globals.css";

export const metadata: Metadata = {
  title: "Traducteur Fidèle FR — Traduire chaque mot, préserver chaque page",
  description:
    "Téléversez un EPUB, PDF, DOCX, ODT, TXT, HTML, Markdown ou RTF : obtenez une traduction française intégrale, dans sa mise en page d'origine, avec des images strictement intactes et sans plafond de mots.",
  applicationName: "Traducteur Fidèle FR",
  keywords: [
    "traduction fidèle",
    "traduire EPUB",
    "traduire PDF",
    "traduire DOCX",
    "traduction français",
    "auto-hébergement",
  ],
  openGraph: {
    title: "Traducteur Fidèle FR",
    description:
      "Chaque mot traduit, chaque page intacte. Traduction française intégrale de vos documents, dans leur format d'origine.",
    locale: "fr_FR",
    type: "website",
  },
};

export const viewport: Viewport = {
  themeColor: "#f2ede2",
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="fr">
      <body>{children}</body>
    </html>
  );
}
