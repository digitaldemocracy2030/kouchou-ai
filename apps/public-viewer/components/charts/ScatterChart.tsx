import { Tooltip } from "@/components/ui/tooltip";
import { groupArgumentsByCluster, splitArgumentsByFilter, toIdSet } from "@/lib/argumentIndex";
import { useLanguage } from "@/lib/i18n/LanguageContext";
import { wrapJapaneseText } from "@/lib/wrapJapaneseText";
import type { Argument, Cluster, Comments, Config } from "@/type";
import { Box, Flex, Icon, IconButton, Text } from "@chakra-ui/react";
import { CircleHelp } from "lucide-react";
import type { Annotation, Data, Layout, PlotMouseEvent } from "plotly.js";
import type { WheelEvent as ReactWheelEvent } from "react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ChartCore } from "./ChartCore";
import { clipScatterOutlinesWithVoronoi } from "./clipScatterOutlinesWithVoronoi";
import { buildClusterColorMap, clusterColor } from "./clusterColors";
import { type OutlineClipper, makeScatterOutlineLayer } from "./scatterOutlines";

// 意見を持たないクラスタに使う空配列（参照を共有するので変更しないこと）
const NO_ARGUMENTS: Argument[] = [];

// ホバーに添える元コメント本文の最大文字数。長文の全文は階層リストなどで読めるので、ホバーは先頭だけにする
const ORIGINAL_COMMENT_HOVER_LIMIT = 200;

