/**
 * レポート画面の UI 文言（日本語・英語・韓国語）。
 *
 * 日本語を正本とし、`Messages` 型は日本語の辞書から導出する。文言を足すときは
 * まず `ja` に追加し、型エラーで英語・韓国語の追加漏れに気づけるようにしている。
 * レポート本文（意見グループ名・説明・概要）は分析結果の `translations` から
 * 差し替えるので、この辞書には含めない（lib/i18n/translateResult.ts を参照）。
 */

import type { Language } from "./languages";

const ja = {
  /** html の lang 属性に使う値 */
  htmlLang: "ja",
  languageSwitcher: "表示言語",
  reportNotTranslated: "このレポートの本文は選択した言語に翻訳されていないため、元の言語で表示しています。",

  // Overview
  report: "レポート",
  /** 意見の件数。人数やコメント数と取り違えないよう「意見」を付ける（#1211） */
  opinionCount: (n: number) => `意見 ${n.toLocaleString()}件`,
  /** 階層リストの件数（属性フィルターの適用中） */
  filteredOfTotalCount: (filtered: number, total: number) =>
    `フィルター後の意見 ${filtered.toLocaleString()}件 / 全${total.toLocaleString()}件`,
  /** 意見グループ一覧の件数の後ろに付ける（属性フィルターの適用中） */
  filteredCountSuffix: "（フィルター後）",
  /** 散布図で選んだグループの説明から、階層リストでそのグループを開く（#1207） */
  showGroupOpinionsInList: "このグループの意見をリストで見る",

  // ReadingGuide（本体・serverless で文言を揃える #696。日本語は変更しない）
  readingGuideLabel: "レポートの読み方",
  readingGuideLead:
    "このレポートは、集めた意見から論点や課題を見つけるためのものです。表示される件数は、社会全体の支持率を示すものではありません。",
  readingGuideSummary: "レポートの読み方",
  readingGuideItems: [
    "収集方法・対象・期間によって、含まれる声には偏りがあります。ここにない意見や、声を届けていない人の存在にも目を向けてください。",
    "1つのコメントから複数の意見が抽出されることがあります。意見数・コメント数を人数や賛成票数として扱わないでください。",
    "図の配置やグループ分けは、意見の内容を探索するための手がかりです。位置・距離・面積だけで重要度や合意の強さを判断しないでください。",
    "AIによる要約や分類には誤りや抜けがあり得ます。個々の意見を読み、必要に応じて収集元のコメントと照らし合わせてください。",
    "見つけた論点は結論ではなく、対話や追加調査の出発点です。少数の意見も読み、関係者への聞き取りや別の資料で確かめてください。",
  ],

  // チャート選択・ツールバー
  noAvailableChart: "このレポートで利用できる表示はありません。",
  chartModes: {
    scatterAll: "全体",
    scatterDetail: "詳細クラスタ",
    scatterDensity: "濃い意見",
    treemap: "階層",
    hierarchyList: "リスト",
    opposition: "対立",
  } as Record<string, string>,
  chartModeDisabled: {
    scatterDetail: "クラスタが1階層のみのため利用できません",
    scatterDensity: "この設定条件では抽出できませんでした",
  } as Record<string, string>,
  /** 各モードを「読者の目的」で案内する（切替ボタンのツールチップ） */
  chartModePurpose: {
    scatterAll: "全体をざっくり掴む",
    scatterDetail: "細かい話題ごとに見る",
    scatterDensity: "特に似た意見が集まった所を見る",
    treemap: "グループの大きさを比べる",
    hierarchyList: "全部読む・掘り下げる（詳細モード）",
    opposition: "同じ話題の意見がどこで分かれるかを見る",
  } as Record<string, string>,
  filter: "フィルタ",
  displaySettings: "表示設定",
  fullscreen: "全画面表示",
  exitFullscreen: "全画面終了",
  /** 全画面ツールバーのクラスタ粒度切替（全体 / 詳細クラスタ / 濃い意見） */
  clusterLevelSwitcher: "クラスタの粒度",

  // 散布図・ツリーマップ
  clickToViewSource: "クリックしてソースを見る",
  originalCount: "元の件数",
  afterFilterCount: "フィルター後",
  treemapText: "%{label}<br>意見 %{value:,}件<br>全意見の %{percentRoot:.2%}",
  treemapTextFiltered: "%{label}<br>意見 %{value:,}件 (フィルター後)<br>フィルター後の全意見の %{percentRoot:.2%}",
  treemapDenseOnly: "濃い意見グループに絞る",

  // 散布図の操作ヒントと、濃い意見グループの第一階層クラスタへの帰属表示
  scatterHelpButton: "散布図の見方と操作方法を表示",
  /** 散布図の見方（#1212）。点・距離・軸・件数を取り違えないための説明 */
  scatterReadingTitle: "散布図の見方",
  /** 散布図の下に常に出す一行（#1212）。「?」に気づかない人や、投影された画面を見るだけの人にも読めるようにする */
  scatterCaption: "縦軸・横軸に意味はありません",
  /** 一行の説明の後ろに置く、「よくあるご質問」の該当の項目へのリンク（#1420）。図のまわりの文を増やさないよう、短くする */
  scatterCaptionFaqLink: "詳しく",
  /**
   * リンクの読み上げ用の名前。見えている字（scatterCaptionFaqLink）から始める。
   * 見える字が名前に含まれていないと、声で操作する人が見える字を読み上げても押せない（WCAG 2.5.3）
   */
  scatterCaptionFaqLinkLabel: "詳しく（縦軸と横軸について、よくあるご質問を別のタブで開きます）",
  scatterReadingItems: [
    "・点 1 つが、抽出した意見 1 件です（人やコメントの数ではありません）",
    "・縦軸・横軸そのものに意味はありません。近くにある点ほど、内容が似た意見です",
    "・点の多いところは意見の数が多いところです。重要度や賛成の多さを表すものではありません",
  ],
  /** グループの輪郭（凸包）を描いているときだけ見方に足す */
  scatterReadingHull:
    "・色の線は、グループの点を囲んだ輪郭です。輪郭が重なって見えても、重なった部分の意見が両方のグループに入っているわけではありません",
  scatterHelpTitle: "散布図の操作方法",
  scatterHelpItems: [
    "・ドラッグ: 表示位置を移動（パン）",
    "・マウスホイール / ピンチ: 拡大・縮小（ページをスクロールした直後は、少し待つと有効になります）",
    "・右上ツールバー: 拡大・移動・初期表示へリセット",
    "・点にカーソルを合わせる: 意見の内容を表示",
  ],
  /** ソースリンクが有効なときだけ操作ヒントに足す */
  scatterHelpSourceLink: "・点をクリック: 元のソースを開く",
  /** 点のクリックでグループを選べるとき（全画面以外）だけ操作ヒントに足す（#1207） */
  scatterHelpSelectGroup: "・点をクリック: 図の下に、そのグループの説明を表示",
  /** グループの選択とソースリンクの両方が有効なときは、点のクリックの説明を 1 行にまとめる */
  scatterHelpSelectGroupAndSourceLink: "・点をクリック: 図の下にそのグループの説明を表示し、元のソースを開く",
  /** ページスクロール中に散布図へ重ねる案内（ホイールが止まると消え、拡大・縮小が有効になる） */
  scatterWheelLocked: "スクロール中は拡大・縮小しません（止めると有効になります）",
  /** 元コメント本文が公開されているときだけ操作ヒントに足す */
  scatterHelpOriginalComment: "・点にカーソルを合わせる: 元コメントの本文も表示",
  /** 散布図のホバーに添える元コメント本文の見出し */
  originalCommentLabel: "元コメント",
  originalCommentCount: (n: number) => `元コメント ${n}件`,
  numberedOriginalComment: (n: number) => `元コメント ${n}`,
  originalCommentsNotPublic: "このレポートでは元コメント本文を公開していません。",
  originalCommentsMissing: "元コメント本文はこのレポートに含まれていません。",
  someOriginalCommentsMissing: "一部の元コメント本文はこのレポートに含まれていません。",
  parentCluster: (label: string) => `所属: ${label}`,
  unknownParentCluster: "不明",
  parentAttributionHeading: "濃い意見グループの第一階層クラスタへの帰属",
  densityContextLegend: "濃い意見グループ以外の意見",
  hiddenInLegend: "（非表示）",

  // 表示設定ダイアログ
  displaySettingsDescription: "「全体図」「詳細クラスタ」および「濃い意見グループ」に関する設定項目です。",
  showClusterLabels: "意見グループ名を表示",
  showConvexHull: "意見グループの境界線を表示",
  denseSettings: "濃い意見グループ設定",
  denseSettingsDescription:
    "散布図の「濃い意見」と、階層図で「濃い意見グループに絞る」をオンにしたときの絞り込み条件です。",
  densityPercentLabel: (percent: number) => `上位何％の意見グループを表示するか: ${percent}%`,
  minSamplesLabel: (n: number) => `意見グループのサンプル数の最小数: ${n}`,
  apply: "設定を適用",

  // 属性フィルタダイアログ
  filterDescription: "表示する意見グループを絞り込みます。フィルタ間はAND結合され、フィルタ内の条件はOR結合されます。",
  textSearch: "テキスト検索",
  searchOpinions: "抽出された意見を検索",
  searchAction: "検索",
  clearOpinionSearch: "検索を解除",
  opinionSearchMatches: (query: string, n: number) => `「${query}」に一致する意見：${n.toLocaleString()}件`,
  textSearchPlaceholder: "検索したいテキストを入力してください。入力されたテキストが含まれる意見のみ表示されます。",
  noAttributes: "このレポートには、絞り込みに使える属性情報がありません。",
  enableRange: "フィルター有効化",
  includeEmpty: "空の値を含める",
  min: "最小",
  max: "最大",
  empty: "(空)",
  clearAll: "すべてクリア",

  // ツリーマップの説明
  treemapDetailsLabel: "階層図の説明",
  treemapNavLabel: "階層の移動",
  goUp: "一つ上に戻る",
  goRoot: "全体に戻る",
  showing: "表示中",
  allOpinions: "全意見",
  allOpinionsAfterFilter: "フィルター後の全意見",
  metrics: (count: number, denominator: string, percentage: string) =>
    `意見 ${count.toLocaleString()}件（${denominator}に対する割合: ${percentage}）`,
  filteredMetricsNote: "件数と割合はフィルター後の値です。グループの説明はフィルター前の全意見を基に生成しています。",
  noOpinionsHere: "この階層に該当する意見はありません。",
  groupsInLevel: "この階層の意見グループ",
  leafHint: "図の各領域は個別の意見です。選択するとその意見を表示します。",

  // 階層リスト
  hierarchyList: "階層リスト（詳細モード）",
  hierarchyListDescription: "全部読む・掘り下げるための見方です。グループを展開すると要約と個別の意見を順に読めます",

  oppositionHeading: "対立軸ビュー",
  oppositionTopic: "話題",
  oppositionAxis: "対立軸",
  oppositionOpen: "この話題の対立を見る",
  oppositionAvailable: "対立軸あり",
  oppositionBack: "選んだ話題に戻る",
  oppositionUnavailable: "このレポートには表示できる対立軸がありません。",
  oppositionNotApplicable: (n: number) => `該当なし ${n.toLocaleString()}件`,
  oppositionUnscored: (n: number) => `未採点 ${n.toLocaleString()}件`,
  oppositionScore: (n: number) => `立場のスコア ${n} / 6`,
  oppositionReadingNote: "LLMが提案した対立軸と判定した立場を表示します。",
  oppositionAgreements: "合意できそうな点",
  oppositionConflicts: "根本的に対立する点",

  sourceLink: "出典を見る",
  collapse: "折りたたむ",
  expand: "展開する",
  /** 階層リストの全グループを一度に開く・閉じる（#1206） */
  expandAll: "すべて開く",
  collapseAll: "すべて閉じる",
  closeChildren: "子要素を閉じる",
  showChildren: (n: number) => `子要素を表示 (${n}グループ)`,
  closeItems: "個別データを閉じる",
  showItems: (n: number) => `個別データを表示 (${n}件)`,
  noItems: "個別データがありません",
  itemsHeading: (n: number) => `個別データ (${n}件)`,
  showLess: "表示を減らす",
  showMore: (n: number) => `さらに表示 (残り${n}件)`,

  // 分析の概要
  analysisOverview: "分析の概要",
  commentCount: "コメント数",
  extractedOpinionCount: "抽出した意見数",
  clusterCount: "集約した意見グループ数",
  clusterLevelLabel: (level: number) => `第${level}階層`,
  commentCountTooltip:
    "全てのコメントをAIで分析し、意見が含まれるコメントを抽出します。意見が含まれないコメントや、議題と関係のないコメントは除外されます。同じ人が複数のコメントを書くこともあるため、コメント数は人数と一致するとは限りません。",
  opinionCountTooltip:
    "抽出したコメントをAIで分析し、様々な意見を抽出します。複数の意見が混ざったコメントなども適切に分離します。1つのコメントから複数の意見が抽出されることがあるため、意見数はコメント数や人数とは一致しません。",
  clusterCountTooltip:
    "抽出した意見をAIで分析し、近しい意見を一つの意見グループに分類します。意見グループごとの意見を要約し、大量の意見を見える化します。",
  analysisSteps: "分析手順",
  show: "表示",
  hide: "非表示",
  sourceCode: "ソースコード",
  prompt: "プロンプト",
  /** provider=azure のとき、モデル名の代わりに出す（実際のモデルはサーバーのデプロイ設定で決まる） */
  azureServerModel: "Azure OpenAI のサーバー設定",
  close: "閉じる",
  steps: {
    extraction: { title: "抽出", description: ["コメントデータから意見を抽出するステップです。"] },
    embedding: {
      title: "埋め込み",
      description: [
        "抽出された意見に対して埋め込み（ベクトル表現）を生成するステップです。",
        "これにより、意見の内容を数値ベクトルとして表現します。",
      ],
    },
    hierarchical_clustering: {
      title: "意見グループ化",
      description: ["埋め込みベクトルの値に基づいて意見の意見グループ化を行うステップです。"],
    },
    hierarchical_initial_labelling: {
      title: "初期ラベリング",
      description: [
        "意見グループ化の結果に対して、各意見グループに適切なタイトル・説明文を生成（ラベリング）するステップです。",
        "このステップでは、最も細かい粒度の意見グループ（最下層の意見グループ）に対して、各意見グループに属する意見に基づいて意見グループのタイトルと説明文を生成します。",
      ],
    },
    hierarchical_merge_labelling: {
      title: "統合ラベリング",
      description: [
        "意見グループを統合し、統合されたグループのタイトルと説明文を生成（ラベリング）するステップです。",
        "このステップでは、下層の意見グループのタイトル及び説明文と、意見に基づいて上層の意見グループのタイトル及び説明文を生成します。",
      ],
    },
    hierarchical_overview: {
      title: "要約",
      description: [
        "意見グループの概要を作成するステップです。",
        "各意見グループのタイトル及び説明文をもとに、全体の概要をまとめます。",
      ],
    },
    hierarchical_aggregation: {
      title: "出力",
      description: ["最終的な結果を出力するステップです。", "意見および各分析結果を含むJSONファイルを出力します。"],
    },
    hierarchical_visualization: {
      title: "表示",
      description: [
        "出力されたJSONファイルをグラフィカルに表示するステップです。",
        "意見グループの概要、意見の内容などを可視化します。あなたが見ているこの画面が出来上がります。",
      ],
    },
  } as Record<string, { title: string; description: string[] }>,

  backToList: "一覧へ戻る",
};

