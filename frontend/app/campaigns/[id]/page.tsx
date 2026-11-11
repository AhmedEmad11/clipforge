import { CampaignDetail } from "@/components/campaigns/campaign-detail";

export const metadata = { title: "Campaign | ClipForge" };

export default async function CampaignPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <CampaignDetail id={id} />;
}