// report.html の _safe_source_url（Python の urlparse）と同じく、「http(s)://」の直後のホスト名が空でないかを、
// ブラウザの URL 解析が補う前の文字列で確かめる。new URL は "https:///x" や "https:x" もホスト名 x として読むため
function hasHostAfterScheme(url: string): boolean {
  const authority = /^https?:\/\/([^/?#]*)/i.exec(url.replace(/[\t\n\r]/g, ""))?.[1];
  if (authority === undefined) return false;
  const hostAndPort = authority.slice(authority.lastIndexOf("@") + 1);
  const host = hostAndPort.startsWith("[") ? hostAndPort.slice(1).split("]")[0] : hostAndPort.split(":")[0];
  return host !== "";
}

// 点クリックで開く出典 URL は、ホスト名のある http(s) の絶対 URL だけにする（report.html の _safe_source_url と同じ判定）。
// 公開 API の側でも同じく絞っているが、API を通らずに作られた結果 JSON を表示する場合もあるため、ここでも確かめる。
function openSourceUrl(url: string) {
  const trimmed = url.trim();
  try {
    const parsed = new URL(trimmed);
    if (
      (parsed.protocol === "http:" || parsed.protocol === "https:") &&
      parsed.hostname &&
      hasHostAfterScheme(trimmed)
    ) {
      window.open(trimmed, "_blank", "noopener,noreferrer");
      return;
    }
  } catch {
    // 相対 URL や不正な文字列は開かない
  }
  console.log("Skipped non-http(s) source URL");
}

export function truncateText(text: string, limit: number): string {
  const chars = Array.from(text);
  return chars.length > limit ? `${chars.slice(0, limit).join("")}…` : text;
}

// フィルタで全点が除外された（plot 上でグレー表示される）クラスタの凡例 swatch 色。
// plot 側の notMatchingData と同じ色にして視覚的に整合させる。
const FILTERED_SWATCH_COLOR = "#cccccc";
const DENSITY_CONTEXT_COLOR = "#dedede";

// ページを読み進めるためのホイール操作で図が拡大縮小されないようにする（#493）。
// ポインタが図に入った直後はホイールをページスクロールに流し、ホイールが止まってから
// WHEEL_ZOOM_UNLOCK_DELAY_MS 経ったら拡大縮小に切り替える。切り替わるまでは白い半透明の
// オーバーレイを重ねて「いまはページスクロール中」と示す（デザイン合意: 白系オーバーレイ・約 500ms のフェード・カーソル切替）。
const WHEEL_ZOOM_UNLOCK_DELAY_MS = 600;
const WHEEL_GUARD_FADE_MS = 500;

const annotationLabelWidth = 228; // ラベルの最大横幅を指定
const annotationFontsize = 14; // フォントサイズを指定

// ラベルのテキストを折り返すための関数
function wrapLabelText(text: string): string {
  // 英語と日本語の文字数を考慮して、適切な長さで折り返す

  const alphabetWidth = 0.6; // 英字の幅

  let result = "";
  let currentLine = "";
  let currentLineLength = 0;

  // 文字ごとに処理
  for (let i = 0; i < text.length; i++) {
    const char = text[i];

    // 英字と日本語で文字幅を考慮
    // ASCIIの範囲（半角文字）かそれ以外（全角文字）かで幅を判定
    const charWidth = /[!-~]/.test(char) ? alphabetWidth : 1;
    const charLength = charWidth * annotationFontsize;
    currentLineLength += charLength;

    if (currentLineLength > annotationLabelWidth) {
      // 現在の行が最大幅を超えた場合、改行
      result += `${currentLine}<br>`;
      currentLine = char; // 新しい行の開始
      currentLineLength = charLength; // 新しい行の長さをリセット
    } else {
      currentLine += char; // 現在の行に文字を追加
    }
  }

  // 最後の行を追加
  if (currentLine) {
    result += `${currentLine}`;
  }

  return result;
}

type Props = {
  clusterList: Cluster[];
  argumentList: Argument[];
  targetLevel: number;
  onHover?: () => void;
  showClusterLabels?: boolean;
  // フィルター適用後の引数IDのリストを受け取り、フィルターに該当しないポイントの表示を変更する
  filteredArgumentIds?: string[];
  config?: Config; // ソースリンク機能の有効/無効を制御するため
  // 元コメント本文（comment_id → 本文）。config.enable_original_comments が true のときだけホバーに出す
  comments?: Comments;
  showConvexHull?: boolean; // クラスタの輪郭を表示するか
  // 開発用比較画面では null で未調整の凸包を描く。
  outlineClipper?: OutlineClipper | null;
  prototypeViewport?: {
    x: [number, number];
    y: [number, number];
    clusterIds: readonly string[];
    guidePath: string;
    remainingPath?: string;
  };
  // クラスタ上の点をクリックした時に、そのクラスタIDを通知する（連動文章・一覧のハイライト用）
  onSelectCluster?: (clusterId: string) => void;
  // 濃い意見モードでは背景点と帰属凡例を表示し、図にラベルを重ねない
  isDensityView?: boolean;
  // 全画面表示か。全画面ではページがスクロールしないので、ホイールの拡大縮小を常に有効にする
  isFullscreen?: boolean;
};

/**
 * 散布図の見方と操作方法を示すヒントの中身。見方（点・軸・距離・件数、#1212）を先に置き、
 * 輪郭の説明は輪郭を描いているときだけ出す。クリックでソースを開く挙動はソースリンク有効時のみ、
 * 点のクリックでグループの説明を出す挙動は全画面以外でグループを選べるときのみ案内する。
 */
export function ScatterHint({
  showConvexHull,
  showOriginalComments,
  showSourceLink,
  showSelectGroup = false,
}: { showConvexHull: boolean; showOriginalComments: boolean; showSourceLink: boolean; showSelectGroup?: boolean }) {
  const { messages } = useLanguage();
  return (
    <Box fontSize="xs" lineHeight="1.6">
      <Text fontWeight="bold" mb={1}>
        {messages.scatterReadingTitle}
      </Text>
      {messages.scatterReadingItems.map((item) => (
        <Text key={item}>{item}</Text>
      ))}
      {showConvexHull && <Text>{messages.scatterReadingHull}</Text>}
      <Text fontWeight="bold" mt={2} mb={1}>
        {messages.scatterHelpTitle}
      </Text>
      {messages.scatterHelpItems.map((item) => (
        <Text key={item}>{item}</Text>
      ))}
      {showOriginalComments && <Text>{messages.scatterHelpOriginalComment}</Text>}
      {showSelectGroup ? (
        <Text>{showSourceLink ? messages.scatterHelpSelectGroupAndSourceLink : messages.scatterHelpSelectGroup}</Text>
      ) : (
        showSourceLink && <Text>{messages.scatterHelpSourceLink}</Text>
      )}
    </Box>
  );
}

/**
 * 意見の座標と指定階層のクラスタを散布図で表示する。
 * 絞り込み対象外の意見も灰色で残し、元の分布との比較を可能にする。
 * ソースへの遷移はレポート設定に従い、Plotly Cloudへの送信導線は表示しない。
 */
export function ScatterChart({
  clusterList,
  argumentList,
  targetLevel,
  onHover,
  showClusterLabels,
  filteredArgumentIds, // フィルター済みIDリスト（フィルター条件に合致する引数のID）
  config,
  comments,
  showConvexHull,
  outlineClipper = clipScatterOutlinesWithVoronoi,
  prototypeViewport,
  onSelectCluster,
  isDensityView,
  isFullscreen,
}: Props) {
  const { language, messages } = useLanguage();
  const showPlotLabels = showClusterLabels && !isDensityView;
  const focusedClusters = prototypeViewport?.clusterIds;
  // 全ての引数を表示するため、argumentListをそのまま使用
  // フィルター条件に合致しないものは後で灰色表示する
  const allArguments = argumentList;

  // フィルタ判定は Set で行う。配列の includes だと全意見 N 件 × フィルタ ID |F| 件の比較になり、大規模レポートで固まる。
  const filteredIdSet = useMemo(() => toIdSet(filteredArgumentIds), [filteredArgumentIds]);
  // cluster_id → 意見の索引。クラスタごとに全意見を filter すると、クラスタ数 × 意見数の走査になるため 1 回だけ作る。
  const argumentsByCluster = useMemo(() => groupArgumentsByCluster(allArguments), [allArguments]);
  const argumentsOf = useCallback(
    (clusterId: string) => argumentsByCluster.get(clusterId) ?? NO_ARGUMENTS,
    [argumentsByCluster],
  );
  // 意見本文の折り返し（wrapJapaneseText）は全意見分だと重いので、意見ごとに 1 回だけ計算して覚えておく
  const wrappedTextCacheRef = useRef(new WeakMap<Argument, string>());
  const wrapArgumentText = useCallback((arg: Argument) => {
    const cache = wrappedTextCacheRef.current;
    let text = cache.get(arg);
    if (text === undefined) {
      text = wrapJapaneseText(arg.argument, 30);
      cache.set(arg, text);
    }
    return text;
  }, []);

  // 元コメント本文をホバーに添える。レポート作成者が公開を明示した（config.enable_original_comments）ときだけ出し、
  // 長文はホバー枠に収まるよう先頭だけにする
  const showOriginalComments = Boolean(config?.enable_original_comments && comments);
  const originalCommentCacheRef = useRef(new WeakMap<Argument, string>());
  const originalCommentText = useCallback(
    (arg: Argument) => {
      if (!showOriginalComments || !comments) return "";
      const cache = originalCommentCacheRef.current;
      let text = cache.get(arg);
      if (text === undefined) {
        const body = comments[String(arg.comment_id)]?.comment ?? "";
        // wrapJapaneseText が & < > をエスケープするので、投稿者の本文の <b> などは Plotly の書式にならない
        text = body ? wrapJapaneseText(truncateText(body, ORIGINAL_COMMENT_HOVER_LIMIT), 30) : "";
        cache.set(arg, text);
      }
      return text;
    },
    [showOriginalComments, comments],
  );

  // clusterList.filter() は毎レンダリング新しい配列参照を生成するため、
  // hullTraces の useMemo deps に含める際に参照が安定するよう useMemo でメモ化する
  const targetClusters = useMemo(
    () => clusterList.filter((cluster) => cluster.level === targetLevel),
    [clusterList, targetLevel],
  );
  // 濃いグループ外の意見を、色付きの点の後ろに 1 意見 1 点で残す。
  const densityContextTrace = useMemo(() => {
    if (!isDensityView) return null;
    const denseIds = new Set(targetClusters.map((cluster) => cluster.id));
    const background = allArguments.filter((arg) => !arg.cluster_ids.some((id) => denseIds.has(id)));
    if (background.length === 0) return null;

    return {
      x: background.map((arg) => arg.x),
      y: background.map((arg) => arg.y),
      type: "scattergl",
      mode: "markers",
      marker: { size: 6, color: DENSITY_CONTEXT_COLOR },
      hoverinfo: "skip",
      showlegend: false,
    };
  }, [allArguments, isDensityView, targetClusters]);
  const clusterColorMap = useMemo(() => buildClusterColorMap(targetClusters), [targetClusters]);

  const clusterColorMapA = useMemo(
    () =>
      targetClusters.reduce(
        (acc, cluster, index) => {
          const alpha = 0.8; // アルファ値を指定
          acc[cluster.id] =
            clusterColor(index) +
            Math.floor(alpha * 255)
              .toString(16)
              .padStart(2, "0");
          return acc;
        },
        {} as Record<string, string>,
      ),
    [targetClusters],
  );

  // 濃い意見グループ（最深階層の表示対象クラスタ）が、どの第一階層（level === 1）クラスタに
  // 属するかを `parent` チェーンを辿って解決する。帰属情報は既存の Cluster データ構造
  // （cluster.parent）だけで辿れるため、新たなデータ追加は不要。
  const clusterById = useMemo(() => {
    const map = new Map<string, Cluster>();
    for (const cluster of clusterList) map.set(cluster.id, cluster);
    return map;
  }, [clusterList]);

  const resolveTopAncestor = useCallback(
    (cluster: Cluster): Cluster | undefined => {
      let current: Cluster | undefined = cluster;
      const visited = new Set<string>(); // 万一の循環参照でも無限ループしないよう防御
      while (current && current.level > 1) {
        if (visited.has(current.id)) return undefined;
        visited.add(current.id);
        if (!current.parent) break;
        current = clusterById.get(current.parent);
      }
      return current && current.level === 1 ? current : undefined;
    },
    [clusterById],
  );

  // 帰属可視化用のデータ。各濃いグループの親ラベル（hover 用）と、
  // 第一階層クラスタごとにグルーピングした凡例データ（色対応つき）を作る。
  const parentAttribution = useMemo(() => {
    if (!isDensityView) return null;

    // plot のグレー化判定と整合させるため、フィルタ条件に合致する引数を 1 件以上持つ
    // クラスタ ID の集合を 1 パスで作る。plot 側の allElementsFiltered
    // （filteredArgumentIds && (matching.length === 0 || cluster.allFiltered)）と同条件。
    const clusterIdsWithMatching = new Set<string>();
    if (filteredIdSet) {
      for (const arg of allArguments) {
        if (!filteredIdSet.has(arg.arg_id)) continue;
        for (const clusterId of arg.cluster_ids) clusterIdsWithMatching.add(clusterId);
      }
    }

    const labelByClusterId = new Map<string, string>();
    const groupMap = new Map<
      string,
      {
        parentId: string;
        parentLabel: string;
        members: { id: string; label: string; color: string; filteredOut: boolean }[];
      }
    >();
    for (const cluster of targetClusters) {
      const top = resolveTopAncestor(cluster);
      const parentLabel = top?.label ?? messages.unknownParentCluster;
      labelByClusterId.set(cluster.id, parentLabel);
      const key = top?.id ?? "__unknown__";
      // このクラスタの点が plot 上で全てグレー表示になる（表示対象が 0 件）か
      const filteredOut =
        Boolean(filteredIdSet) && (!clusterIdsWithMatching.has(cluster.id) || Boolean(cluster.allFiltered));
      if (!groupMap.has(key)) groupMap.set(key, { parentId: key, parentLabel, members: [] });
      groupMap.get(key)?.members.push({
        id: cluster.id,
        label: cluster.label,
        color: filteredOut ? FILTERED_SWATCH_COLOR : clusterColorMap[cluster.id],
        filteredOut,
      });
    }
    return { labelByClusterId, groups: Array.from(groupMap.values()) };
  }, [isDensityView, targetClusters, resolveTopAncestor, clusterColorMap, allArguments, filteredIdSet, messages]);

  // ホイール拡大縮小のロック。通常表示ではロックから始め、ホイールが止まって一定時間経つと解除する。
  // ポインタが図から出たら再びロックする。タッチ操作（ピンチ・ドラッグ）は wheel を発生させないので影響しない。
  const wheelZoomGuardActive = !isFullscreen;
  const [showWheelGuard, setShowWheelGuard] = useState(false);
  const wheelZoomLockedRef = useRef(true);
  const wheelUnlockTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const clearWheelUnlockTimer = useCallback(() => {
    if (wheelUnlockTimerRef.current) {
      clearTimeout(wheelUnlockTimerRef.current);
      wheelUnlockTimerRef.current = null;
    }
  }, []);
  const handleWheelCapture = useCallback(
    (event: ReactWheelEvent<HTMLDivElement>) => {
      if (!wheelZoomGuardActive) return;
      // ctrl 付きの wheel はトラックパッドのピンチ（拡大縮小の意図が明確）なので止めない
      if (event.ctrlKey) return;
      if (!wheelZoomLockedRef.current) return;
      // capture 段階で伝播を止めると、Plotly が dragger 要素に付けた wheel リスナーに届かない。
      // preventDefault はしないので、ブラウザは通常どおりページをスクロールする。
      event.stopPropagation();
      setShowWheelGuard(true);
      clearWheelUnlockTimer();
      wheelUnlockTimerRef.current = setTimeout(() => {
        wheelUnlockTimerRef.current = null;
        wheelZoomLockedRef.current = false;
        setShowWheelGuard(false);
      }, WHEEL_ZOOM_UNLOCK_DELAY_MS);
    },
    [wheelZoomGuardActive, clearWheelUnlockTimer],
  );
  const relockWheelZoom = useCallback(() => {
    clearWheelUnlockTimer();
    wheelZoomLockedRef.current = true;
    setShowWheelGuard(false);
  }, [clearWheelUnlockTimer]);
  useEffect(() => clearWheelUnlockTimer, [clearWheelUnlockTimer]);

  const chartWrapperRef = useRef<HTMLDivElement>(null);
  const [plotSize, setPlotSize] = useState<{ width: number; height: number }>();
  useEffect(() => {
    const wrapper = chartWrapperRef.current;
    if (!wrapper || typeof ResizeObserver === "undefined") return;

    // 凡例の表示や折り返しでも描画領域が変わる。ウィンドウのリサイズだけでは Plotly が追従しない。
    const observer = new ResizeObserver(([entry]) => {
      const width = Math.round(entry.contentRect.width);
      const height = Math.round(entry.contentRect.height);
      if (width < 10 || height < 10) return;
      setPlotSize((previous) =>
        previous?.width === width && previous.height === height ? previous : { width, height },
      );
    });
    observer.observe(wrapper);
    return () => observer.disconnect();
  }, []);

  // ホバー中だけ該当のアノテーション（クラスタラベル）を非表示にする。
  const hideTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const onHoverRef = useRef(onHover);
  onHoverRef.current = onHover;

  // arg_id → アノテーションインデックスのマッピング（イベントハンドラからref経由で参照）
  // 注釈は意見が 0 件のクラスタを除いて作るので、インデックスも同じ順のクラスタ列で数える
  const argToAnnotationIndexRef = useRef<Map<string, number[]>>(new Map());
  const argToAnnotationIndex = useMemo(() => {
    const map = new Map<string, number[]>();
    if (!showPlotLabels) return map;
    const labelledClusters = targetClusters.filter((cluster) => argumentsOf(cluster.id).length > 0);
    for (const arg of allArguments) {
      const indices: number[] = [];
      for (let i = 0; i < labelledClusters.length; i++) {
        if (arg.cluster_ids.includes(labelledClusters[i].id)) {
          indices.push(i);
        }
      }
      if (indices.length > 0) map.set(arg.arg_id, indices);
    }
    return map;
  }, [allArguments, targetClusters, argumentsOf, showPlotLabels]);
  argToAnnotationIndexRef.current = argToAnnotationIndex;

  // Plotly gd 要素の参照とハンドラを保持し、差し替え・アンマウント時にクリーンアップする
  type PlotlyGd = HTMLElement & {
    on?: (event: string, handler: (data: unknown) => void) => void;
    removeListener?: (event: string, handler: (data: unknown) => void) => void;
  };
  const boundGdRef = useRef<PlotlyGd | null>(null);
  const hoverHandlerRef = useRef<((data: unknown) => void) | null>(null);
  const unhoverHandlerRef = useRef<((data: unknown) => void) | null>(null);

  /** 旧 gd からリスナーを解除する */
  const detachHoverListeners = useCallback(() => {
    const oldGd = boundGdRef.current;
    if (!oldGd?.removeListener) return;
    if (hoverHandlerRef.current) oldGd.removeListener("plotly_hover", hoverHandlerRef.current);
    if (unhoverHandlerRef.current) oldGd.removeListener("plotly_unhover", unhoverHandlerRef.current);
    hoverHandlerRef.current = null;
    unhoverHandlerRef.current = null;
    boundGdRef.current = null;
  }, []);

  useEffect(() => {
    return () => {
      // アンマウント時: タイマーとイベントリスナーをクリーンアップ
      if (hideTimerRef.current) clearTimeout(hideTimerRef.current);
      detachHoverListeners();
    };
  }, [detachHoverListeners]);

  // react-plotly.js の onUpdate は (figure, gd) で呼ばれる。
  // gd は Plotly が .on() メソッドを付与した HTMLElement。
  const onUpdate = (_figure: unknown, graphDiv?: Readonly<HTMLElement>) => {
    // Plotly単体で設定できないデザインを、onUpdateのタイミングでHTMLをオーバーライドして解決する

    applyScatterChartDomOverrides();

    // Plotly gd 要素に hover/unhover イベントを直接登録
    // graphDiv が差し替わった場合は旧リスナーを解除して再登録する
    const gd = graphDiv as PlotlyGd | undefined;
    if (boundGdRef.current && boundGdRef.current !== gd) {
      detachHoverListeners();
    }
    if (gd?.on && !boundGdRef.current) {
      const handleHover = (eventData: unknown) => {
        if (hideTimerRef.current) clearTimeout(hideTimerRef.current);
        const ed = eventData as { points?: Array<{ customdata?: { arg_id?: string } }> } | undefined;
        const point = ed?.points?.[0];
        const argId = point?.customdata?.arg_id;
        const wrapper = chartWrapperRef.current;
        if (argId && wrapper) {
          const annotationEls = wrapper.querySelectorAll("g.annotation");
          // まず全ラベルを復帰してから、該当クラスタのラベルだけ非表示にする
          for (const g of annotationEls) {
            (g as HTMLElement).style.opacity = "1";
            (g as HTMLElement).style.transition = "opacity 0.15s ease";
          }
          const annotationIndices = argToAnnotationIndexRef.current.get(argId) ?? [];
          for (const idx of annotationIndices) {
            const el = annotationEls[idx] as HTMLElement | undefined;
            if (el) {
              el.style.opacity = "0";
              el.style.transition = "opacity 0.15s ease";
            }
          }
        }
        onHoverRef.current?.();
      };
      const handleUnhover = () => {
        if (hideTimerRef.current) clearTimeout(hideTimerRef.current);
        hideTimerRef.current = setTimeout(() => {
          const wrapper = chartWrapperRef.current;
          if (!wrapper) return;
          for (const g of wrapper.querySelectorAll("g.annotation")) {
            (g as HTMLElement).style.opacity = "1";
            (g as HTMLElement).style.transition = "opacity 0.15s ease";
          }
        }, 300);
      };
      gd.on("plotly_hover", handleHover);
      gd.on("plotly_unhover", handleUnhover);
      hoverHandlerRef.current = handleHover;
      unhoverHandlerRef.current = handleUnhover;
      boundGdRef.current = gd;
    }
  };

  // フィルター条件に合致するアイテムと合致しないアイテムの分割結果を、クラスタごとに 1 回だけ計算して使い回す
  // （散布図のトレースとラベル注釈の判定で同じ分割を 2 回走らせないため）
  const separateDataByFilter = useMemo(() => {
    const splitByClusterId = new Map<string, ReturnType<typeof splitArgumentsByFilter>>();
    return (cluster: Cluster) => {
      let split = splitByClusterId.get(cluster.id);
      if (!split) {
        split = splitArgumentsByFilter(argumentsOf(cluster.id), filteredIdSet);
        splitByClusterId.set(cluster.id, split);
      }
      return split;
    };
  }, [argumentsOf, filteredIdSet]);

  // 各クラスターのデータを生成（フィルター対象外を背面に、フィルター対象を前面に描画するため分離）
  // 描画データは入力が変わったときだけ作り直す（無関係な state 変更での再描画で全意見を加工し直さないため）
  const clusterDataSets = useMemo(
    () =>
      targetClusters.map((cluster) => {
        // クラスターに属するすべての引数を取得（フィルター状況に関係なく）
        const allClusterArguments = argumentsOf(cluster.id);

        // クラスター中心はフィルター状況に関わらず、すべての要素から計算
        const allXValues = allClusterArguments.map((arg) => arg.x);
        const allYValues = allClusterArguments.map((arg) => arg.y);

        const centerX = allXValues.length > 0 ? allXValues.reduce((sum, val) => sum + val, 0) / allXValues.length : 0;
        const centerY = allYValues.length > 0 ? allYValues.reduce((sum, val) => sum + val, 0) / allYValues.length : 0;

        // フィルター適用後の表示用データを分離
        const { matching, notMatching } = separateDataByFilter(cluster);

        // フィルターが適用されている場合に、クラスター内の全要素がフィルターされていても表示する
        // @ts-ignore allFilteredプロパティが存在する前提で処理（TypeScript型定義に追加済み）
        const allElementsFiltered = filteredArgumentIds && (matching.length === 0 || cluster.allFiltered);

        const notMatchingData =
          notMatching.length > 0 || allElementsFiltered
            ? {
                x: notMatching.length > 0 ? notMatching.map((arg) => arg.x) : allClusterArguments.map((arg) => arg.x),
                y: notMatching.length > 0 ? notMatching.map((arg) => arg.y) : allClusterArguments.map((arg) => arg.y),
                mode: "markers",
                marker: {
                  size: 7,
                  color: Array(notMatching.length > 0 ? notMatching.length : allClusterArguments.length).fill(
                    "#cccccc",
                  ), // グレー表示
                  opacity: Array(notMatching.length > 0 ? notMatching.length : allClusterArguments.length).fill(0.5), // 半透明
                },
                text: Array(notMatching.length > 0 ? notMatching.length : allClusterArguments.length).fill(""), // ホバーテキストなし
                type: "scattergl",
                hoverinfo: "skip", // ホバー表示を無効化
                showlegend: false,
                // argumentのメタデータを埋め込み
                customdata:
                  notMatching.length > 0
                    ? notMatching.map((arg) => ({ arg_id: arg.arg_id, url: arg.url, cluster_id: cluster.id }))
                    : allClusterArguments.map((arg) => ({ arg_id: arg.arg_id, url: arg.url, cluster_id: cluster.id })),
              }
            : null;

        // フィルター対象のアイテム（前面に描画）
        const matchingData =
          matching.length > 0
            ? {
                x: matching.map((arg) => arg.x),
                y: matching.map((arg) => arg.y),
                mode: "markers",
                marker: {
                  size: 10, // 統一サイズでシンプルに
                  color: Array(matching.length).fill(clusterColorMap[cluster.id]),
                  opacity: Array(matching.length).fill(1), // 不透明
                  line: config?.enable_source_link
                    ? {
                        width: 2,
                        color: "#ffffff",
                      }
                    : undefined,
                },
                text: matching.map((arg) => {
                  const argumentText = wrapArgumentText(arg);
                  const urlText =
                    config?.enable_source_link && arg.url ? `<br><b>🔗 ${messages.clickToViewSource}</b>` : "";
                  const originalText = originalCommentText(arg);
                  const originalCommentHover = originalText
                    ? `<br><br><i>${messages.originalCommentLabel}:</i><br>${originalText}`
                    : "";
                  const parentText = parentAttribution
                    ? `<br>${messages.parentCluster(parentAttribution.labelByClusterId.get(cluster.id) ?? messages.unknownParentCluster)}`
                    : "";
                  return `<b>${cluster.label}</b>${parentText}<br>${argumentText}${originalCommentHover}${urlText}`;
                }),
                type: "scattergl",
                hoverinfo: "text",
                hovertemplate: "%{text}<extra></extra>",
                hoverlabel: {
                  align: "left" as const,
                  bgcolor: "white",
                  bordercolor: clusterColorMap[cluster.id],
                  font: {
                    size: 12,
                    color: "#333",
                  },
                },
                showlegend: false,
                // argumentのメタデータを埋め込み
                customdata: matching.map((arg) => ({ arg_id: arg.arg_id, url: arg.url, cluster_id: cluster.id })),
              }
            : null;

        return {
          cluster,
          allClusterArguments,
          notMatchingData,
          matchingData,
          centerX,
          centerY,
        };
      }),
    [
      targetClusters,
      argumentsOf,
      separateDataByFilter,
      filteredArgumentIds,
      clusterColorMap,
      config?.enable_source_link,
      parentAttribution,
      wrapArgumentText,
      originalCommentText,
      messages,
    ],
  );

  // 描画用のデータセットを作成
  const plotData = useMemo(
    () =>
      clusterDataSets.flatMap((dataSet) => {
        if (focusedClusters && !focusedClusters.includes(dataSet.cluster.id)) return [];
        const result = [];

        // フィルター対象外のデータ（背面に描画）
        if (dataSet.notMatchingData) {
          result.push(dataSet.notMatchingData);
        }

        // フィルター対象のデータ（前面に描画）
        if (dataSet.matchingData) {
          result.push(dataSet.matchingData);
        }

        // フィルターがない場合の通常表示
        if (!filteredArgumentIds) {
          const clusterArguments = dataSet.allClusterArguments;
          if (clusterArguments.length > 0) {
            result.push({
              x: clusterArguments.map((arg) => arg.x),
              y: clusterArguments.map((arg) => arg.y),
              mode: "markers",
              marker: {
                size: 7,
                color: clusterColorMap[dataSet.cluster.id],
              },
              text: clusterArguments.map((arg) => {
                const parentText = parentAttribution
                  ? `<br>${messages.parentCluster(parentAttribution.labelByClusterId.get(dataSet.cluster.id) ?? messages.unknownParentCluster)}`
                  : "";
                return `<b>${dataSet.cluster.label}</b>${parentText}<br>${wrapArgumentText(arg)}`;
              }),
              type: "scattergl",
              hoverinfo: "text",
              hoverlabel: {
                align: "left" as const,
                bgcolor: "white",
                bordercolor: clusterColorMap[dataSet.cluster.id],
                font: {
                  size: 12,
                  color: "#333",
                },
              },
              showlegend: false,
              // argumentのメタデータを埋め込み
              customdata: clusterArguments.map((arg) => ({
                arg_id: arg.arg_id,
                url: arg.url,
                cluster_id: dataSet.cluster.id,
              })),
            });
          }
        }

        return result;
      }),
    [
      clusterDataSets,
      filteredArgumentIds,
      clusterColorMap,
      parentAttribution,
      wrapArgumentText,
      messages,
      focusedClusters,
    ],
  );

  // 輪郭の計算はフィルターやズームの描き直しでは再実行しない。
  const { traces: hullTraces, shapes: outlineShapes } = useMemo(
    () =>
      showConvexHull
        ? makeScatterOutlineLayer(targetClusters, argumentsByCluster, outlineClipper ?? undefined, focusedClusters)
        : { traces: [], shapes: [] },
    [showConvexHull, targetClusters, argumentsByCluster, outlineClipper, focusedClusters],
  );

  // 凸包を最背面に挿入（scatter点の下に描画）
  const allPlotData = useMemo(
    () => (densityContextTrace ? [densityContextTrace, ...hullTraces, ...plotData] : [...hullTraces, ...plotData]),
    [densityContextTrace, hullTraces, plotData],
  );

  // アノテーションの設定
  // 意見が 0 件のクラスタ（指定カテゴリ分類で残った「その他 0件」など）は中心が決まらないので、
  // ラベルを描かない。描くと (0,0) に置かれ、注釈も軸範囲に含まれるので点群が縮む。
  const annotations: Partial<Annotation>[] = useMemo(
    () =>
      showPlotLabels
        ? clusterDataSets
            .filter((dataSet) => dataSet.allClusterArguments.length > 0)
            .map((dataSet) => {
              // 全点がフィルタで除外されたクラスタは、ラベル背景を薄くして
              // 「現在のフィルタに該当なし」を視覚的に示す。
              // @ts-ignore allFilteredプロパティが存在する前提で処理（TypeScript型定義に追加済み）
              const isAllFiltered =
                filteredArgumentIds &&
                (separateDataByFilter(dataSet.cluster).matching.length === 0 || dataSet.cluster.allFiltered);
              const bgColor = isAllFiltered
                ? // 末尾アルファを cc(0.8) → 66(0.4) に下げて薄くする。
                  // clusterColorMapA は "#RRGGBBcc" 形式なので末尾2桁を置換する。
                  clusterColorMapA[dataSet.cluster.id].replace(/[0-9a-f]{2}$/i, "66")
                : clusterColorMapA[dataSet.cluster.id];

              return {
                x: dataSet.centerX,
                y: dataSet.centerY,
                text: wrapLabelText(dataSet.cluster.label), // ラベルを折り返し処理
                showarrow: false,
                font: {
                  color: "white",
                  size: annotationFontsize,
                  weight: 700,
                },
                bgcolor: bgColor,
                borderpad: 10,
                width: annotationLabelWidth,
                align: "left" as const,
              };
            })
        : [],
    [showPlotLabels, clusterDataSets, filteredArgumentIds, separateDataByFilter, clusterColorMapA],
  );

  // react-plotly は data・layout・config のどれかの参照が変わると Plotly.react で描き直すので、どれも memo して渡す
  const layout = useMemo(
    (): Partial<Layout> => ({
      ...plotSize,
      uirevision: "scatter", // ズーム・パン状態をデータ更新後も保持する
      margin: { l: 0, r: 0, b: 0, t: 0 },
      xaxis: {
        zeroline: false,
        showticklabels: false,
        showgrid: false,
        ...(prototypeViewport && { range: prototypeViewport.x, autorange: false, fixedrange: true }),
      },
      yaxis: {
        zeroline: false,
        showticklabels: false,
        showgrid: false,
        ...(prototypeViewport && { range: prototypeViewport.y, autorange: false, fixedrange: true }),
      },
      hovermode: "closest",
      dragmode: prototypeViewport ? false : "pan",
      annotations,
      shapes: prototypeViewport
        ? [
            ...outlineShapes,
            ...(prototypeViewport.remainingPath
              ? [
                  {
                    type: "path",
                    path: prototypeViewport.remainingPath,
                    xref: "x",
                    yref: "y",
                    fillrule: "evenodd",
                    fillcolor: "rgba(0,0,0,0.18)",
                    line: { width: 0 },
                    layer: "below",
                  } satisfies NonNullable<Layout["shapes"]>[number],
                ]
              : []),
            {
              type: "path",
              path: prototypeViewport.guidePath,
              xref: "x",
              yref: "y",
              line: { color: "#222", width: 1.5, dash: "dash" },
              layer: "above",
            },
          ]
        : outlineShapes,
      showlegend: false,
    }),
    [annotations, outlineShapes, plotSize, prototypeViewport],
  );
  const plotlyConfig = useMemo(
    () => ({
      responsive: true,
      displayModeBar: prototypeViewport ? false : ("hover" as const),
      showSendToCloud: false, // Plotly Cloudへの送信導線は表示しない
      scrollZoom: !prototypeViewport,
      locale: language, // 操作バーの文言を表示言語に合わせる（ja / ko は ChartCore で登録）
    }),
    [language, prototypeViewport],
  );

  // react-plotly はイベントハンドラを、描画データが変わって描き直すときにしか付け替えない。
  // 描画データを memo したので、クリック時の props は ref 経由で最新の値を読む。
  const latestClickContextRef = useRef({ onSelectCluster, config, argumentList });
  latestClickContextRef.current = { onSelectCluster, config, argumentList };
  const handlePlotClick = useCallback((data: PlotMouseEvent) => {
    const latest = latestClickContextRef.current;
    try {
      const point = data.points?.[0];
      const customData = point?.customdata as unknown as
        | { arg_id: string; url?: string; cluster_id?: string }
        | undefined;

      // クリックしたクラスタを連動文章・一覧へ通知する（ソースリンクの有無に関わらず動作する）
      if (customData?.cluster_id) {
        latest.onSelectCluster?.(customData.cluster_id);
      }

      // 以降のソース遷移はレポート設定で有効な場合のみ行う
      if (!latest.config?.enable_source_link) return;

      // customdataから直接argumentの情報を取得
      if (customData) {
        if (customData.url) {
          openSourceUrl(customData.url);
        } else {
          // customdataにURLがない場合、argumentListから検索
          const matchedArgument = latest.argumentList.find((arg) => arg.arg_id === customData.arg_id);
          if (matchedArgument?.url) {
            openSourceUrl(matchedArgument.url);
          } else {
            console.log("No URL found for argument:", customData.arg_id);
          }
        }
      } else {
        console.log("No customdata found in clicked point");
      }
    } catch (error) {
      console.error("Error in click handler:", error);
    }
  }, []);

  const operationHint = (
    <ScatterHint
      showConvexHull={Boolean(showConvexHull)}
      showOriginalComments={Boolean(showOriginalComments)}
      showSourceLink={Boolean(config?.enable_source_link)}
      // 全画面では図の下の説明が見えないので、グループの選択は案内しない（#1207）
      showSelectGroup={Boolean(onSelectCluster) && !isFullscreen}
    />
  );

  return (
    <Box width="100%" height="100%" display="flex" flexDirection="column">
      <Box
        position="relative"
        flex="1"
        minH={0}
        ref={chartWrapperRef}
        onWheelCapture={prototypeViewport ? undefined : handleWheelCapture}
        onMouseLeave={relockWheelZoom}
      >
        {wheelZoomGuardActive && (
          <Box
            aria-hidden="true"
            data-testid="scatter-wheel-guard"
            data-visible={showWheelGuard ? "true" : "false"}
            position="absolute"
            inset={0}
            zIndex={1}
            display="flex"
            alignItems="center"
            justifyContent="center"
            bg="whiteAlpha.700"
            opacity={showWheelGuard ? 1 : 0}
            transition={`opacity ${WHEEL_GUARD_FADE_MS}ms ease`}
            // 表示中もポインタは通す。重なりが受けると Ctrl+ホイール（ピンチ）が Plotly に届かない。
            // ホイールのロックは外側の onWheelCapture が受け持つ
            pointerEvents="none"
          >
            <Text fontSize="sm" color="gray.700" bg="whiteAlpha.900" px={3} py={1} borderRadius="md" boxShadow="sm">
              {messages.scatterWheelLocked}
            </Text>
          </Box>
        )}
        <Box position="absolute" top="8px" left="8px" zIndex={2}>
          <Tooltip content={operationHint} showArrow openDelay={0} closeDelay={150} contentProps={{ maxW: "320px" }}>
            <IconButton
              aria-label={messages.scatterHelpButton}
              size="xs"
              variant="ghost"
              color="gray.500"
              bg="whiteAlpha.800"
              _hover={{ bg: "whiteAlpha.900", color: "gray.700" }}
            >
              <Icon as={CircleHelp} />
            </IconButton>
          </Tooltip>
        </Box>
        <ChartCore
          data={allPlotData as unknown as Data[]}
          layout={layout}
          useResizeHandler={!plotSize}
          style={{ width: "100%", height: "100%", cursor: config?.enable_source_link ? "pointer" : "default" }}
          config={plotlyConfig}
          onUpdate={onUpdate}
          onClick={handlePlotClick}
        />
      </Box>
      {(densityContextTrace || (parentAttribution && parentAttribution.groups.length > 0)) && (
        <Box flexShrink={0} px={3} py={2} borderTop="1px solid #eee" maxH="140px" overflowY="auto" bg="#fafafa">
          {densityContextTrace && (
            <Flex align="center" gap={1} mb={1} color="gray.600" fontSize="xs">
              <Box w="8px" h="8px" borderRadius="full" flexShrink={0} bg={DENSITY_CONTEXT_COLOR} />
              {messages.densityContextLegend}
            </Flex>
          )}
          {parentAttribution && parentAttribution.groups.length > 0 && (
            <>
              <Text fontSize="xs" fontWeight="bold" color="gray.600" mb={1}>
                {messages.parentAttributionHeading}
              </Text>
              <Flex wrap="wrap" gap={3}>
                {parentAttribution.groups.map((group) => (
                  <Box key={group.parentId} border="1px solid #e2e8f0" borderRadius="md" px={2} py={1} bg="white">
                    <Text fontSize="xs" fontWeight="bold" mb={1} color="gray.700">
                      {group.parentLabel}
                    </Text>
                    <Flex wrap="wrap" gap={2}>
                      {group.members.map((member) => (
                        <Flex key={member.id} align="center" gap={1} opacity={member.filteredOut ? 0.5 : 1}>
                          <Box w="10px" h="10px" borderRadius="sm" flexShrink={0} bg={member.color} />
                          <Text fontSize="xs" color="gray.600">
                            {member.label}
                            {member.filteredOut ? messages.hiddenInLegend : ""}
                          </Text>
                        </Flex>
                      ))}
                    </Flex>
                  </Box>
                ))}
              </Flex>
            </>
          )}
        </Box>
      )}
    </Box>
  );
}

export function applyScatterChartDomOverrides(): void {
  // アノテーションの角を丸くする
  const bgRound = 4;
  try {
    for (const g of document.querySelectorAll("g.annotation")) {
      const bg = g.querySelector("rect.bg");
      if (bg) {
        bg.setAttribute("rx", `${bgRound}px`);
        bg.setAttribute("ry", `${bgRound}px`);
      }
    }
  } catch (error) {
    console.error("アノテーション要素の角丸化に失敗しました:", error);
  }

  // hover modebar のコンテナは全体を覆うため、ボタン本体以外は pointer event を食わないようにする
  const modeBarContainer = document.querySelector(".modebar-container") as HTMLElement | null;
  const modeBar = modeBarContainer?.children[0] as HTMLElement | undefined;
  if (modeBarContainer) {
    modeBarContainer.style.pointerEvents = "none";
  }
  if (modeBar) {
    modeBar.style.pointerEvents = "auto";
  }

  // プロット操作用アイコンのエリアを「全画面終了」ボタンの下に移動する
  avoidModeBarCoveringShrinkButton(modeBarContainer, modeBar);
}

export function avoidModeBarCoveringShrinkButton(
  modeBarContainer: HTMLElement | null,
  modeBar?: HTMLElement | null,
): void {
  const shrinkButton = document.getElementById("fullScreenButtons");
  const effectiveModeBar = modeBar ?? (modeBarContainer?.children[0] as HTMLElement | undefined);
  if (!modeBarContainer || !effectiveModeBar || !shrinkButton) return;
  const modeBarPos = effectiveModeBar.getBoundingClientRect();
  const btnPos = shrinkButton.getBoundingClientRect();
  const isCovered = !(
    btnPos.top > modeBarPos.bottom ||
    btnPos.bottom < modeBarPos.top ||
    btnPos.left > modeBarPos.right ||
    btnPos.right < modeBarPos.left
  );
  if (!isCovered) return;

  const diff = btnPos.bottom - modeBarPos.top;
  const currentTop = Number.parseInt(modeBarContainer.style.top.slice(0, -2)) || 0;
  modeBarContainer.style.top = `${currentTop + diff + 10}px`;
}
