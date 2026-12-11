import { sections } from "../product/navigation";

export function generateStaticParams() {
  return sections.filter(({ href }) => href !== "/").map(({ href }) => ({ section: [href.slice(1)] }));
}

export default function Section() {
  return null;
}
