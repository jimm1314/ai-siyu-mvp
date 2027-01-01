import { catalogToRecord, loadCatalog, loadProductsWithVersions, loadRuns } from "@/lib/admin";

import RunsManager from "./RunsManager";

export const dynamic = "force-dynamic";

export const metadata = {
  title: "生成任务与费用监控",
};

export default async function RunsPage({
  searchParams,
}: {
  searchParams: Promise<{ product_version_id?: string; status?: string }>;
}) {
  const { product_version_id: initialVersionId, status: initialStatus } = await searchParams;
  const [runsRes, productsRes, catalog] = await Promise.all([
    loadRuns({ status: initialStatus || undefined, limit: 50 }),
    loadProductsWithVersions(),
    loadCatalog(),
  ]);

  return (
    <>
      <header className="page-head">
        <div>
          <p className="page-eyebrow">Step 03 · Generation Runs & Budget</p>
          <h1 className="page-title">生成任务与费用监控</h1>
          <p className="page-sub">
            为商品版本发起本地模拟（<code>dry_run</code>）生成任务，按受众与渠道产出四页图文草稿；可实时刷新状态、监控费用/预算并拆解{" "}
            <code>research / content / review</code> 步骤详情。
          </p>
        </div>
      </header>

      <RunsManager
        initialRuns={runsRes.ok ? runsRes.data.items : []}
        initialError={
          runsRes.ok ? null : `${runsRes.message}（${runsRes.code}，HTTP ${runsRes.status}）`
        }
        products={productsRes.ok ? productsRes.data : []}
        catalog={catalogToRecord(catalog)}
        defaultVersionId={initialVersionId ?? ""}
        initialStatusFilter={initialStatus ?? "all"}
      />
    </>
  );
}
