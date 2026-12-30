import { ConfigProvider } from "@/components/ConfigProvider";
import { FormatsSection } from "@/components/FormatsSection";
import { Hero } from "@/components/Hero";
import { ProtocolSection } from "@/components/ProtocolSection";
import { SiteFooter } from "@/components/SiteFooter";
import { SiteHeader } from "@/components/SiteHeader";
import { TransparencySection } from "@/components/TransparencySection";
import { TranslatorWorkspace } from "@/components/TranslatorWorkspace";

export default function HomePage() {
  return (
    <ConfigProvider>
      <div id="top" className="relative min-h-screen">
        <SiteHeader />
        <main>
          <Hero />
          <TranslatorWorkspace />
          <ProtocolSection />
          <FormatsSection />
          <TransparencySection />
        </main>
        <SiteFooter />
      </div>
    </ConfigProvider>
  );
}