export type Messages = typeof ja;

const en: Messages = {
  htmlLang: "en",
  languageSwitcher: "Language",
  reportNotTranslated:
    "The body of this report has not been translated into the selected language, so it is shown in its original language.",

  report: "Report",
  opinionCount: (n) => `${n.toLocaleString()} opinions`,
  filteredOfTotalCount: (filtered, total) =>
    `${filtered.toLocaleString()} opinions after filter / ${total.toLocaleString()} total`,
  filteredCountSuffix: " (filtered)",
  showGroupOpinionsInList: "See this group's opinions in the list",

  readingGuideLabel: "How to read this report",
  readingGuideLead:
    "This report is meant to surface topics and issues from the opinions collected. The counts shown do not indicate levels of support in society as a whole.",
  readingGuideSummary: "How to read this report",
  readingGuideItems: [
    "The voices included are biased by how, from whom, and when they were collected. Keep in mind the opinions that are not here and the people who did not speak up.",
    "Several opinions may be extracted from a single comment. Do not treat opinion or comment counts as numbers of people or votes in favor.",
    "The layout and grouping in the charts are clues for exploring the content of opinions. Do not judge importance or strength of agreement from position, distance, or area alone.",
    "AI summaries and classifications can contain errors and omissions. Read individual opinions and check them against the source comments where needed.",
    "The topics you find are starting points for dialogue and further research, not conclusions. Read minority opinions too, and verify with interviews and other materials.",
  ],

  noAvailableChart: "No visualization is available for this report.",
  chartModes: {
    scatterAll: "Overview",
    scatterDetail: "Detailed clusters",
    scatterDensity: "Dense opinions",
    treemap: "Hierarchy",
    hierarchyList: "List",
    opposition: "Disagreement",
  },
  chartModePurpose: {
    scatterAll: "Get the big picture",
    scatterDetail: "Browse topic by topic",
    scatterDensity: "See where very similar opinions gather",
    treemap: "Compare group sizes",
    hierarchyList: "Read everything, drill down (detail mode)",
    opposition: "See where opinions on a topic diverge",
  },
  chartModeDisabled: {
    scatterDetail: "Not available because the clusters have only one level",
    scatterDensity: "No clusters matched the current density settings",
  },
  filter: "Filter",
  displaySettings: "Display settings",
  fullscreen: "Fullscreen",
  exitFullscreen: "Exit fullscreen",
  clusterLevelSwitcher: "Cluster granularity",

  clickToViewSource: "Click to view the source",
  originalCount: "Original count",
  afterFilterCount: "After filter",
  treemapText: "%{label}<br>%{value:,} opinions<br>%{percentRoot:.2%} of all",
  treemapTextFiltered: "%{label}<br>%{value:,} opinions (filtered)<br>%{percentRoot:.2%} of all filtered opinions",
  treemapDenseOnly: "Show dense groups only",

  scatterHelpButton: "Show how to read and use the scatter plot",
  scatterReadingTitle: "How to read the scatter plot",
  scatterCaption: "The axes have no meaning",
  // The FAQ page is available in Japanese only
  scatterCaptionFaqLink: "Learn more (Japanese)",
  scatterCaptionFaqLinkLabel: "Learn more (Japanese): opens the FAQ entry about the axes in a new tab",
  scatterReadingItems: [
    "• Each point is one extracted opinion (not a person or a comment)",
    "• The axes themselves have no meaning. Points close to each other are opinions with similar content",
    "• Dense areas mean many opinions. They do not indicate importance or the amount of support",
  ],
  scatterReadingHull:
    "• Colored lines outline the points of each group. Where outlines overlap, the opinions there do not belong to both groups",
  scatterHelpTitle: "How to use the scatter plot",
  scatterHelpItems: [
    "• Drag: move the view (pan)",
    "• Mouse wheel / pinch: zoom in and out (after scrolling the page, wait a moment for it to take effect)",
    "• Toolbar at the top right: zoom, pan, reset to the initial view",
    "• Hover over a point: show the opinion",
  ],
  scatterHelpSourceLink: "• Click a point: open the original source",
  scatterHelpSelectGroup: "• Click a point: show that group's description below the chart",
  scatterHelpSelectGroupAndSourceLink:
    "• Click a point: show that group's description below the chart and open the original source",
  scatterWheelLocked: "Zoom is paused while you scroll the page (resumes when you stop)",
  scatterHelpOriginalComment: "• Hover over a point: also shows the original comment",
  originalCommentLabel: "Original comment",
  originalCommentCount: (n) => `${n} original ${n === 1 ? "comment" : "comments"}`,
  numberedOriginalComment: (n) => `Original comment ${n}`,
  originalCommentsNotPublic: "Original comments are private for this report.",
  originalCommentsMissing: "This report does not contain the original comments.",
  someOriginalCommentsMissing: "Some original comments are unavailable in this report.",
  parentCluster: (label) => `Top-level cluster: ${label}`,
  unknownParentCluster: "Unknown",
  parentAttributionHeading: "Top-level cluster of each dense opinion group",
  densityContextLegend: "Opinions outside the dense groups",
  hiddenInLegend: " (hidden)",

  displaySettingsDescription: 'Settings for the "Overview", "Detailed clusters" and "Dense opinions" views.',
  showClusterLabels: "Show group names",
  showConvexHull: "Show group boundaries",
  denseSettings: "Dense opinion group settings",
  denseSettingsDescription:
    'These settings apply to the "Dense opinions" scatter plot and to the hierarchy chart when "Show dense groups only" is on.',
  densityPercentLabel: (percent) => `Show the top ${percent}% densest groups`,
  minSamplesLabel: (n) => `Minimum number of opinions per group: ${n}`,
  apply: "Apply",

  filterDescription:
    "Narrow down the opinions to display. Filters are combined with AND, and conditions within a filter with OR.",
  textSearch: "Text search",
  searchOpinions: "Search extracted opinions",
  searchAction: "Search",
  clearOpinionSearch: "Clear search",
  opinionSearchMatches: (query, n) => `Matches for “${query}”: ${n.toLocaleString()}`,
  textSearchPlaceholder: "Enter text to search. Only opinions containing the text will be shown.",
  noAttributes: "This report has no attributes available for filtering.",
  enableRange: "Enable filter",
  includeEmpty: "Include empty values",
  min: "Min",
  max: "Max",
  empty: "(empty)",
  clearAll: "Clear all",

  treemapDetailsLabel: "Description of the hierarchy chart",
  treemapNavLabel: "Navigate levels",
  goUp: "Go up one level",
  goRoot: "Back to all",
  showing: "Showing",
  allOpinions: "all opinions",
  allOpinionsAfterFilter: "all filtered opinions",
  metrics: (count, denominator, percentage) => `${count.toLocaleString()} opinions (${percentage} of ${denominator})`,
  filteredMetricsNote:
    "Counts and percentages reflect the filter. Group descriptions were generated from all opinions before filtering.",
  noOpinionsHere: "There are no opinions at this level.",
  groupsInLevel: "Opinion groups at this level",
  leafHint: "Each area in the chart is an individual opinion. Select one to view it.",

  hierarchyList: "Hierarchy list (detail mode)",
  hierarchyListDescription:
    "For reading everything and drilling down. Expand a group to read its summary and each opinion",

  oppositionHeading: "Disagreement view",
  oppositionTopic: "Topic",
  oppositionAxis: "Axis",
  oppositionOpen: "See disagreements on this topic",
  oppositionAvailable: "Disagreement axes available",
  oppositionBack: "Back to the selected topic",
  oppositionUnavailable: "There are no disagreement axes for this report.",
  oppositionNotApplicable: (n) => `Not applicable: ${n.toLocaleString()}`,
  oppositionUnscored: (n) => `Unscored: ${n.toLocaleString()}`,
  oppositionScore: (n) => `Position score ${n} / 6`,
  oppositionReadingNote: "An LLM proposed these axes and classified the opinions.",
  oppositionAgreements: "Possible points of agreement",
  oppositionConflicts: "Fundamental disagreements",

  sourceLink: "View source",
  collapse: "Collapse",
  expand: "Expand",
  expandAll: "Expand all",
  collapseAll: "Collapse all",
  closeChildren: "Hide child groups",
  showChildren: (n) => `Show child groups (${n})`,
  closeItems: "Hide opinions",
  showItems: (n) => `Show opinions (${n})`,
  noItems: "No opinions",
  itemsHeading: (n) => `Opinions (${n})`,
  showLess: "Show less",
  showMore: (n) => `Show more (${n} remaining)`,

  analysisOverview: "About this analysis",
  commentCount: "Comments",
  extractedOpinionCount: "Extracted opinions",
  clusterCount: "Opinion groups",
  clusterLevelLabel: (level: number) => `Level ${level}`,
  commentCountTooltip:
    "All comments are analyzed by AI and those containing opinions are extracted. Comments without opinions or unrelated to the topic are excluded. One person may write several comments, so the number of comments is not necessarily the number of people.",
  opinionCountTooltip:
    "The extracted comments are analyzed by AI to extract individual opinions. Comments mixing several opinions are split appropriately. Because one comment can yield several opinions, the number of opinions does not match the number of comments or people.",
  clusterCountTooltip:
    "The extracted opinions are analyzed by AI and similar opinions are grouped together. Each group is summarized to make a large number of opinions visible.",
  analysisSteps: "Analysis steps",
  show: "Show",
  hide: "Hide",
  sourceCode: "Source code",
  prompt: "Prompt",
  azureServerModel: "Azure OpenAI server settings",
  close: "Close",
  steps: {
    extraction: { title: "Extraction", description: ["Extracts opinions from the comment data."] },
    embedding: {
      title: "Embedding",
      description: [
        "Generates embeddings (vector representations) for the extracted opinions.",
        "This expresses the content of each opinion as a numeric vector.",
      ],
    },
    hierarchical_clustering: {
      title: "Grouping",
      description: ["Groups the opinions based on their embedding vectors."],
    },
    hierarchical_initial_labelling: {
      title: "Initial labelling",
      description: [
        "Generates a suitable title and description (label) for each opinion group.",
        "In this step, titles and descriptions are generated for the most fine-grained groups (the lowest level) based on the opinions in each group.",
      ],
    },
    hierarchical_merge_labelling: {
      title: "Merge labelling",
      description: [
        "Merges opinion groups and generates titles and descriptions (labels) for the merged groups.",
        "In this step, titles and descriptions for the upper levels are generated from the lower-level titles, descriptions, and opinions.",
      ],
    },
    hierarchical_overview: {
      title: "Summary",
      description: [
        "Creates an overview of the opinion groups.",
        "Summarizes the whole based on the title and description of each opinion group.",
      ],
    },
    hierarchical_aggregation: {
      title: "Output",
      description: ["Outputs the final result.", "Writes a JSON file containing the opinions and analysis results."],
    },
    hierarchical_visualization: {
      title: "Display",
      description: [
        "Displays the output JSON file graphically.",
        "Visualizes the opinion group summaries and the opinions themselves. This is the screen you are looking at.",
      ],
    },
  },

  backToList: "Back to the list",
};

