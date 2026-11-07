import { SourceView } from "@/components/source/source-view";

export const metadata = { title: "Video | ClipForge" };

export default async function SourcePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <SourceView id={id} />;
}
