import "@fontsource-variable/inter/index.css";
import "@fontsource-variable/manrope/index.css";
import "./globals.css";

export const metadata = { title: "Arya · Hotel Reception", robots: { index: false } };

export default function Layout({ children }: { children: React.ReactNode }) {
  return <html lang="en"><body>{children}</body></html>;
}
