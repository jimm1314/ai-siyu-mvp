import Link from "next/link";

import { loadShelf } from "@/lib/storefront";

import BuyerStore from "./BuyerStore";

export const dynamic = "force-dynamic";

export const metadata = {
  title: "买家测试页 · 备考资料小铺",
};

export default async function BuyerPage() {
  const products = await loadShelf();

  return (
    <main className="shop">
      <div className="env-bar" role="note">
        <span className="env-dot" aria-hidden="true" />
        本地模拟环境 · 真实发布与真实收款保持关闭 · 不发送外部消息
      </div>

      <header className="shop-hero">
        <div className="hero-main">
          <div className="shop-mark" aria-hidden="true">
            备
          </div>
          <div>
            <p className="eyebrow">模拟店铺 · 小红书渠道 · 买家测试页</p>
            <h1>备考资料小铺</h1>
            <p className="sub hero-sub">
              模拟下单 → 模拟支付 → 授权下载 → 退款撤销，完整走一遍买家流程。所有数据只写入本地演示库，不产生真实收款。
            </p>
          </div>
        </div>
        <Link className="back-link" href="/">
          ← 返回运营工作台
        </Link>
      </header>

      {products === null ? (
        <div className="notice notice-err" role="alert">
          无法读取商品列表：请确认 api 服务已启动（<code>/api/v1/products</code>）。
        </div>
      ) : (
        <BuyerStore products={products} />
      )}
    </main>
  );
}
