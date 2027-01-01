import { loadAssets, loadProductsWithVersions } from "@/lib/admin";

import ProductsManager from "./ProductsManager";

export const dynamic = "force-dynamic";

export const metadata = {
  title: "商品与版本",
};

export default async function ProductsPage() {
  const [productsRes, assetsRes] = await Promise.all([loadProductsWithVersions(), loadAssets()]);

  return (
    <>
      <header className="page-head">
        <div>
          <p className="page-eyebrow">Step 02 · Products & Versions</p>
          <h1 className="page-title">商品与版本管理</h1>
          <p className="page-sub">
            创建备考商品、组合已授权资料打包版本与交付文件。建版时自动复核销售授权（缺失/过期/无凭证将返回{" "}
            <code>409 sales_rights_blocked</code>），锁定版本后即可用于生成与模拟售卖。
          </p>
        </div>
      </header>

      <ProductsManager
        initialProducts={productsRes.ok ? productsRes.data : []}
        initialAssets={assetsRes.ok ? assetsRes.data.items : []}
        initialError={
          productsRes.ok
            ? null
            : `${productsRes.message}（${productsRes.code}，HTTP ${productsRes.status}）`
        }
      />
    </>
  );
}
