import Link from "next/link";

import { catalogToRecord, loadCatalog, loadOrders } from "@/lib/admin";

import OrdersManager from "./OrdersManager";

export const dynamic = "force-dynamic";

export const metadata = {
  title: "订单与售后",
};

export default async function OrdersPage() {
  const [ordersRes, catalog] = await Promise.all([
    loadOrders({ limit: 50, role: "support" }),
    loadCatalog(),
  ]);

  return (
    <>
      <header className="page-head">
        <div>
          <p className="page-eyebrow">Orders & After-Sales · RBAC Isolation</p>
          <h1 className="page-title">订单与售后后台</h1>
          <p className="page-sub">
            买家标识全程脱敏（仅保留前 4 位）。客服（<code>support</code>）与运营（<code>operator</code>）可补发交付；财务（<code>finance</code>）可确认退款并联动撤销下载权益。
          </p>
        </div>
        <div className="page-actions">
          <Link href="/buyer" className="btn btn-accent">
            去买家沙盒下单 →
          </Link>
        </div>
      </header>

      <OrdersManager
        initialOrders={ordersRes.ok ? ordersRes.data.items : []}
        initialError={
          ordersRes.ok ? null : `${ordersRes.message}（${ordersRes.code}，HTTP ${ordersRes.status}）`
        }
        catalog={catalogToRecord(catalog)}
      />
    </>
  );
}
