/**
 * 「よくあるご質問」の各項目の ID（#1420）。
 * `/faq#<ID>` の URL で開くと、その項目を開いた状態で表示する。
 * URL として外に出て、ほかのページや文書から参照されるので、質問の文面を直しても ID は変えない。
 */
export const FAQ_ITEM_IDS = {
  aboutKouchouAi: "about-kouchou-ai",
  aboutBroadlistening: "about-broadlistening",
  opinion: "opinion",
  opinionGroup: "opinion-group",
  scatterAxes: "scatter-axes",
  denseOpinions: "dense-opinions",
  hierarchy: "hierarchy",
  prompt: "prompt",
  layoutChanges: "layout-changes",
} as const;

export type FaqItemId = (typeof FAQ_ITEM_IDS)[keyof typeof FAQ_ITEM_IDS];

/** 「よくあるご質問」の 1 項目を指すリンク先 */
export function faqItemHref(id: FaqItemId): string {
  return `/faq#${id}`;
}
