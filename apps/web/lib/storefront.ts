// 买家测试页（/buyer）的服务端取数：只读商品与版本列表，不写库。
import { API_BASE, DEMO_TOKEN } from "./api";

export type VersionInfo = {
  product_version_id: string;
  product_id: string;
  revision: number;
  price_fen: number;
  currency: string;
  status: string;
};

export type ShelfProduct = {
  product_id: string;
  title: string;
  status: string;
  versions: VersionInfo[];
};

type ProductRow = { product_id: string; title: string; status: string; version: number };

async function getJson<T>(path: string): Promise<T | null> {
  try {
    const response = await fetch(`${API_BASE}${path}`, {
      headers: { Authorization: `Bearer ${DEMO_TOKEN}` },
      cache: "no-store",
    });
    if (!response.ok) {
      return null;
    }
    return (await response.json()) as T;
  } catch {
    return null;
  }
}

/** 读取商品与其全部版本；后端不可用时返回 null，由页面展示错误态。 */
export async function loadShelf(): Promise<ShelfProduct[] | null> {
  const list = await getJson<{ items: ProductRow[] }>("/api/v1/products");
  if (list === null) {
    return null;
  }
  const products = await Promise.all(
    list.items.map(async (product): Promise<ShelfProduct> => {
      const versions = await getJson<{ items: VersionInfo[] }>(
        `/api/v1/products/${product.product_id}/versions`,
      );
      return {
        product_id: product.product_id,
        title: product.title,
        status: product.status,
        versions: versions?.items ?? [],
      };
    }),
  );
  return products;
}