const ko: Messages = {
  htmlLang: "ko",
  languageSwitcher: "표시 언어",
  reportNotTranslated: "이 보고서의 본문은 선택한 언어로 번역되지 않아 원래 언어로 표시됩니다.",

  report: "보고서",
  opinionCount: (n) => `의견 ${n.toLocaleString()}건`,
  filteredOfTotalCount: (filtered, total) =>
    `필터 후 의견 ${filtered.toLocaleString()}건 / 전체 ${total.toLocaleString()}건`,
  filteredCountSuffix: " (필터 후)",
  showGroupOpinionsInList: "이 그룹의 의견을 목록으로 보기",

  readingGuideLabel: "보고서 읽는 법",
  readingGuideLead:
    "이 보고서는 수집한 의견에서 쟁점과 과제를 찾기 위한 것입니다. 표시되는 건수는 사회 전체의 지지율을 나타내지 않습니다.",
  readingGuideSummary: "보고서 읽는 법",
  readingGuideItems: [
    "수집 방법·대상·기간에 따라 포함된 목소리에는 편향이 있습니다. 여기에 없는 의견과 목소리를 내지 않은 사람의 존재에도 눈을 돌려 주세요.",
    "하나의 댓글에서 여러 의견이 추출될 수 있습니다. 의견 수·댓글 수를 인원수나 찬성표 수로 취급하지 마세요.",
    "그림의 배치와 그룹 나누기는 의견 내용을 탐색하기 위한 단서입니다. 위치·거리·면적만으로 중요도나 합의의 강도를 판단하지 마세요.",
    "AI의 요약과 분류에는 오류나 누락이 있을 수 있습니다. 개별 의견을 읽고 필요하면 원래 댓글과 대조해 주세요.",
    "발견한 쟁점은 결론이 아니라 대화와 추가 조사의 출발점입니다. 소수 의견도 읽고 관계자 인터뷰나 다른 자료로 확인해 주세요.",
  ],

  noAvailableChart: "이 보고서에 사용할 수 있는 시각화가 없습니다.",
  chartModes: {
    scatterAll: "전체",
    scatterDetail: "세부 클러스터",
    scatterDensity: "밀집 의견",
    treemap: "계층",
    hierarchyList: "목록",
    opposition: "의견 대립",
  },
  chartModePurpose: {
    scatterAll: "전체를 대략 파악하기",
    scatterDetail: "세부 주제별로 보기",
    scatterDensity: "특히 비슷한 의견이 모인 곳 보기",
    treemap: "그룹 크기 비교하기",
    hierarchyList: "전부 읽기・파고들기 (상세 모드)",
    opposition: "같은 주제에서 의견이 갈리는 지점 보기",
  },
  chartModeDisabled: {
    scatterDetail: "클러스터가 한 계층뿐이어서 사용할 수 없습니다",
    scatterDensity: "현재 설정 조건에서는 추출되지 않았습니다",
  },
  filter: "필터",
  displaySettings: "표시 설정",
  fullscreen: "전체 화면",
  exitFullscreen: "전체 화면 종료",
  clusterLevelSwitcher: "클러스터 단위",

  clickToViewSource: "클릭하여 출처 보기",
  originalCount: "원래 건수",
  afterFilterCount: "필터 후",
  treemapText: "%{label}<br>의견 %{value:,}건<br>전체 의견의 %{percentRoot:.2%}",
  treemapTextFiltered: "%{label}<br>의견 %{value:,}건 (필터 후)<br>필터 후 전체 의견의 %{percentRoot:.2%}",
  treemapDenseOnly: "밀집 의견 그룹만 표시",

  scatterHelpButton: "산점도 보는 법과 조작 방법 보기",
  scatterReadingTitle: "산점도 보는 법",
  scatterCaption: "세로축·가로축에는 의미가 없습니다",
  // 자주 묻는 질문 페이지는 일본어로만 제공됩니다
  scatterCaptionFaqLink: "자세히 보기(일본어)",
  scatterCaptionFaqLinkLabel: "자세히 보기(일본어): 세로축과 가로축에 대한 자주 묻는 질문을 새 탭에서 엽니다",
  scatterReadingItems: [
    "• 점 하나가 추출한 의견 1건입니다(사람이나 댓글의 수가 아닙니다)",
    "• 세로축·가로축 자체에는 의미가 없습니다. 가까이 있는 점일수록 내용이 비슷한 의견입니다",
    "• 점이 많은 곳은 의견의 수가 많은 곳입니다. 중요도나 찬성의 많고 적음을 나타내는 것은 아닙니다",
  ],
  scatterReadingHull:
    "• 색 선은 그룹의 점을 둘러싼 윤곽입니다. 윤곽이 겹쳐 보여도 겹친 부분의 의견이 두 그룹에 모두 속하는 것은 아닙니다",
  scatterHelpTitle: "산점도 조작 방법",
  scatterHelpItems: [
    "• 드래그: 표시 위치 이동(팬)",
    "• 마우스 휠 / 핀치: 확대·축소(페이지를 스크롤한 직후에는 잠시 기다리면 활성화됩니다)",
    "• 오른쪽 위 도구 모음: 확대·이동·초기 화면으로 되돌리기",
    "• 점에 커서 올리기: 의견 내용 표시",
  ],
  scatterHelpSourceLink: "• 점 클릭: 원래 출처 열기",
  scatterHelpSelectGroup: "• 점 클릭: 그림 아래에 그 그룹의 설명 표시",
  scatterHelpSelectGroupAndSourceLink: "• 점 클릭: 그림 아래에 그 그룹의 설명을 표시하고 원래 출처 열기",
  scatterWheelLocked: "스크롤 중에는 확대·축소하지 않습니다(멈추면 활성화됩니다)",
  scatterHelpOriginalComment: "• 점에 커서를 올리기: 원본 댓글도 표시",
  originalCommentLabel: "원본 댓글",
  originalCommentCount: (n) => `원본 댓글 ${n}개`,
  numberedOriginalComment: (n) => `원본 댓글 ${n}`,
  originalCommentsNotPublic: "이 보고서는 원본 댓글을 공개하지 않습니다.",
  originalCommentsMissing: "이 보고서에 원본 댓글 본문이 없습니다.",
  someOriginalCommentsMissing: "일부 원본 댓글이 이 보고서에 포함되어 있지 않습니다.",
  parentCluster: (label) => `소속: ${label}`,
  unknownParentCluster: "알 수 없음",
  parentAttributionHeading: "밀집 의견 그룹이 속한 제1계층 클러스터",
  densityContextLegend: "밀집 의견 그룹에 속하지 않는 의견",
  hiddenInLegend: " (숨김)",

  displaySettingsDescription: "「전체」「세부 클러스터」「밀집 의견 그룹」에 관한 설정 항목입니다.",
  showClusterLabels: "의견 그룹 이름 표시",
  showConvexHull: "의견 그룹 경계선 표시",
  denseSettings: "밀집 의견 그룹 설정",
  denseSettingsDescription: '산점도의 "밀집 의견"과 계층도의 "밀집 의견 그룹만 표시"를 켰을 때 적용되는 설정입니다.',
  densityPercentLabel: (percent) => `상위 몇 %의 의견 그룹을 표시할지: ${percent}%`,
  minSamplesLabel: (n) => `의견 그룹의 최소 샘플 수: ${n}`,
  apply: "설정 적용",

  filterDescription: "표시할 의견 그룹을 좁힙니다. 필터 간에는 AND, 필터 내 조건은 OR로 결합됩니다.",
  textSearch: "텍스트 검색",
  searchOpinions: "추출된 의견 검색",
  searchAction: "검색",
  clearOpinionSearch: "검색 해제",
  opinionSearchMatches: (query, n) => `‘${query}’에 일치하는 의견: ${n.toLocaleString()}건`,
  textSearchPlaceholder: "검색할 텍스트를 입력하세요. 입력한 텍스트가 포함된 의견만 표시됩니다.",
  noAttributes: "이 보고서에는 필터링에 사용할 수 있는 속성 정보가 없습니다.",
  enableRange: "필터 활성화",
  includeEmpty: "빈 값 포함",
  min: "최소",
  max: "최대",
  empty: "(비어 있음)",
  clearAll: "모두 지우기",

  treemapDetailsLabel: "계층도 설명",
  treemapNavLabel: "계층 이동",
  goUp: "한 단계 위로",
  goRoot: "전체로 돌아가기",
  showing: "표시 중",
  allOpinions: "전체 의견",
  allOpinionsAfterFilter: "필터 후 전체 의견",
  metrics: (count, denominator, percentage) =>
    `의견 ${count.toLocaleString()}건 (${denominator} 대비 비율: ${percentage})`,
  filteredMetricsNote: "건수와 비율은 필터 후의 값입니다. 그룹 설명은 필터 전 전체 의견을 바탕으로 생성되었습니다.",
  noOpinionsHere: "이 계층에 해당하는 의견이 없습니다.",
  groupsInLevel: "이 계층의 의견 그룹",
  leafHint: "그림의 각 영역은 개별 의견입니다. 선택하면 그 의견을 표시합니다.",

  hierarchyList: "계층 목록 (상세 모드)",
  hierarchyListDescription:
    "전부 읽고 파고들기 위한 보기입니다. 그룹을 펼치면 요약과 개별 의견을 차례로 읽을 수 있습니다",

  oppositionHeading: "의견 대립 보기",
  oppositionTopic: "주제",
  oppositionAxis: "대립 축",
  oppositionOpen: "이 주제에서 의견이 갈리는 지점 보기",
  oppositionAvailable: "대립 축 보기 가능",
  oppositionBack: "선택한 주제로 돌아가기",
  oppositionUnavailable: "이 보고서에는 표시할 대립 축이 없습니다.",
  oppositionNotApplicable: (n) => `해당 없음 ${n.toLocaleString()}건`,
  oppositionUnscored: (n) => `미채점 ${n.toLocaleString()}건`,
  oppositionScore: (n) => `입장 점수 ${n} / 6`,
  oppositionReadingNote: "LLM이 대립 축을 제안하고 의견의 입장을 분류했습니다.",
  oppositionAgreements: "합의할 수 있는 부분",
  oppositionConflicts: "근본적으로 대립하는 부분",

  sourceLink: "출처 보기",
  collapse: "접기",
  expand: "펼치기",
  expandAll: "모두 펼치기",
  collapseAll: "모두 접기",
  closeChildren: "하위 그룹 닫기",
  showChildren: (n) => `하위 그룹 표시 (${n}개 그룹)`,
  closeItems: "개별 의견 닫기",
  showItems: (n) => `개별 의견 표시 (${n}건)`,
  noItems: "개별 의견이 없습니다",
  itemsHeading: (n) => `개별 의견 (${n}건)`,
  showLess: "줄여서 보기",
  showMore: (n) => `더 보기 (남은 ${n}건)`,

  analysisOverview: "분석 개요",
  commentCount: "댓글 수",
  extractedOpinionCount: "추출한 의견 수",
  clusterCount: "집계한 의견 그룹 수",
  clusterLevelLabel: (level: number) => `제${level}계층`,
  commentCountTooltip:
    "모든 댓글을 AI로 분석하여 의견이 포함된 댓글을 추출합니다. 의견이 없는 댓글이나 주제와 관계없는 댓글은 제외됩니다. 한 사람이 여러 댓글을 쓸 수도 있으므로 댓글 수가 사람 수와 같다고는 할 수 없습니다.",
  opinionCountTooltip:
    "추출한 댓글을 AI로 분석하여 다양한 의견을 추출합니다. 여러 의견이 섞인 댓글도 적절히 분리합니다. 하나의 댓글에서 여러 의견이 추출될 수 있으므로, 의견 수는 댓글 수나 사람 수와 일치하지 않습니다.",
  clusterCountTooltip:
    "추출한 의견을 AI로 분석하여 비슷한 의견을 하나의 의견 그룹으로 분류합니다. 의견 그룹별로 요약하여 많은 의견을 한눈에 볼 수 있게 합니다.",
  analysisSteps: "분석 절차",
  show: "표시",
  hide: "숨기기",
  sourceCode: "소스 코드",
  prompt: "프롬프트",
  azureServerModel: "Azure OpenAI 서버 설정",
  close: "닫기",
  steps: {
    extraction: { title: "추출", description: ["댓글 데이터에서 의견을 추출하는 단계입니다."] },
    embedding: {
      title: "임베딩",
      description: [
        "추출된 의견에 대해 임베딩(벡터 표현)을 생성하는 단계입니다.",
        "이를 통해 의견의 내용을 수치 벡터로 표현합니다.",
      ],
    },
    hierarchical_clustering: {
      title: "의견 그룹화",
      description: ["임베딩 벡터 값을 바탕으로 의견을 그룹화하는 단계입니다."],
    },
    hierarchical_initial_labelling: {
      title: "초기 라벨링",
      description: [
        "그룹화 결과에 대해 각 의견 그룹에 적절한 제목과 설명문을 생성(라벨링)하는 단계입니다.",
        "이 단계에서는 가장 세분화된 의견 그룹(최하위 계층)에 대해 각 그룹에 속한 의견을 바탕으로 제목과 설명문을 생성합니다.",
      ],
    },
    hierarchical_merge_labelling: {
      title: "통합 라벨링",
      description: [
        "의견 그룹을 통합하고 통합된 그룹의 제목과 설명문을 생성(라벨링)하는 단계입니다.",
        "이 단계에서는 하위 그룹의 제목·설명문과 의견을 바탕으로 상위 그룹의 제목과 설명문을 생성합니다.",
      ],
    },
    hierarchical_overview: {
      title: "요약",
      description: [
        "의견 그룹의 개요를 작성하는 단계입니다.",
        "각 의견 그룹의 제목과 설명문을 바탕으로 전체 개요를 정리합니다.",
      ],
    },
    hierarchical_aggregation: {
      title: "출력",
      description: ["최종 결과를 출력하는 단계입니다.", "의견과 각 분석 결과를 포함한 JSON 파일을 출력합니다."],
    },
    hierarchical_visualization: {
      title: "표시",
      description: [
        "출력된 JSON 파일을 그래픽으로 표시하는 단계입니다.",
        "의견 그룹의 개요와 의견 내용을 시각화합니다. 지금 보고 있는 이 화면이 만들어집니다.",
      ],
    },
  },

  backToList: "목록으로 돌아가기",
};

export const messages: Record<Language, Messages> = { ja, en, ko };

export function getMessages(language: Language): Messages {
  return messages[language] ?? ja;
}
