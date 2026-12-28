"use client";

import { fetchShellJson, getShellMetaUrl } from "@/app/utils/shell-data";
import { Footer } from "@/components/Footer";
import type { Meta } from "@/type";
import { useEffect, useState } from "react";

/** shell ビルド用のフッター。発行者の情報を、同梱された静的 JSON から実行時に読む。 */
export function ShellFooter() {
  const [meta, setMeta] = useState<Meta | null>(null);

  useEffect(() => {
    let active = true;
    fetchShellJson<Meta>(getShellMetaUrl())
      .then((loaded) => {
        if (active) setMeta(loaded);
      })
      // フッターが出なくても本文は読めるので、画面は止めない
      .catch((e) => console.error("Failed to load packaged metadata:", e));
    return () => {
      active = false;
    };
  }, []);

  return meta ? <Footer meta={meta} /> : null;
}
