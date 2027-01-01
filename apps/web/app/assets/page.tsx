import { loadAssets } from "@/lib/admin";

import AssetsManager from "./AssetsManager";

export const dynamic = "force-dynamic";

export const metadata = {
  title: "资料库与授权",
};

export default async function AssetsPage() {
  const result = await loadAssets();

  return (
    <>
      <header className="page-head">
        <div>
          <p className="page-eyebrow">Step 01 · Source & Rights</p>
          <h1 className="page-title">资料库与授权管理</h1>
          <p className="page-sub">
            上传备考原稿（支持 PDF / TXT / MD，最大 20MB），登记授权级别、凭证与有效期。系统禁止自动提升授权，无销售授权或凭证缺失的资料将在建版时被拦截。
          </p>
        </div>
      </header>

      <AssetsManager
        initialAssets={result.ok ? result.data.items : []}
        initialError={
          result.ok ? null : `${result.message}（${result.code}，HTTP ${result.status}）`
        }
      />
    </>
  );
}
